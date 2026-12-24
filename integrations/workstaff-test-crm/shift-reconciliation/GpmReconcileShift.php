<?php

namespace App\Console\Commands;

use App\Models\Order;
use App\Models\User;
use App\Services\Gpm\GpmTsWorkerTransport;
use App\Services\Order\GpmShiftReconciliation;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/** Manual, single-order comparison. Never register as a recurring sync job. */
final class GpmReconcileShift extends Command
{
    protected $signature = 'gpm:reconcile-shift {id} {--with-facts}';
    protected $description = 'Сравнить табель, приемку и расчет одной заявки TS без записи';

    private static function positive($value): int
    {
        if (!preg_match('/^([1-9][0-9]{0,9})(?:\.0+)?$/D', (string) $value, $parts)) {
            throw new \DomainException('Неоднозначное значение в TS');
        }
        return (int) $parts[1];
    }

    private static function readOrder(int $id, string $number): array
    {
        // Do not call the usual sync method, even to check linkage: it may create a directory.
        $path = storage_path('app/gpm-app-sync/' . $id . '.json');
        if (!is_file($path) || is_link($path)) {
            throw new \DomainException('Нет привязки');
        }
        $link = json_decode(file_get_contents($path), true, 64, JSON_THROW_ON_ERROR);
        $order = Order::find($id);
        if (!$order || (string) $order->order_number !== $number || ($link['order_id'] ?? null) !== $id
            || ($link['order_number'] ?? null) !== $number || !empty($link['conflicts'])) {
            throw new \DomainException('Нужна проверка привязки');
        }
        $owner = User::find($order->logist_id);
        if (!$owner || !$owner->active || !$owner->hasAnyRole(['logist', 'admin'])
            || !preg_match('/^[1-9][0-9]{0,8}$/D', (string) $owner->gpm_app_crm_id)) {
            throw new \DomainException('Нужен ответственный логист');
        }
        $states = [Order::STATUS_NEW => 'open', Order::STATUS_ADVANCE => 'open',
            Order::STATUS_JOB => 'in_progress', Order::STATUS_COMPLETED => 'completed'];
        if (!isset($states[$order->status_id])) {
            throw new \DomainException('Неизвестный статус заявки');
        }
        $members = DB::table($order->users()->getTable())->where('order_id', $id)
            ->orderBy('user_id')->limit(201)->get(['user_id', 'gpm_assignment_revision']);
        $rows = [];
        foreach ($members as $member) {
            $rows[] = ['crm_worker_id' => (string) $member->user_id, 'revision' => $member->gpm_assignment_revision];
        }
        return [
            'order_id' => $number, 'sender_crm_id' => (string) $owner->gpm_app_crm_id,
            'status' => $states[$order->status_id], 'scheduled_at' => $order->completion_date->toIso8601String(),
            'slots' => self::positive($order->loader_count), 'rate' => self::positive($order->workers_cost),
            'min_hours' => self::positive($order->min_time ?? $order->duration ?? 4),
            'planned_hours' => self::positive($order->duration ?? $order->min_time ?? 4), 'rows' => $rows,
        ];
    }

    public function handle(): int
    {
        try {
            $number = (string) env('GPM_TS_SHIFT_RECONCILIATION_ORDER', '');
            $input = (string) $this->argument('id');
            if ($number === '' || !preg_match('/^[1-9][0-9]{0,9}$/D', $input)) {
                throw new \DomainException('Нужна одна заявка TS');
            }
            GpmTsWorkerTransport::assertTsScope();
            $local = self::readOrder((int) $input, $number);
            $facts = null;
            if ($this->option('with-facts')) {
                $bytes = stream_get_contents(STDIN, 131073);
                if (!$bytes || strlen($bytes) > 131072 || !is_array($facts = json_decode($bytes, true, 8, JSON_THROW_ON_ERROR))) {
                    throw new \DomainException('Ошибка формата выписки');
                }
            }
            $gpm = (new GpmTsWorkerTransport())->shiftSnapshot($number, $local['sender_crm_id']);
            if ($local !== self::readOrder((int) $input, $number)) {
                throw new \DomainException('Заявка TS изменилась');
            }
            $result = GpmShiftReconciliation::compare($local, $gpm, $facts);
            $this->line(json_encode($result, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR));
            return $result['result'] === 'review' ? 2 : 0;
        } catch (\Throwable $e) {
            // HTTP/SQL exceptions can contain private payloads. Keep the console generic.
            $this->error('Сверка недоступна. Проверьте контур TS, привязку, состав, условия и формат выписки.');
            return 1;
        }
    }
}
