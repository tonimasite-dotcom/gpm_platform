<?php
// Synthetic boundary for the command. No Laravel, network or database connections.
namespace Illuminate\Console {
    class Command
    {
        public $result;
        public function argument($name) { return '7'; }
        public function option($name) { return true; }
        public function line($line) { $this->result = json_decode($line, true, 16, JSON_THROW_ON_ERROR); }
        public function error($message) { $this->result = 'blocked'; }
    }
}

namespace Illuminate\Support\Facades {
    final class DB
    {
        public static function connection() { return new self(); }
        public function getDatabaseName() { return 'isolated'; }
        public function getConfig($key) { return $GLOBALS['case'] === 'scope' ? 'unknown' : 'isolated'; }
        public static function table($name) { return new self(); }
        public function where(...$args) { return $this; }
        public function orderBy($field) { return $this; }
        public function limit($count) { return $this; }
        public function get($fields)
        {
            return [(object) ['user_id' => 101, 'gpm_assignment_revision' => str_repeat('1', 32)],
                (object) ['user_id' => 102, 'gpm_assignment_revision' => str_repeat('2', 32)]];
        }
    }

    final class Http
    {
        public static $calls = 0;
        public static function connectTimeout($seconds) { return new self(); }
        public function timeout($seconds) { return $this; }
        public function withOptions($options)
        {
            if ($options['allow_redirects'] !== false) {
                throw new \LogicException();
            }
            return $this;
        }
        public function acceptJson() { return $this; }
        public function asJson() { return $this; }
        public function withHeaders($values) { return $this; }
        public function post($url, $payload)
        {
            ++self::$calls;
            if ($url !== 'https://app-api.gpmbot.ru/app-api/integration/ts-shift-reconciliation/SYNTHETIC%2FSHIFT'
                || $payload !== ['source_instance' => \App\Services\Order\GpmAppOrderSync::INSTANCE,
                    'sender_crm_id' => '1'] || $GLOBALS['case'] === 'offline') {
                throw new \LogicException();
            }
            return $this;
        }
        public function successful() { return true; }
        public function json() { return $GLOBALS['sample']['gpm']; }
    }
}

namespace App\Models {
    class Order
    {
        public const STATUS_NEW = 1, STATUS_ADVANCE = 2, STATUS_JOB = 3, STATUS_COMPLETED = 4;
        public $order_number = 'SYNTHETIC/SHIFT', $status_id = 4, $logist_id = 1, $completion_date;
        public $loader_count = 2, $workers_cost = '600.00', $min_time = 4, $duration = 8;
        public static function find($id)
        {
            $order = new self();
            $order->completion_date = $order;
            if ($GLOBALS['case'] === 'changed' && \Illuminate\Support\Facades\Http::$calls) {
                $order->logist_id = 2;
            }
            return $order;
        }
        public function toIso8601String() { return '2026-12-24T11:00:00+03:00'; }
        public function users() { return $this; }
        public function getTable() { return 'synthetic'; }
    }

    class User
    {
        public $active = true, $gpm_app_crm_id;
        public static function find($id)
        {
            $owner = new self();
            $owner->gpm_app_crm_id = $id;
            return $owner;
        }
        public function hasAnyRole($roles) { return true; }
    }
}

namespace {
    use App\Services\Order\GpmAppOrderSync;
    use Illuminate\Support\Facades\Http;

    require_once __DIR__ . '/../app/Services/Order/GpmAppOrderSync.php';
    require_once __DIR__ . '/../assignment-sync/GpmTsWorkerTransport.php';
    require_once __DIR__ . '/GpmShiftReconciliation.php';
    require_once __DIR__ . '/GpmReconcileShift.php';

    function env($name, $default)
    {
        return [
            'GPM_TS_SHIFT_RECONCILIATION_ORDER' => $GLOBALS['case'] === 'disabled' ? '' : 'SYNTHETIC/SHIFT',
            'GPM_TS_WORKER_SYNC_DATABASE' => 'isolated', 'GPM_TS_WORKER_SYNC_SOCKET' => 'isolated',
            'GPM_APP_API_URL' => 'https://app-api.gpmbot.ru', 'GPM_APP_API_TOKEN' => 'synthetic',
        ][$name] ?? $default;
    }
    function config($name) { return GpmAppOrderSync::INSTANCE; }
    function storage_path($path) { return $GLOBALS['argv'][1] . '/' . $path; }

    $sample = json_decode(fgets(STDIN), true, 16, JSON_THROW_ON_ERROR);
    $case = $sample['case'];
    $command = new App\Console\Commands\GpmReconcileShift();
    $code = $command->handle();
    echo json_encode(['code' => $code, 'calls' => Http::$calls, 'result' => $command->result], JSON_THROW_ON_ERROR);
}
