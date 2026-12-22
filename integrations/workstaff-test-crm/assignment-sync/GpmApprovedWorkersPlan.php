<?php
namespace App\Services\Order;

/**
 * Side-effect-free contract for the isolated TS pilot. No ORM, network or file
 * writes. The native TS assignment service must be verified before an installer
 * is prepared. Never replace the complete roster or change CRM manual fields.
 */
final class GpmApprovedWorkersPlan
{
    const PROTOCOL = 'gpm-ts-approved-workers-pilot-v1';
    const INSTANCE = 'https://ts.workstaffcrm.ru';
    private const RANK = ['pending' => 0, 'verified' => 1, 'rejected' => 2];

    private static function id($value): string
    {
        if (!is_string($value) && !is_int($value)) {
            throw new \RuntimeException('Invalid CRM worker identity');
        }
        $id = (string) $value;
        if (!preg_match('/^[1-9][0-9]{0,19}$/D', $id)) {
            throw new \RuntimeException('Invalid CRM worker identity');
        }
        return $id;
    }

    private static function exact(array $value, array $keys): bool
    {
        return count($value) === count($keys) && !array_diff($keys, array_keys($value));
    }

    private static function index(array $ids): array
    {
        $result = [];
        foreach ($ids as $raw) {
            $id = self::id($raw);
            if (isset($result['id:' . $id])) throw new \RuntimeException('Duplicate CRM worker');
            $result['id:' . $id] = true;
        }
        return $result;
    }

    private static function time($value): bool
    {
        return is_string($value)
            && preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$/D', $value);
    }

    private static function version(array $event): array
    {
        if (!self::exact($event, ['status', 'submission_id', 'submitted_at', 'reviewed_at'])
            || !is_string($event['status']) || !array_key_exists($event['status'], self::RANK)
            || !is_string($event['submission_id']) || !preg_match('/^[A-Za-z0-9_-]{1,100}$/D', $event['submission_id'])
            || !self::time($event['submitted_at'])
            || ($event['reviewed_at'] !== null && !self::time($event['reviewed_at']))) {
            throw new \RuntimeException('Invalid verification status envelope');
        }
        if ($event['reviewed_at'] !== null && strcmp($event['reviewed_at'], $event['submitted_at']) < 0) {
            throw new \RuntimeException('Review precedes submission');
        }
        if (($event['status'] === 'pending') !== ($event['reviewed_at'] === null)) {
            throw new \RuntimeException('Inconsistent verification status');
        }
        return [$event['submitted_at'], $event['submission_id'], $event['reviewed_at'] ?? '', self::RANK[$event['status']]];
    }

    private static function newer(array $incoming, ?array $current): bool
    {
        $next = self::version($incoming);
        if ($current === null) return true;
        $prev = self::version($current);
        for ($i = 0; $i < 3; $i++) {
            $cmp = strcmp($next[$i], $prev[$i]);
            if ($cmp !== 0) return $cmp > 0;
        }
        return $next[3] > $prev[3];
    }

    public static function mergeVerificationEvents(array $incoming, array $current = []): array
    {
        foreach ($incoming as $type => $event) {
            if (!in_array($type, ['identity', 'npd'], true) || !is_array($event)) {
                throw new \RuntimeException('Invalid verification type');
            }
            if (self::newer($event, $current[$type] ?? null)) {
                $current[$type] = $event;
            }
        }
        ksort($current);
        return $current;
    }

    /**
     * $eligibleIds: freshly checked active TS loaders with an unambiguous card.
     * $statusReceipts: per-ID, per-type prior GPM status receipts (not manual CRM statuses).
     * $existingIds: freshly locked native TS roster. $orderOpen is the native
     * eligibility guard, not a status supplied by GPM. All are synthetic here.
     */
    public static function make(array $snapshot, string $orderNumber, string $senderId,
                                bool $orderOpen, array $existingIds, array $eligibleIds,
                                int $maxLoaders, array $statusReceipts = []): array
    {
        if (!self::exact($snapshot, ['protocol', 'source_instance', 'order_id', 'sender_crm_id', 'eligible', 'rows', 'deferred_count'])
            || $snapshot['protocol'] !== self::PROTOCOL || $snapshot['source_instance'] !== self::INSTANCE
            || $snapshot['order_id'] !== $orderNumber
            || $snapshot['sender_crm_id'] !== $senderId || !preg_match('/^[1-9][0-9]{0,8}$/D', $senderId)
            || !is_bool($snapshot['eligible']) || !is_array($snapshot['rows']) || count($snapshot['rows']) > 200
            || !is_int($snapshot['deferred_count']) || $snapshot['deferred_count'] < 0
            || $snapshot['deferred_count'] + count($snapshot['rows']) > 200 || $maxLoaders < 1) {
            throw new \RuntimeException('Invalid approved worker snapshot');
        }

        $plan = ['add' => [], 'status_updates' => [], 'deferred_count' => $snapshot['deferred_count']];
        $existing = self::index($existingIds);
        $eligible = self::index($eligibleIds);
        $seen = [];
        // Validate the entire envelope before planning any writes.
        foreach ($snapshot['rows'] as $row) {
            if (!is_array($row) || !self::exact($row, ['crm_worker_id', 'verifications'])
                || !is_string($row['crm_worker_id']) || !is_array($row['verifications'])) {
                throw new \RuntimeException('Invalid approved worker row');
            }
            $id = self::id($row['crm_worker_id']);
            if (isset($seen['id:' . $id])) throw new \RuntimeException('Duplicate approved worker');
            $seen['id:' . $id] = true;
            foreach ($row['verifications'] as $type => $event) {
                if (!in_array($type, ['identity', 'npd'], true) || !is_array($event)) {
                    throw new \RuntimeException('Invalid verification type');
                }
                self::version($event);
            }
        }
        if (!$orderOpen || !$snapshot['eligible']) {
            if (!$snapshot['eligible'] && ($snapshot['rows'] || $snapshot['deferred_count'])) {
                throw new \RuntimeException('Inconsistent ineligible snapshot');
            }
            return ['add' => [], 'status_updates' => [], 'deferred_count' => 0];
        }

        foreach ($snapshot['rows'] as $row) {
            $id = $row['crm_worker_id'];
            $key = 'id:' . $id;
            if (!isset($eligible[$key])) {
                ++$plan['deferred_count'];
                continue;
            }
            if (!isset($existing[$key])) {
                if (count($existing) >= $maxLoaders) {
                    ++$plan['deferred_count'];
                    continue;
                }
                $plan['add'][] = $id;
                $existing[$key] = true;
            }
            foreach ($row['verifications'] as $type => $event) {
                if (self::newer($event, $statusReceipts[$key][$type] ?? null)) {
                    $plan['status_updates'][] = ['crm_worker_id' => $id, 'type' => $type, 'event' => $event];
                }
            }
        }
        return $plan;
    }
}
