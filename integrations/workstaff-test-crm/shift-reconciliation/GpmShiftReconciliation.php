<?php

namespace App\Services\Order;

/** One order. Compare evidence only. No database or network access. */
final class GpmShiftReconciliation
{
    private const LIMIT = 200;
    private const ROW = ['crm_worker_id', 'revision', 'check_in', 'check_out',
        'duration_minutes', 'rounded_hours', 'payable_hours', 'amount_rub', 'rated', 'issues'];
    private const FACT = ['crm_worker_id', 'revision', 'check_in', 'check_out', 'payable_hours', 'amount_rub'];

    private static function check(bool $valid): void
    {
        if (!$valid) {
            throw new \DomainException('Некорректные данные сверки смены');
        }
    }

    private static function keys(array $data, array $keys): void
    {
        self::check(count($data) === count($keys) && !array_diff($keys, array_keys($data)));
    }

    private static function issues($codes): array
    {
        self::check(is_array($codes) && array_is_list($codes) && count($codes) <= 16);
        foreach ($codes as $code) {
            self::check(is_string($code) && preg_match('/^[a-z_]{1,48}$/D', $code));
        }
        return $codes;
    }

    private static function index(array $rows, array $keys, bool $allowManual = false): array
    {
        self::check(array_is_list($rows) && count($rows) <= self::LIMIT);
        $byId = $versions = [];
        foreach ($rows as $row) {
            self::keys($row, $keys);
            $id = $row['crm_worker_id'];
            $rev = $row['revision'];
            self::check(is_string($id) && preg_match('/^[1-9][0-9]{0,19}$/D', $id) && !isset($byId[$id]));
            // A manual TS assignment has no GPM revision and always needs review.
            if ($rev !== null || !$allowManual) {
                self::check(is_string($rev) && preg_match('/^[a-f0-9]{32}$/D', $rev) && !isset($versions[$rev]));
                $versions[$rev] = true;
            }
            foreach (['duration_minutes', 'rounded_hours', 'payable_hours', 'amount_rub'] as $field) {
                if (isset($row[$field])) {
                    self::check(is_int($row[$field]) && $row[$field] >= 0);
                }
            }
            $byId[$id] = $row;
        }
        ksort($byId, SORT_STRING);
        return $byId;
    }

    private static function micros($value): int
    {
        self::check(is_string($value) && preg_match(
            '/^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:0\d|1[0-4]):[0-5]\d)$/D', $value));
        $date = new \DateTimeImmutable($value);
        self::check($date->format('Y-m-d\TH:i:s') === substr($value, 0, 19));
        return $date->getTimestamp() * 1000000 + (int) $date->format('u');
    }

    private static function identity(array $body, array $ts): void
    {
        self::check($body['source_instance'] === GpmAppOrderSync::INSTANCE
            && $body['order_id'] === $ts['order_id'] && $body['sender_crm_id'] === $ts['sender_crm_id']);
    }

    public static function compare(array $ts, array $gpm, ?array $facts = null): array
    {
        self::keys($gpm, ['protocol', 'source_instance', 'order_id', 'sender_crm_id', 'status',
            'scheduled_at', 'mode', 'rate', 'min_hours', 'planned_hours', 'slots', 'unmatched', 'issues', 'rows']);
        self::identity($gpm, $ts);
        self::check($gpm['protocol'] === 'gpm-ts-shift-v1'
            && in_array($gpm['status'], ['PROCESSED', 'IN_PROCESS', 'DONE_PENDING', 'CONVERTED'], true)
            && in_array($ts['status'], ['open', 'in_progress', 'completed'], true)
            && is_int($gpm['unmatched']) && $gpm['unmatched'] >= 0 && $gpm['unmatched'] <= self::LIMIT);
        self::check(in_array($gpm['mode'], ['rate', 'shift', null], true));
        $issues = self::issues($gpm['issues']);
        $local = self::index($ts['rows'], ['crm_worker_id', 'revision'], true);
        $remote = self::index($gpm['rows'], self::ROW);
        if (!$remote || $gpm['unmatched'] || count($remote) !== $gpm['slots']
            || array_keys($local) !== array_keys($remote)) {
            $issues[] = 'roster_mismatch';
        }
        if (self::micros($ts['scheduled_at']) !== self::micros($gpm['scheduled_at'])) {
            $issues[] = 'schedule_mismatch';
        }
        foreach (['rate' => 1000000000, 'planned_hours' => 24, 'min_hours' => 24, 'slots' => 100] as $key => $max) {
            self::check(is_int($ts[$key]) && $ts[$key] > 0 && $ts[$key] <= $max);
            self::check($gpm[$key] === null || is_int($gpm[$key]));
            if ($ts[$key] !== $gpm[$key]) {
                $issues[] = $key . '_mismatch';
            }
        }
        $accepted = $gpm['status'] === 'CONVERTED';
        $finished = $accepted || $gpm['status'] === 'DONE_PENDING';
        if ($accepted !== ($ts['status'] === 'completed')) {
            $issues[] = 'closure_mismatch';
        }
        if (!in_array($gpm['mode'], ['rate', 'shift'], true)) {
            $issues[] = 'unknown_mode';
        }

        // TS payroll columns have no agreed mapping. Accept an independent
        // read-only extract only when explicitly supplied via the command.
        $recorded = [];
        if ($facts !== null) {
            self::keys($facts, ['source_instance', 'order_id', 'sender_crm_id', 'mode', 'accepted', 'rows']);
            self::identity($facts, $ts);
            self::check(is_bool($facts['accepted']) && in_array($facts['mode'], ['rate', 'shift'], true));
            $recorded = self::index($facts['rows'], self::FACT);
            if ($facts['accepted'] !== $accepted) {
                $issues[] = 'acceptance_mismatch';
            }
            if ($facts['mode'] !== $gpm['mode']) {
                $issues[] = 'mode_mismatch';
            }
            if (array_keys($recorded) !== array_keys($remote)) {
                $issues[] = 'extract_roster_mismatch';
            }
        }

        $sum = 0;
        $results = [];
        $blocked = false;
        foreach ($remote as $id => $row) {
            $errors = self::issues($row['issues']);
            if (($local[$id]['revision'] ?? null) !== $row['revision']) {
                $errors[] = 'assignment_mismatch';
            }
            self::check(is_bool($row['rated']));
            if ($accepted && !$row['rated']) {
                $errors[] = 'rating_missing';
            }
            $start = $row['check_in'] === null ? null : self::micros($row['check_in']);
            $end = $row['check_out'] === null ? null : self::micros($row['check_out']);
            $expected = null;
            if ($start === null || $end === null || $end <= $start) {
                $errors[] = 'incomplete_interval';
            } else {
                // Use the unrounded interval, even if the display rounds 60:01 to 60 minutes.
                $elapsed = $end - $start;
                $hours = intdiv($elapsed - 1, 3600000000) + 1;
                $minutes = (int) round($elapsed / 60000000, 0, PHP_ROUND_HALF_EVEN);
                if ($row['rounded_hours'] !== $hours || $row['duration_minutes'] !== $minutes) {
                    $errors[] = 'duration_mismatch';
                }
                if ($finished && !$errors && in_array($gpm['mode'], ['rate', 'shift'], true)) {
                    $payable = $gpm['mode'] === 'shift' ? null : max($hours, $ts['min_hours']);
                    $expected = ($payable ?? 1) * $ts['rate'];
                    if ($row['payable_hours'] !== $payable || $row['amount_rub'] !== $expected) {
                        $errors[] = 'amount_mismatch';
                    }
                }
            }
            if ($expected === null && ($row['amount_rub'] !== null || $row['payable_hours'] !== null)) {
                $errors[] = 'unsupported_amount';
            }
            if (isset($recorded[$id])) {
                $fact = $recorded[$id];
                if ($fact['revision'] !== $row['revision']) {
                    $errors[] = 'extract_revision_mismatch';
                }
                if ($start !== self::micros($fact['check_in']) || $end !== self::micros($fact['check_out'])) {
                    $errors[] = 'extract_attendance_mismatch';
                }
                if ($fact['payable_hours'] !== $row['payable_hours'] || $fact['amount_rub'] !== $row['amount_rub']) {
                    $errors[] = 'extract_amount_mismatch';
                }
            }
            $blocked = $blocked || (bool) $errors;
            $sum += $expected ?? 0;
            $results[] = [
                'crm_worker_id' => (string) $id, 'check_in' => $row['check_in'], 'check_out' => $row['check_out'],
                'minutes' => $row['duration_minutes'], 'rounded_hours' => $row['rounded_hours'],
                'payable_hours' => $row['payable_hours'], 'rated' => $row['rated'],
                'gpm_rub' => $row['amount_rub'], 'calculated_rub' => $expected,
                'extract_rub' => $recorded[$id]['amount_rub'] ?? null,
                'issues' => array_values(array_unique($errors)),
            ];
        }
        $review = $issues || $blocked;
        return [
            'order_id' => $gpm['order_id'], 'gpm_status' => $gpm['status'], 'ts_status' => $ts['status'],
            'gpm_mode' => $gpm['mode'], 'gpm_rate' => $gpm['rate'], 'ts_rate' => $ts['rate'],
            'gpm_min_hours' => $gpm['min_hours'], 'ts_min_hours' => $ts['min_hours'],
            'unmatched' => $gpm['unmatched'], 'issues' => $issues, 'rows' => $results,
            'result' => $review ? 'review' : (!$finished ? 'in_progress' : ($accepted ? 'accepted' : 'pending')),
            'compared_total_rub' => !$review && $finished ? $sum : null,
            'ts_extract' => $facts === null ? 'not_checked' : ($review || !$finished ? 'review' : 'matched'),
        ];
    }
}
