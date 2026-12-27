<?php

namespace App\Services\Order;

use App\Models\HistoryOrder;
use App\Models\Order;
use App\Models\Planning;
use App\Models\User;
use App\Services\Gpm\GpmTsWorkerTransport;
use DateTimeImmutable;
use DateTimeZone;
use DomainException;
use Illuminate\Support\Facades\DB;

final class GpmAcceptedShift
{
    private const SOURCE = 'gpm_accepted_shift';

    // Use the TS rounding rule, then apply the guaranteed time to an actual completed shift.
    public static function hoursAndPay(array $row, DateTimeZone $zone, int $minimum, int $rate): array
    {
        $start = new DateTimeImmutable($row['check_in_at']);
        $end = new DateTimeImmutable($row['check_out_at']);
        $seconds = (float) $end->format('U.u') - (float) $start->format('U.u');
        if ($seconds <= 0 || $seconds >= 86400 || $minimum < 0 || $rate <= 0
            || abs($seconds / 60 - $row['duration_minutes']) > 0.50001) {
            throw new DomainException('Проверьте время и ставку исполнителя.');
        }
        $worked = (int) $row['duration_minutes'];
        $paid = max($minimum * 60, HourlyCharge::roundedMinutes($worked));
        $cents = HourlyCharge::cents($paid, $rate);
        if ($cents <= 0 || $cents % 100 !== 0 || $cents > 214748364700) {
            throw new DomainException('Проверьте сумму начисления.');
        }
        return [
            'from' => $start->setTimezone($zone)->format('H:i'),
            'to' => $end->setTimezone($zone)->format('H:i'),
            'minutes' => $worked, 'paid_minutes' => $paid, 'amount' => intdiv($cents, 100),
        ];
    }

    /** Called under the TS order lock and the settlement gate. A replay never replaces a correction. */
    public function record(Order $order, User $owner, array $report): void
    {
        GpmTsWorkerTransport::assertTsScope();
        if (DB::transactionLevel() < 1 || !GpmTsWorkerTransport::isLive((string) $order->order_number)
            || (int) $order->status_id !== Order::STATUS_JOB || (int) $order->logist_id !== (int) $owner->id
            || !$owner->active || !$owner->hasAnyRole(['admin', 'logist'])
            || !$owner->allow_branches->contains('id', $order->branch_id)
            || auth()->check() || $order->piecework || !is_numeric($order->min_time)) {
            throw new DomainException('Проверьте заказ и ответственного логиста.');
        }
        $history = HistoryOrder::withTrashed()->where('order_id', $order->id)
            ->where('properties->source', self::SOURCE)->lockForUpdate()->get();
        if ($history->isNotEmpty()) {
            $saved = $history->first();
            if ($history->count() !== 1 || $saved->trashed()
                || ($saved->properties['revision'] ?? null) !== $report['revision']
                || ($saved->properties['order_revision'] ?? null) !== $report['order_revision']) {
                throw new DomainException('Данные приемки изменились. Проверьте табель.');
            }
            return;
        }
        $last = $order->histories()->where('description', 'updated_status')->latest('id')->first();
        if (!$last || $last->causer_id !== null || $last->causer_name !== 'GPM'
            || ($last->properties['source'] ?? '') !== 'gpm_ts'
            || ($last->properties['status']['new'] ?? '') !== Order::STATUSES[Order::STATUS_JOB]['name']) {
            throw new DomainException('Проверьте статус заказа в TS.');
        }
        foreach (['plannings', 'order_worker_calculations', 'order_financial_reopens',
                  'order_accrual_corrections', 'order_accrual_refunds', 'payments', 'payout_settlements',
                  'order_compensation_states', 'order_cash_receipts'] as $table) {
            if (DB::table($table)->where('order_id', $order->id)->lockForUpdate()->first()) {
                throw new DomainException('В заказе уже есть расчет. Проверьте табель.');
            }
        }
        $members = DB::table('order_user')->where('order_id', $order->id)->lockForUpdate()->get();
        $rows = $report['rows'];
        if (!$rows || $members->count() !== count($rows) || count($rows) !== (int) $order->loader_count) {
            throw new DomainException('Состав заказа в TS и GPM различается.');
        }
        $leaders = $members->filter(fn ($row) => (int) $row->brigadier === 1);
        if (count($rows) > 1 && $leaders->count() !== 1) {
            throw new DomainException('Проверьте старшего в заказе TS.');
        }
        $members = $members->keyBy('user_id');
        $calculation = new WorkerCalculationState($order);
        if (!$calculation->enabled()) {
            throw new DomainException('Для заказа недоступен расчет по времени.');
        }
        $zone = new DateTimeZone($order->timezone);
        $items = [];
        $entries = [];
        $total = 0;
        foreach ($rows as $row) {
            $id = (int) $row['crm_worker_id'];
            $member = $members->pull($id);
            $worker = User::whereKey($id)->lockForUpdate()->first();
            $rate = $calculation->rate($id);
            $brigadier = $member && (int) $member->brigadier === 1;
            // TS has no separate rate for a newly appointed brigadier in a flat-rate GPM order.
            if ($brigadier && (float) $rate === 0.0) {
                $rate = $order->workers_cost;
            }
            if (!$member || !$member->gpm_assignment_revision || $member->added
                || ($member->brigadier !== null && !$brigadier)
                || ($brigadier || count($rows) === 1) !== ($row['is_leader'] ?? null)
                || !$worker || !$worker->active || $worker->getRoleNames()->all() !== ['loader']
                || (float) $rate !== (float) $order->workers_cost || (float) (int) $rate !== (float) $rate) {
                throw new DomainException('Проверьте назначение исполнителя и ставку.');
            }
            $entry = self::hoursAndPay($row, $zone, (int) $order->min_time, (int) $rate);
            $entries[$id] = $entry + $row;
            $entries[$id]['cash_pending'] = $brigadier && (int) $order->payment_type_id === Order::CASH_PAYMENT;
            $items[] = ['id' => $id, 'rate' => $rate, 'calculation' => ['mode' => 'manual',
                'client_minimum' => $calculation->state($id)['client_minimum']]];
            $total += $entry['amount'];
        }
        [$day, $weekday] = PlanningDayRule::dayFor($order);
        $weekdays = ['sunday','monday','tuesday','wednesday','thursday','friday','saturday'];
        auth()->guard()->setUser($owner);
        try {
            foreach ($entries as $id => $entry) {
                $plan = Planning::create([
                    'user_id' => $id, 'order_id' => $order->id, 'day' => $day,
                    'day_of_week' => $weekdays[$weekday], 'can_work' => true,
                    'work_from' => $entry['from'], 'work_to' => $entry['to'],
                    'pay' => $entry['amount'], 'cost' => $entry['amount'], 'money_received' => !$entry['cash_pending'],
                    'prize' => 0, 'penalty' => 0, 'created_by' => $owner->id,
                ]);
                OrderFinancialLifecycle::createReportForNewPlanning($plan, [
                    'working_time' => 'с '.$entry['from'].' до '.$entry['to'],
                    'issued' => false, 'penalty_issued' => false, 'prize_issued' => false,
                ]);
            }
            $calculation->save($items);
            $order->histories()->create([
                'description' => 'add_comment', 'causer_name' => 'GPM', 'causer_id' => $owner->id,
                'properties' => [
                    'source' => self::SOURCE, 'revision' => $report['revision'],
                    'order_revision' => $report['order_revision'], 'rows' => array_values($entries),
                    'comment' => 'Логист принял работу в GPM. Исполнителей: '.count($entries).
                        '. Начислено '.$total.' ₽. Минимум: '.$order->min_time.' ч.',
                ],
            ]);
        } finally {
            auth()->guard()->forgetUser();
        }
    }
}
