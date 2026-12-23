<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;
use App\Services\Gpm\GpmTsWorkerTransport;
use App\Services\Gpm\GpmWorkerMatchPolicy;
use Illuminate\Support\Facades\DB;

/** Reconcile only explicit, versioned decisions on one linked TS order. */
final class GpmAssignmentRoster
{
    private const PROTOCOL = 'gpm-ts-assignment-roster-v1';

    private static function proof(string $key, string ...$values): string
    {
        return hash_hmac('sha256', json_encode([self::PROTOCOL, ...$values],
            JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES), $key);
    }

    private static function phone($value): ?string
    {
        return is_string($value) && strlen($value) <= 64
            ? GpmWorkerMatchPolicy::phone(str_replace('.', '', $value)) : null;
    }

    public static function validate(array $body, string $number, string $sender): array
    {
        if (($body['protocol'] ?? '') !== self::PROTOCOL
            || ($body['source_instance'] ?? '') !== GpmAppOrderSync::INSTANCE
            || ($body['order_id'] ?? '') !== $number || ($body['sender_crm_id'] ?? '') !== $sender
            || !is_int($body['deferred_count'] ?? null) || $body['deferred_count'] < 0
            || !is_array($body['rows'] ?? null) || !array_is_list($body['rows']) || count($body['rows']) > 200) {
            throw new \RuntimeException('Некорректный состав GPM');
        }
        $rows = $ids = $proofs = [];
        foreach ($body['rows'] as $row) {
            $state = $row['state'] ?? null;
            $rev = $row['revision'] ?? null;
            $id = $row['crm_worker_id'] ?? null;
            if (!is_array($row) || !in_array($state, ['approved', 'declined'], true)
                || !is_string($rev) || !preg_match('/^[a-f0-9]{32}$/D', $rev) || isset($rows[$rev])
                || !is_string($id) || ($id === '' && $state !== 'approved')
                || ($id !== '' && (!preg_match('/^[1-9][0-9]{0,19}$/D', $id) || isset($ids[$id])))
                || count($row) !== ($state === 'approved' ? 4 : 3)) {
                throw new \RuntimeException('Неоднозначное назначение GPM');
            }
            if ($id !== '') {
                $ids[$id] = true;
            }
            if ($state === 'approved') {
                $proof = $row['phone_proof'] ?? null;
                if (!is_string($proof) || !preg_match('/^[a-f0-9]{64}$/D', $proof) || isset($proofs[$proof])) {
                    throw new \RuntimeException('Не подтвержден номер исполнителя GPM');
                }
                $proofs[$proof] = true;
            }
            $rows[$rev] = $row;
        }
        return $rows;
    }

    /** One pass for the entire order. Include inactive and non-worker cards when detecting duplicates. */
    private static function matches(array $rows, string $number, string $sender, string $key): array
    {
        $wanted = array_flip(array_column($rows, 'phone_proof'));
        $matches = [];
        if ($wanted) {
            foreach (DB::table('users')->select('id', 'phone')->whereNotNull('phone')->cursor() as $user) {
                $phone = self::phone($user->phone);
                if ($phone) {
                    $proof = self::proof($key, 'match', $number, $sender, $phone);
                    if (isset($wanted[$proof])) {
                        $matches[$proof][] = [(string) $user->id, $phone];
                    }
                }
            }
        }
        return $matches;
    }

    private static function confirm(GpmTsWorkerTransport $transport, string $number, string $sender,
                                    array $rows, array $claims): array
    {
        $reply = $transport->roster($number, $sender, $claims);
        $confirmed = self::validate($reply, $number, $sender);
        if (count($confirmed) + $reply['deferred_count'] !== count($claims)) {
            throw new \RuntimeException('Неполное подтверждение состава GPM');
        }
        foreach ($confirmed as $revision => $row) {
            $claim = $claims[$revision] ?? null;
            if (!$claim || $claim['state'] !== $row['state'] || $claim['crm_worker_id'] !== $row['crm_worker_id']
                || ($row['phone_proof'] ?? null) !== ($rows[$revision]['phone_proof'] ?? null)) {
                throw new \RuntimeException('Состав GPM изменился');
            }
        }
        return $confirmed;
    }

    public function sync(Order $order, string $sender): array
    {
        GpmTsWorkerTransport::assertTsScope();
        $key = GpmTsWorkerTransport::token();
        if ($key === '' || !GpmTsWorkerTransport::enabled('GPM_TS_ASSIGNMENT_SYNC_ENABLED')
            || !GpmTsWorkerTransport::enabled('GPM_TS_ASSIGNMENT_ROSTER_ENABLED')) {
            throw new \RuntimeException('Обмен составом TS выключен');
        }
        $number = (string) $order->order_number;
        $transport = new GpmTsWorkerTransport();
        $snapshot = $transport->roster($number, $sender);
        $rows = self::validate($snapshot, $number, $sender);
        $deferred = $snapshot['deferred_count'];
        if (!$rows && !$deferred) {
            return [];
        }
        $matches = self::matches($rows, $number, $sender, $key);
        [$added, $pending] = DB::transaction(function () use ($order, $number, $sender, $transport,
                                                               $key, $matches, $rows, $deferred) {
            $fresh = Order::whereKey($order->id)->lockForUpdate()->firstOrFail();
            $owner = User::whereKey($fresh->logist_id)->lockForUpdate()->first();
            if ((string) $fresh->order_number !== $number || !$owner || !$owner->active
                || !$owner->hasAnyRole(['logist', 'admin']) || (string) $owner->gpm_app_crm_id !== $sender
                || !in_array((int) $fresh->status_id, [Order::STATUS_NEW, Order::STATUS_ADVANCE], true)) {
                throw new \DomainException('Заявка TS изменилась или работа уже началась');
            }

            $relation = $fresh->users();
            $roster = DB::table($relation->getTable())->where('order_id', $fresh->id);
            $current = (clone $roster)->lockForUpdate()->get();
            $present = $current->groupBy('user_id');
            $planned = DB::table('plannings')->where('order_id', $fresh->id)
                ->lockForUpdate()->pluck('user_id')->flip();
            $claims = $remove = $attach = [];
            $pending = $deferred;
            foreach ($rows as $rev => $row) {
                if ($row['state'] !== 'declined') {
                    continue;
                }
                $id = $row['crm_worker_id'];
                $members = $present->get($id);
                if (!$members) {
                    continue;
                }
                $member = $members->first();
                if ($members->count() !== 1 || $planned->has($id) || $member->brigadier !== null
                    || (int) $member->added !== 0 || $member->gpm_assignment_revision !== $rev) {
                    ++$pending;
                    continue;
                }
                $claims[$rev] = $row;
                $remove[$rev] = $id;
            }
            $free = (int) $fresh->loader_count - $current->count() + count($remove);
            foreach ($rows as $rev => $row) {
                if ($row['state'] !== 'approved') {
                    continue;
                }
                $found = $matches[$row['phone_proof']] ?? [];
                if (count($found) !== 1) {
                    ++$pending;
                    continue;
                }
                [$id, $phone] = $found[0];
                $linked = $row['crm_worker_id'];
                $members = $present->get($id);
                if (($linked !== '' && $linked !== $id) || ($members && $members->count() !== 1)
                    || in_array($id, $remove, true) || (!$members && ($planned->has($id) || $free <= 0))) {
                    ++$pending;
                    continue;
                }
                if ($members && $linked === $id) {
                    // A replay cannot tag, replace or promote a manually attached row.
                    continue;
                }
                $worker = User::whereKey($id)->with('roles')->lockForUpdate()->first();
                if (!$worker || !$worker->active || $worker->getRoleNames()->all() !== ['loader']
                    || self::phone($worker->phone) !== $phone) {
                    ++$pending;
                    continue;
                }
                $claims[$rev] = [
                    'state' => 'approved', 'revision' => $rev, 'crm_worker_id' => $id,
                    'proof' => self::proof($key, 'bind', $number, $sender, $rev, $phone, $id),
                ];
                if (!$members) {
                    $attach[$rev] = $id;
                    --$free;
                }
            }
            if (!$claims) {
                return [[], $pending];
            }
            $confirmed = self::confirm($transport, $number, $sender, $rows, $claims);
            $pending += count($claims) - count($confirmed);
            foreach ($remove as $rev => $id) {
                if (!isset($confirmed[$rev])) {
                    throw new \RuntimeException('Отказ больше не подтвержден');
                }
                $deleted = (clone $roster)->where('user_id', $id)->whereNull('brigadier')
                    ->where('added', 0)->where('gpm_assignment_revision', $rev)->delete();
                if ($deleted !== 1) {
                    throw new \RuntimeException('Состав заявки TS изменился');
                }
            }
            $added = [];
            foreach ($attach as $rev => $id) {
                if (isset($confirmed[$rev])) {
                    $relation->attach($id, ['gpm_assignment_revision' => $rev]);
                    $added[] = $id;
                }
            }
            return [$added, $pending];
        }, 2);

        // Report partial success only after the eligible decisions have committed.
        if ($pending) {
            throw new \DomainException('Часть назначений отложена. Проверьте карточки, состав и свободные места в TS');
        }
        return $added;
    }
}
