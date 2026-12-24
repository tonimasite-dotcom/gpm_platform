<?php

namespace App\Services\Order;

use App\Models\Order;
use App\Models\User;

/** TS adapter only. No path in this class writes a CRM order or guesses a cancellation status. */
final class GpmOrderLifecycle
{
    private $request;
    private $base;
    private $number;

    public function __construct($request, string $number)
    {
        $base = rtrim((string) env('GPM_APP_API_URL', ''), '/');
        if (rtrim((string) config('app.url'), '/') !== GpmAppOrderSync::INSTANCE
            || $base !== 'https://app-api.gpmbot.ru' || $number === '') {
            throw new \RuntimeException('Invalid TS lifecycle scope');
        }
        $this->request = $request;
        $this->base = $base . '/app-api/integration/';
        $this->number = $number;
    }

    private function validate($life): array
    {
        if (!is_array($life) || ($life['protocol'] ?? '') !== 'gpm-ts-lifecycle-v1'
            || ($life['source_instance'] ?? '') !== GpmAppOrderSync::INSTANCE
            || ($life['order_id'] ?? '') !== $this->number
            || !in_array($life['state'] ?? '', ['open', 'pending', 'review', 'cancelled'], true)
            || !preg_match('/^[a-f0-9]{64}$/D', $life['version'] ?? '')) {
            throw new \RuntimeException('Wrong lifecycle receipt');
        }
        return $life;
    }

    public function send(array $snapshot, string $action, array $fields = [], ?string $event = null): array
    {
        $current = $this->validate($snapshot['lifecycle'] ?? null);
        $response = $this->request->post($this->base . 'order-lifecycle/' . rawurlencode($this->number), [
            'source_instance' => GpmAppOrderSync::INSTANCE, 'version' => $current['version'],
            'action' => $action, 'event' => $event ?? bin2hex(random_bytes(16)),
        ] + $fields);
        if (!$response->successful()) {
            throw new \RuntimeException('TS event deferred', $response->status());
        }
        $receipt = $this->validate($response->json());
        if ($event !== null && ($receipt['event'] ?? '') !== $event) {
            throw new \RuntimeException('Cancellation receipt mismatch');
        }
        return $receipt;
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
        $life = $this->validate($snapshot['lifecycle'] ?? null);
        if ($life['state'] !== 'open') {
            return false;
        }
        $code = self::ownerCode($order);
        $lookup = $code === null ? null : $this->request->get($this->base . 'crm-logists/' . $code);
        if (!$lookup || $lookup->status() === 404) {
            if (($life['incident'] ?? '') !== 'owner_missing') {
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

    public function deliverCancellation(Order $order, array $snapshot, array $command): string
    {
        $life = $this->validate($snapshot['lifecycle'] ?? null);
        $action = $command['action'];
        $event = $command['event'];
        $expected = ['prepare' => 'pending', 'confirm' => 'cancelled', 'resume' => 'open'][$action];
        if (($life['event'] ?? '') === $event) {
            if ($life['state'] === $expected || ($life['state'] === 'review' && $action !== 'resume')) {
                return $life['state']; // GPM committed before the previous reply was lost.
            }
            if ($action === 'prepare') {
                throw new \RuntimeException('Obsolete cancellation request');
            }
        } elseif ($action !== 'prepare' || $life['state'] !== 'open') {
            throw new \RuntimeException('Different cancellation in progress');
        }
        if (self::ownerCode($order) !== $command['sender_crm_id']) {
            throw new \RuntimeException('Cancellation owner changed');
        }
        $fields = ['sender_crm_id' => $command['sender_crm_id']];
        if ($action !== 'resume') {
            $fields['clear'] = ($command['clear'] === true)
                && !in_array((int) $order->status_id, [Order::STATUS_JOB, Order::STATUS_COMPLETED], true);
        }
        $receipt = $this->send($snapshot, $action, $fields, $event);
        if ($receipt['state'] !== $expected && ($action === 'resume' || $receipt['state'] !== 'review')) {
            throw new \RuntimeException('Unexpected decision');
        }
        return $receipt['state'];
    }
}
