<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

class GpmCrewAssignmentSync
{
    public function sync(Order $order): array
    {
        if (rtrim((string) config('app.url'), '/') !== GpmAppOrderSync::INSTANCE
            || !filter_var(env('GPM_TS_ASSIGNMENT_SYNC_ENABLED', false), FILTER_VALIDATE_BOOLEAN)
            || !preg_match('/(^|[_-])(test|ts|demo)([_-]|$)/i', DB::connection()->getDatabaseName())) {
            throw new \DomainException('Перенос назначений разрешен только в отдельной базе TS');
        }

        return DB::transaction(function () use ($order) {
            $current = Order::whereKey($order->id)->lockForUpdate()->firstOrFail();
            $number = (string) $current->order_number;
            if ($number !== (string) $order->order_number) {
                throw new \DomainException('Номер связанной заявки изменился');
            }
            if (in_array((int) $current->status_id, [
                Order::STATUS_COMPLETED, Order::STATUS_RETURNED, Order::STATUS_DELETE,
            ], true)) {
                return [];
            }
            $owner = User::find($current->logist_id);
            if (!$owner || !$owner->hasAnyRole(['logist', 'admin'])
                || !preg_match('/^[1-9][0-9]{0,8}$/D', (string) $owner->gpm_app_crm_id)) {
                throw new \DomainException('У заявки нет подтвержденного логиста GPM');
            }
            $base = rtrim((string) env('GPM_APP_API_URL', ''), '/');
            $token = (string) env('GPM_APP_API_TOKEN', '');
            if ($base !== 'https://app-api.gpmbot.ru' || $token === '') {
                throw new \DomainException('Связь с GPM не настроена');
            }
            $response = Http::timeout(8)->withOptions(['allow_redirects' => false])
                ->acceptJson()->asJson()->withHeaders(['X-GPM-App-Token' => $token])
                ->post($base . '/app-api/integration/crew-attendance/' . rawurlencode($number), [
                    'operation' => 'assignment-plan',
                    'source_instance' => GpmAppOrderSync::INSTANCE,
                    'sender_crm_id' => '#' . $owner->gpm_app_crm_id,
                ]);
            if (!$response->successful() || $response->json('success') !== true
                || $response->json('crm_order_number') !== $number) {
                throw new \DomainException('GPM не подтвердил связанную заявку');
            }
            if ($response->json('ready') !== true) {
                throw new \DomainException('Свяжите с TS карточки назначенных исполнителей');
            }
            $desired = $response->json('add_crm_worker_ids');
            if (!is_array($desired) || count($desired) > 100) {
                throw new \DomainException('GPM вернул некорректный состав');
            }
            foreach ($desired as $id) {
                if (!is_string($id) || !preg_match('/^[1-9][0-9]{0,19}$/D', $id)) {
                    throw new \DomainException('GPM вернул некорректный ID рабочего');
                }
            }
            if (!$desired) {
                return [];
            }

            $current->load('users');
            $existing = $current->users->map(function ($worker) {
                return (string) $worker->id;
            })->values()->all();
            $available = User::whereIn('id', $desired)->lockForUpdate()->get()
                ->filter(function ($worker) {
                    return (int) $worker->active === 1 && $worker->hasRole('loader');
                })->map(function ($worker) {
                    return (string) $worker->id;
                })->values()->all();
            $toAdd = self::additions($existing, $desired, $available, (int) $current->loader_count);
            if ($toAdd) {
                $current->users()->syncWithoutDetaching($toAdd);
            }
            return $toAdd;
        });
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
