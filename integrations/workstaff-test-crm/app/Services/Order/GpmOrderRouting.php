<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;

/** TS adapter only. No path in this class writes a CRM order or changes order status. */
final class GpmOrderRouting
{
    private $request;
    private $base;
    private $number;

    public function __construct($request, string $number)
    {
        $base = rtrim((string) env('GPM_APP_API_URL', ''), '/');
        if (rtrim((string) config('app.url'), '/') !== GpmAppOrderSync::INSTANCE
            || $base !== 'https://app-api.gpmbot.ru' || $number === '') {
            throw new \RuntimeException('Invalid TS routing scope');
        }
        $this->request = $request;
        $this->base = $base . '/app-api/integration/';
        $this->number = $number;
    }

    private function validate($routing): array
    {
        if (!is_array($routing) || ($routing['protocol'] ?? '') !== 'gpm-ts-routing-v1'
            || ($routing['source_instance'] ?? '') !== GpmAppOrderSync::INSTANCE
            || ($routing['order_id'] ?? '') !== $this->number
            || !preg_match('/^[a-f0-9]{64}$/D', $routing['version'] ?? '')) {
            throw new \RuntimeException('Wrong routing receipt');
        }
        return $routing;
    }

    public function send(array $snapshot, string $action, array $fields = []): array
    {
        $current = $this->validate($snapshot['routing'] ?? null);
        $response = $this->request->post($this->base . 'order-routing/' . rawurlencode($this->number), [
            'source_instance' => GpmAppOrderSync::INSTANCE, 'version' => $current['version'],
            'action' => $action, 'event' => bin2hex(random_bytes(16)),
        ] + $fields);
        if (!$response->successful()) {
            throw new \RuntimeException('TS event deferred', $response->status());
        }
        return $this->validate($response->json());
    }

    public static function ownerCode(Order $order): ?string
    {
        $owner = $order->logist_id ? User::find($order->logist_id) : null;
        if (!$owner || !$owner->active || !$owner->hasAnyRole(['logist', 'admin'])
            || !preg_match('/^[1-9][0-9]{0,8}$/D', (string) $owner->gpm_app_crm_id)) {
            return null;
        }
        return (string) $owner->gpm_app_crm_id;
    }

    public function route(Order $order, array $snapshot, array &$state): bool
    {
        $routing = $this->validate($snapshot['routing'] ?? null);
        $code = self::ownerCode($order);
        $lookup = $code === null ? null : $this->request->get($this->base . 'crm-logists/' . $code);
        if (!$lookup || $lookup->status() === 404) {
            if (($routing['incident'] ?? '') !== 'owner_missing') {
                $this->send($snapshot, 'owner_missing');
            }
            return false;
        }
        $target = $lookup->json('account_id');
        if (!$lookup->successful() || !is_string($target) || $target === ''
            || (string) $lookup->json('crm_logist_id') !== $code) {
            throw new \RuntimeException('Could not verify target owner');
        }
        $actual = $snapshot['logist_account_id'] ?? '';
        if ($target !== $actual) {
            // Neither old mismatches nor a profile ID edit is a transfer.
            if (empty($state['owner_id']) || (int) $state['owner_id'] === (int) $order->logist_id
                || empty($state['owner_account']) || $state['owner_account'] !== $actual) {
                throw new \RuntimeException('Unverified transfer');
            }
            $this->send($snapshot, 'owner', ['new_crm_id' => $code]);
        }
        $state['owner_account'] = $target;
        $state['owner_id'] = (int) $order->logist_id;
        return true;
    }
}
