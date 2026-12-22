<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;
use App\Services\Gpm\GpmTsWorkerTransport;
use App\Services\Gpm\GpmWorkerMatchPolicy;
use Illuminate\Support\Facades\DB;

/** Two-sided, order-specific opt-in. The v1 assignment feed is unchanged. */
final class GpmAssignmentPilot
{
    private const PROTOCOL = 'gpm-ts-assignment-v2';

    public static function selected(Order $order): bool
    {
        $number = (string) env('GPM_TS_ASSIGNMENT_PILOT_ORDER', '');
        return $number !== '' && $number === (string) $order->order_number;
    }

    private static function proof(string $key, array $fields): string
    {
        return hash_hmac('sha256', json_encode([self::PROTOCOL, ...$fields],
            JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES), $key);
    }

    private static function validate(array $body, string $number, string $sender): void
    {
        $state = $body['state'] ?? null;
        if (($body['protocol'] ?? '') !== self::PROTOCOL
            || ($body['source_instance'] ?? '') !== GpmAppOrderSync::INSTANCE
            || ($body['order_id'] ?? '') !== $number || ($body['sender_crm_id'] ?? '') !== $sender
            || !in_array($state, ['hold', 'approved', 'declined'], true)) {
            throw new \RuntimeException('Некорректный ответ о назначении GPM');
        }
        if ($state === 'hold') {
            return;
        }
        if (!is_string($body['revision'] ?? null) || !preg_match('/^[a-f0-9]{32}$/D', $body['revision'])
            || !is_string($body['crm_worker_id'] ?? null)
            || ($state === 'approved' && (!is_string($body['phone_proof'] ?? null)
                || !preg_match('/^[a-f0-9]{64}$/D', $body['phone_proof'])))) {
            throw new \RuntimeException('Не подтверждена версия назначения');
        }
    }

    private static function phone($value): ?string
    {
        return is_string($value) && strlen($value) <= 64
            ? GpmWorkerMatchPolicy::phone(str_replace('.', '', $value)) : null;
    }

    private static function resolvePhone(string $key, array $context, string $proof): array
    {
        // Search all personal numbers first. The pilot ID is only a subsequent scope guard.
        // Include inactive, soft-deleted and non-worker records in the ambiguity check.
        $matches = [];
        foreach (DB::table('users')->select('id', 'phone')->whereNotNull('phone')->cursor() as $row) {
            $phone = self::phone($row->phone);
            if ($phone && hash_equals(self::proof($key, [...$context, $phone]), $proof)) {
                $matches[] = [(string) $row->id, $phone];
            }
        }
        if (count($matches) !== 1) {
            throw new \DomainException('Нужна единственная карточка TS с тем же телефоном');
        }
        return $matches[0];
    }

    public function sync(Order $order, string $sender): array
    {
        GpmTsWorkerTransport::assertTsScope();
        $id = (string) env('GPM_TS_ASSIGNMENT_PILOT_WORKER', '');
        $number = (string) $order->order_number;
        if (!self::selected($order) || !preg_match('/^[1-9][0-9]{0,18}$/D', $id)
            || !GpmTsWorkerTransport::enabled('GPM_TS_ASSIGNMENT_SYNC_ENABLED')) {
            throw new \RuntimeException('Пилот назначений TS выключен');
        }
        $transport = new GpmTsWorkerTransport();
        $state = $transport->assignmentState($number, $sender);
        self::validate($state, $number, $sender);
        if ($state['state'] === 'hold') {
            return [];
        }
        if ($state['crm_worker_id'] !== $id &&
            !($state['state'] === 'approved' && $state['crm_worker_id'] === '')) {
            throw new \DomainException('Исполнитель не соответствует карточке TS');
        }
        $key = GpmTsWorkerTransport::token();
        if ($key === '') {
            throw new \RuntimeException('Обмен с GPM недоступен');
        }
        $context = [$number, $sender, $state['revision']];
        return DB::transaction(function () use ($order, $sender, $id, $number, $transport, $state, $key, $context) {
            $fresh = Order::whereKey($order->id)->lockForUpdate()->firstOrFail();
            $owner = User::whereKey($fresh->logist_id)->lockForUpdate()->first();
            if ((string) $fresh->order_number !== $number || !$owner || !$owner->active
                || !$owner->hasAnyRole(['logist', 'admin']) || (string) $owner->gpm_app_crm_id !== $sender
                || !in_array((int) $fresh->status_id, [Order::STATUS_NEW, Order::STATUS_ADVANCE], true)) {
                throw new \DomainException('Заявка TS изменилась или работа уже началась');
            }
            $roster = DB::table($fresh->users()->getTable())->where('order_id', $fresh->id);
            $rows = (clone $roster)->lockForUpdate()->get();
            $present = $rows->filter(static fn ($row) => (string) $row->user_id === $id);
            $planned = DB::table('plannings')->where('order_id', $fresh->id)
                ->where('user_id', $id)->lockForUpdate()->first();
            if ($state['state'] === 'declined') {
                if ($present->isEmpty()) {
                    return [];
                }
                $row = $present->first();
                if ($planned || $present->count() !== 1 || $row->brigadier !== null
                    || (int) $row->added !== 0 || $row->gpm_assignment_revision !== $state['revision']) {
                    throw new \DomainException('Отказ получен. Проверьте ручное назначение, старшего и планирование в TS');
                }
                $removed = $roster->where('user_id', $id)->whereNull('brigadier')->where('added', 0)
                    ->where('gpm_assignment_revision', $state['revision'])->delete();
                if ($removed !== 1) {
                    throw new \RuntimeException('Состав заявки TS изменился');
                }
                return [];
            }
            if ($present->count() > 1 || ($present->isEmpty() && ($planned || $rows->count() >= (int) $fresh->loader_count))) {
                throw new \DomainException('Проверьте состав и число мест в TS');
            }
            [$matched, $phone] = self::resolvePhone($key, $context, $state['phone_proof']);
            if ($matched !== $id) {
                throw new \DomainException('Исполнитель вне пилота TS');
            }
            $worker = User::whereKey($matched)->with('roles')->lockForUpdate()->firstOrFail();
            if (!$worker->active || $worker->getRoleNames()->all() !== ['loader'] || self::phone($worker->phone) !== $phone) {
                throw new \DomainException('Проверьте карточку рабочего TS');
            }
            $fields = [...$context, $phone];
            // Repeat checks under the GPM order lock. No link is overwritten on a retry.
            $confirmed = $transport->assignmentState($number, $sender, [
                'crm_worker_id' => $id, 'revision' => $state['revision'],
                'proof' => self::proof($key, [...$fields, $id]),
            ]);
            self::validate($confirmed, $number, $sender);
            if ($confirmed['state'] !== 'approved' || $confirmed['crm_worker_id'] !== $id
                || $confirmed['revision'] !== $state['revision']
                || $confirmed['phone_proof'] !== $state['phone_proof']) {
                throw new \RuntimeException('GPM не подтвердил назначение');
            }
            if ($present->isNotEmpty()) {
                return []; // Never adopt or retag a manual assignment.
            }
            $fresh->users()->attach($id, ['gpm_assignment_revision' => $state['revision']]);
            return [$id];
        }, 2);
    }
}
