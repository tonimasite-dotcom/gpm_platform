<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;
use App\Services\Gpm\GpmTsWorkerTransport;
use Illuminate\Support\Facades\DB;

class GpmCrewAssignmentSync
{
    private const CLOSED = [Order::STATUS_COMPLETED, Order::STATUS_RETURNED, Order::STATUS_DELETE];

    public function sync(Order $order): array
    {
        if (!GpmTsWorkerTransport::enabled('GPM_TS_ASSIGNMENT_SYNC_ENABLED')) {
            return [];
        }
        GpmTsWorkerTransport::assertTsScope();
        $fresh = Order::find($order->id);
        if (!$fresh || (string) $fresh->order_number !== (string) $order->order_number) {
            throw new \DomainException('Номер связанной заявки изменился');
        }
        if (in_array((int) $fresh->status_id, self::CLOSED, true)) {
            return [];
        }

        $sender = $this->sender($fresh);
        if (GpmTsWorkerTransport::enabled('GPM_TS_ASSIGNMENT_ROSTER_ENABLED')) {
            if (!in_array((int) $fresh->status_id, [Order::STATUS_NEW, Order::STATUS_ADVANCE], true)) {
                return [];
            }
            return (new GpmAssignmentRoster())->sync($fresh, $sender);
        }
        if (GpmAssignmentPilot::selected($fresh)) {
            return (new GpmAssignmentPilot())->sync($fresh, $sender);
        }
        $snapshot = (new GpmTsWorkerTransport())->assignments((string) $fresh->order_number, $sender);
        $plan = $this->applySnapshot($fresh, $sender, $snapshot);
        if ($plan['deferred_count'] > 0) {
            throw new \DomainException('Часть назначений ожидает подтвержденной карточки или свободного места в TS');
        }
        return $plan['add'];
    }

    public function applySnapshot(Order $order, string $sender, array $snapshot): array
    {
        GpmTsWorkerTransport::assertTsScope();
        return DB::transaction(function () use ($order, $sender, $snapshot) {
            $current = Order::whereKey($order->id)->lockForUpdate()->firstOrFail();
            if ((string) $current->order_number !== (string) $order->order_number || $this->sender($current) !== $sender) {
                throw new \DomainException('Заявка или ответственный логист изменились');
            }
            $capacity = (int) $current->loader_count;
            if ($capacity < 1) {
                throw new \DomainException('В заявке TS не указано количество рабочих');
            }

            $relation = $current->users();
            $existing = $relation->allRelatedIds()->map(static fn ($id) => (string) $id)->all();
            if (!is_array($snapshot['rows'] ?? null) || count($snapshot['rows']) > 200) {
                throw new \RuntimeException('Некорректный состав GPM');
            }
            $desired = [];
            foreach ($snapshot['rows'] as $row) {
                if (is_array($row) && is_string($row['crm_worker_id'] ?? null)
                    && preg_match('/^[1-9][0-9]{0,19}$/D', $row['crm_worker_id'])) {
                    $desired[] = $row['crm_worker_id'];
                }
            }
            $eligible = User::whereIn('id', $desired)->where('active', 1)->with('roles')->lockForUpdate()->get()
                ->filter(static fn (User $worker) => $worker->getRoleNames()->all() === ['loader'])
                ->map(static fn (User $worker) => (string) $worker->id)->values()->all();
            $plan = GpmApprovedWorkersPlan::make($snapshot, (string) $current->order_number, $sender,
                !in_array((int) $current->status_id, self::CLOSED, true), $existing, $eligible, $capacity);
            foreach ($plan['add'] as $id) {
                $relation->attach($id);
            }
            return $plan;
        }, 3);
    }

    private function sender(Order $order): string
    {
        $owner = User::find($order->logist_id);
        if (!$owner || !$owner->active || !$owner->hasAnyRole(['logist', 'admin'])
            || !preg_match('/^[1-9][0-9]{0,8}$/D', (string) $owner->gpm_app_crm_id)) {
            throw new \DomainException('У заявки нет подтвержденного логиста GPM');
        }
        return (string) $owner->gpm_app_crm_id;
    }

    public static function additions(array $existing, array $desired, array $available, int $capacity): array
    {
        $toAdd = array_values(array_diff(array_unique($desired), $existing));
        if (array_diff($toAdd, $available)) {
            throw new \DomainException('Карточка назначенного исполнителя в TS недоступна');
        }
        if ($toAdd && count(array_unique($existing)) + count($toAdd) > $capacity) {
            throw new \DomainException('В заявке TS не хватает мест для назначения из GPM');
        }
        return $toAdd;
    }
}
