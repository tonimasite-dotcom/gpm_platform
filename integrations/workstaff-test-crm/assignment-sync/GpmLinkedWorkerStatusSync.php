<?php

namespace App\Services\Gpm;

use App\Models\User;
use App\Services\Order\GpmAppOrderSync;
use App\Services\Order\GpmApprovedWorkersPlan;
use Illuminate\Support\Facades\DB;

final class GpmLinkedWorkerStatusSync
{
    private const PROTOCOL = 'gpm-ts-linked-worker-status-v1';
    private const DIRECTORY = 'app/gpm-linked-worker-statuses';
    private const ID_PATTERN = '/^[1-9][0-9]{0,19}$/D';
    private const PROFILE_PATTERN = '/^gpm_[a-f0-9]{64}$/D';
    private const PROOF_PATTERN = '/^[a-f0-9]{64}$/D';

    public function run(bool $dryRun = false): array
    {
        $totals = ['updated' => 0, 'unchanged' => 0, 'deferred' => 0];
        if (!$dryRun && !GpmTsWorkerTransport::enabled('GPM_TS_WORKER_STATUS_SYNC_ENABLED')) {
            return $totals;
        }
        GpmTsWorkerTransport::assertTsScope();
        if ($dryRun) {
            return $this->applyPage((new GpmTsWorkerTransport())->statuses(''), '', true);
        }

        $directory = $this->directory();
        $path = $directory . '/sync.lock';
        if (is_link($path)) {
            throw new \RuntimeException('Некорректный файл блокировки статусов TS');
        }
        $lock = fopen($path, 'c');
        if (!$lock) {
            throw new \RuntimeException('Не удалось открыть блокировку статусов TS');
        }
        try {
            chmod($path, 0600);
            if (!flock($lock, LOCK_EX | LOCK_NB)) {
                return $totals;
            }
            $cursorPath = $directory . '/cursor.json';
            $cursor = self::read($cursorPath)['cursor'] ?? '';
            if (!is_string($cursor) || ($cursor !== '' && !preg_match(self::ID_PATTERN, $cursor))) {
                throw new \RuntimeException('Некорректная сохраненная страница статусов TS');
            }
            $page = (new GpmTsWorkerTransport())->statuses($cursor);
            $result = $this->applyPage($page, $cursor, false);
            $this->write($cursorPath, ['cursor' => $page['next_cursor']]);
            return $result;
        } finally {
            fclose($lock);
        }
    }

    private function applyPage(array $page, string $cursor, bool $dryRun): array
    {
        $rows = $this->validatePage($page, $cursor);
        $totals = ['updated' => 0, 'unchanged' => 0, 'deferred' => 0];
        if (!$rows) {
            return $totals;
        }
        $workers = User::whereIn('id', array_keys($rows))->where('active', 1)->with('roles')->get();
        $phones = [];
        foreach ($workers as $worker) {
            if ($worker->getRoleNames()->all() === ['loader']) {
                $phones[(string) $worker->id] = self::phone($worker->phone);
            }
        }

        $counts = array_fill_keys(array_filter(array_values($phones)), 0);
        if ($counts) {
            foreach (DB::table('users')->whereNotNull('phone')->select('phone')->cursor() as $candidate) {
                $phone = self::phone($candidate->phone);
                if ($phone !== null && isset($counts[$phone])) {
                    ++$counts[$phone];
                }
            }
        }

        $profiles = [];
        foreach (self::records() as $id => $record) {
            $profiles[$record['profile_id']][] = (string) $id;
        }
        foreach ($rows as $id => $event) {
            $id = (string) $id;
            $phone = $phones[$id] ?? null;
            $profile = $event['profile_id'];
            $path = self::path($id);
            $old = self::read($path);
            if ($phone === null || ($counts[$phone] ?? 0) !== 1 || !self::matchingProof($event, $id, $phone)
                || ($old === null && (file_exists($path) || is_link($path)))
                || ($old !== null && ($old['profile_id'] ?? null) !== $profile)
                || array_diff($profiles[$profile] ?? [], [$id])) {
                ++$totals['deferred'];
                continue;
            }

            $next = [
                'profile_id' => $profile,
                'phone_proof' => $event['phone_proof'],
                'verifications' => GpmApprovedWorkersPlan::mergeVerificationEvents(
                    $event['verifications'], $old['verifications'] ?? []
                ),
            ];
            if ($next === $old) {
                ++$totals['unchanged'];
                continue;
            }
            if (!$dryRun) {
                $this->write($path, $next);
            }
            ++$totals['updated'];
        }
        return $totals;
    }

    private function validatePage(array $page, string $cursor): array
    {
        if (($page['protocol'] ?? null) !== self::PROTOCOL
            || ($page['source_instance'] ?? null) !== GpmAppOrderSync::INSTANCE
            || !is_array($page['rows'] ?? null) || count($page['rows']) > 50
            || !is_string($page['next_cursor'] ?? null)
            || ($page['next_cursor'] !== ''
                && (!preg_match(self::ID_PATTERN, $page['next_cursor']) || strcmp($page['next_cursor'], $cursor) <= 0))) {
            throw new \RuntimeException('Некорректная страница статусов GPM');
        }
        $result = [];
        $profiles = [];
        foreach ($page['rows'] as $row) {
            if (!is_array($row) || count($row) !== 4
                || !is_string($row['crm_worker_id'] ?? null) || !preg_match(self::ID_PATTERN, $row['crm_worker_id'])
                || !is_string($row['profile_id'] ?? null) || !preg_match(self::PROFILE_PATTERN, $row['profile_id'])
                || !is_string($row['phone_proof'] ?? null) || !preg_match(self::PROOF_PATTERN, $row['phone_proof'])
                || !is_array($row['verifications'] ?? null)
                || isset($result[$row['crm_worker_id']]) || isset($profiles[$row['profile_id']])) {
                throw new \RuntimeException('Некорректная карточка в обмене статусами GPM');
            }
            GpmApprovedWorkersPlan::mergeVerificationEvents($row['verifications']);
            $result[$row['crm_worker_id']] = $row;
            $profiles[$row['profile_id']] = true;
        }
        return $result;
    }

    public static function statuses(int $id, ?string $rawPhone): ?array
    {
        $entry = self::read(self::path((string) $id));
        $phone = self::phone($rawPhone);
        if ($entry === null || $phone === null || !self::matchingProof($entry, (string) $id, $phone)) {
            return null;
        }
        return [
            'identity_status' => $entry['verifications']['identity']['status'] ?? null,
            'npd_status' => $entry['verifications']['npd']['status'] ?? null,
        ];
    }

    public static function linkedIds(): array
    {
        $records = self::records();
        $result = [];
        foreach (array_chunk(array_keys($records), 100) as $ids) {
            foreach (User::whereIn('id', $ids)->get(['id', 'phone']) as $worker) {
                $phone = self::phone($worker->phone);
                if ($phone !== null && self::matchingProof($records[$worker->id], (string) $worker->id, $phone)) {
                    $result[] = (int) $worker->id;
                }
            }
        }
        return $result;
    }

    private static function records(): array
    {
        $directory = storage_path(self::DIRECTORY);
        $result = [];
        if (is_link($directory) || !is_dir($directory)) {
            return $result;
        }
        foreach (glob($directory . '/[0-9]*.json') ?: [] as $path) {
            $id = basename($path, '.json');
            if (preg_match(self::ID_PATTERN, $id) && ($record = self::read($path)) !== null
                && is_string($record['profile_id'] ?? null) && preg_match(self::PROFILE_PATTERN, $record['profile_id'])) {
                $result[$id] = $record;
            }
        }
        return $result;
    }

    private static function phone(?string $value): ?string
    {
        $local = $value !== null && strlen($value) <= 64 ? str_replace('.', '', $value) : null;
        return GpmWorkerMatchPolicy::phone($local) ?? GpmWorkerMatchPolicy::phone($value, 'INT');
    }

    private static function matchingProof(array $entry, string $id, string $phone): bool
    {
        $token = GpmTsWorkerTransport::token();
        if ($token === '' || !is_string($entry['profile_id'] ?? null) || !preg_match(self::PROFILE_PATTERN, $entry['profile_id'])
            || !is_string($entry['phone_proof'] ?? null)) {
            return false;
        }
        $message = implode("\n", [self::PROTOCOL, $entry['profile_id'], $id, $phone]);
        return hash_equals(hash_hmac('sha256', $message, $token), $entry['phone_proof']);
    }

    private static function path(string $id): string
    {
        return storage_path(self::DIRECTORY . '/' . $id . '.json');
    }

    private function directory(): string
    {
        $path = storage_path(self::DIRECTORY);
        if (is_link($path) || (!is_dir($path) && !mkdir($path, 0700, true) && !is_dir($path))) {
            throw new \RuntimeException('Не удалось открыть каталог статусов TS');
        }
        return $path;
    }

    private static function read(string $path): ?array
    {
        if (is_link(dirname($path)) || is_link($path) || !is_file($path) || !is_readable($path)) {
            return null;
        }
        $value = json_decode((string) file_get_contents($path), true);
        return is_array($value) ? $value : null;
    }

    private function write(string $path, array $value): void
    {
        if (is_link($path)) {
            throw new \RuntimeException('Некорректный путь сохранения статусов TS');
        }
        $temporary = tempnam($this->directory(), '.status-');
        if ($temporary === false) {
            throw new \RuntimeException('Не удалось создать файл статусов TS');
        }
        try {
            chmod($temporary, 0600);
            if (file_put_contents($temporary, json_encode($value, JSON_THROW_ON_ERROR)) === false
                || !rename($temporary, $path)) {
                throw new \RuntimeException('Не удалось сохранить статусы TS');
            }
        } finally {
            if (is_file($temporary)) {
                unlink($temporary);
            }
        }
    }
}
