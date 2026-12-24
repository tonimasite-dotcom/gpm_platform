<?php
// Standalone failure-injection tests. No Laravel bootstrap, real database,
// credentials or network requests are used.
namespace {
    $GLOBALS['fixture_dir'] = sys_get_temp_dir() . '/gpm-sync-test-' . bin2hex(random_bytes(6));
    $GLOBALS['crm_url'] = 'https://ts.workstaffcrm.ru';
    $GLOBALS['sync_enabled'] = true;
    $GLOBALS['write_failure'] = false;
    function config($name, $default = null) { return $name === 'app.url' ? $GLOBALS['crm_url'] : $default; }
    function env($name, $default = null) {
        return ['GPM_APP_API_URL' => 'https://app-api.gpmbot.ru', 'GPM_APP_API_TOKEN' => 'synthetic-token',
            'GPM_APP_ORDER_SYNC_ENABLED' => $GLOBALS['sync_enabled'],
            'GPM_TS_ORDER_LIFECYCLE_ENABLED' => $GLOBALS['lifecycle'] ?? false,
            'GPM_APP_CREW_LEADER_SYNC_ENABLED' => $GLOBALS['crew_leader_enabled'] ?? false][$name] ?? $default;
    }
    function storage_path($suffix) { return $GLOBALS['fixture_dir'] . '/' . $suffix; }
    function optional($value) { return $value ?: (object) ['name' => null]; }
    function now() { return \Carbon\Carbon::parse('2026-10-13T12:00:00+00:00'); }
    function check($value, $message) { if (!$value) { throw new \RuntimeException($message); } }
}
namespace Carbon {
    class Carbon extends \DateTimeImmutable {
        public static function parse($value) { return $value instanceof self ? $value : new self($value); }
        public function utc() { return $this->setTimezone(new \DateTimeZone('UTC')); }
        public function toIso8601String() { return $this->format('c'); }
    }
}
namespace App\Models {
    class User {
        public $active = true;
        public $gpm_app_crm_id = '1';
        public function hasAnyRole($roles) { return true; }
        public static function find($id) {
            if (!$id) return null;
            $user = new self;
            $user->gpm_app_crm_id = (string) $id;
            return $user;
        }
    }
    class Order {
        public $logist_id = 1;
        public const STATUS_JOB = 2, STATUS_COMPLETED = 3, STATUS_RETURNED = 4, STATUS_DELETE = 5;
        public static $rows = [];
        public $id = 1, $order_number = '033/25', $status_id = 2, $city = 'Test city';
        public $address = 'Test address', $street = 'Test street', $house = '3';
        public $note = 'Test note', $info = '', $additional = [], $coords = '[55.7,37.6]';
        public $completion_date, $duration = 6, $min_time = 4, $loader_count = 2;
        public $workers_cost = 500, $customer_cost = 1000, $metro_id = null, $metroStation = null;
        public function __construct() { $this->completion_date = \Carbon\Carbon::parse('2026-10-13T09:00:00+03:00'); }
        public static function find($id) { return isset(self::$rows[$id]) ? clone self::$rows[$id] : null; }
        public static function whereKey($id) { return new OrderQuery($id); }
        public function loadMissing($relations) { return $this; }
        public function unsetRelation($relation) { return $this; }
        public function save() { self::$rows[$this->id] = clone $this; return true; }
    }
    class OrderQuery {
        private $id;
        public function __construct($id) { $this->id = $id; }
        public function lockForUpdate() { return $this; }
        public function firstOrFail() { return Order::find($this->id); }
    }
}
namespace App\Models\Reference {
    class MetroStation {
        public static function where($field, $value) { throw new \RuntimeException('Synthetic invalid metro'); }
    }
}
namespace Illuminate\Support\Facades {
    class Log {
        public static $messages = [];
        public static function warning($message, $context = []) { self::$messages[] = [$message, $context]; }
        public static function info($message, $context = []) { self::$messages[] = [$message, $context]; }
    }
    class DB {
        public static $commitFailure = false;
        public static $failStateAfterCommit = false;
        public static function transaction($callback) {
            $before = \App\Models\Order::$rows;
            try {
                $result = $callback();
                if (self::$commitFailure) { throw new \RuntimeException('Synthetic commit failure'); }
                if (self::$failStateAfterCommit) { $GLOBALS['write_failure'] = true; }
                return $result;
            } catch (\Throwable $error) {
                \App\Models\Order::$rows = $before;
                throw $error;
            }
        }
    }
    class Http {
        public static $app, $calls = [], $getStatus = 200, $revisionRace = false;
        public static function timeout($seconds) { return new FakeRequest; }
        public static function revision() { return hash('sha256', json_encode(self::$app['fields'])); }
        public static function snapshot() { return array_merge(self::$app, ['revision' => self::revision()]); }
    }
    class FakeResponse {
        private $status, $data;
        public function __construct($status, $data) { $this->status = $status; $this->data = $data; }
        public function successful() { return $this->status >= 200 && $this->status < 300; }
        public function status() { return $this->status; }
        public function json($key = null) { return $key === null ? $this->data : ($this->data[$key] ?? null); }
    }
    class FakeRequest {
        public function acceptJson() { return $this; }
        public function asJson() { return $this; }
        public function withHeaders($headers) { \check($headers['X-GPM-App-Token'] === 'synthetic-token', 'Integration token required'); return $this; }
        public function get($url) {
            Http::$calls[] = ['GET', $url];
            if (strpos($url, '/crm-logists/') !== false) {
                $code = basename($url);
                return new FakeResponse(200, ['account_id' => 'user-' . $code, 'crm_logist_id' => $code]);
            }
            return new FakeResponse(Http::$getStatus, Http::snapshot());
        }
        public function post($url, $body) {
            Http::$calls[] = ['POST', $url, $body];
            \check(strpos($url, '/order-lifecycle/033%2F25') !== false, 'Wrong lifecycle URL');
            $life = &Http::$app['lifecycle'];
            if ($body['version'] !== $life['version']) return new FakeResponse(409, []);
            $life['version'] = hash('sha256', $life['version']);
            $action = $body['action'];
            if ($action === 'owner') {
                Http::$app['logist_account_id'] = 'user-' . $body['new_crm_id'];
            } elseif (in_array($action, ['owner_missing', 'sync_error', 'sync_ok'], true)) {
                $life['incident'] = $action === 'sync_ok' ? null : $action;
            } else {
                $life['state'] = $action === 'resume' ? 'open'
                    : (!$body['clear'] ? 'review' : ($action === 'prepare' ? 'pending' : 'cancelled'));
                $life['event'] = $body['event'];
                if ($life['state'] === 'cancelled') Http::$app['status'] = 'JUNK';
            }
            if (!empty($GLOBALS['lost_reply'])) {
                $GLOBALS['lost_reply'] = false;
                throw new \RuntimeException('Lost reply after commit');
            }
            return new FakeResponse(200, $life);
        }
        public function patch($url, $body) {
            Http::$calls[] = ['PATCH', $url, $body];
            if (Http::$revisionRace) { Http::$app['fields']['price_per_hour'] = 950; }
            if ($body['revision'] !== Http::revision()) { return new FakeResponse(409, []); }
            \check($body['source_instance'] === 'https://ts.workstaffcrm.ru', 'Wrong CRM instance');
            Http::$app['fields'] = array_merge(Http::$app['fields'], $body['fields']);
            return new FakeResponse(200, Http::snapshot());
        }
    }
}
namespace App\Services\Order {
    class GpmCrewLeaderSync {
        public static $calls = 0;
        public function sync($order) { self::$calls++; return true; }
    }
    function file_put_contents($path, $data) {
        return $GLOBALS['write_failure'] ? false : \file_put_contents($path, $data);
    }
}
namespace {
    require __DIR__ . '/../app/Services/Order/GpmOrderSyncPlan.php';
    require __DIR__ . '/../app/Services/Order/GpmAppOrderSync.php';
    require __DIR__ . '/../app/Services/Order/GpmOrderLifecycle.php';
    use App\Models\Order;
    use App\Services\Order\GpmAppOrderSync;
    use Illuminate\Support\Facades\DB;
    use Illuminate\Support\Facades\Http;

    $sync = new GpmAppOrderSync;
    $statePath = storage_path('app/gpm-app-sync/1.json');
    function fixture($sync) {
        $GLOBALS['crm_url'] = GpmAppOrderSync::INSTANCE;
        $GLOBALS['sync_enabled'] = true;
        $GLOBALS['write_failure'] = false;
        Http::$getStatus = 200; Http::$revisionRace = false; Http::$calls = [];
        DB::$commitFailure = false; DB::$failStateAfterCommit = false;
        $order = new Order; $order->save();
        $fields = $sync->crmFields($order);
        Http::$app = ['protocol' => GpmAppOrderSync::PROTOCOL, 'source_instance' => GpmAppOrderSync::INSTANCE,
            'order_id' => $order->order_number, 'status' => 'IN_PROCESS', 'fields' => $fields];
        $sync->rememberPublication($order, '+79990000000', array_merge($fields, ['source_instance' => GpmAppOrderSync::INSTANCE]), $fields);
        return $order;
    }
    function lifecycleFixture($sync) {
        $GLOBALS['lifecycle'] = true;
        $order = fixture($sync);
        $order->status_id = 1;
        $order->save();
        Http::$app['logist_account_id'] = 'user-1';
        Http::$app['status'] = 'PROCESSED';
        Http::$app['lifecycle'] = [
            'protocol' => 'gpm-ts-lifecycle-v1', 'state' => 'open', 'version' => str_repeat('a', 64),
            'source_instance' => GpmAppOrderSync::INSTANCE, 'order_id' => $order->order_number,
        ];
        return $order;
    }
    try {
        $order = fixture($sync);
        check($sync->syncOrder($order), 'Idle sync');
        check(count(Http::$calls) === 1, 'Idle sync only reads');
        check(strpos(Http::$calls[0][1], '033%2F25') !== false, 'Slash order numbers must be encoded');

        $order = fixture($sync);
        Order::$rows[1]->workers_cost = 600;
        check($sync->syncOrder($order), 'CRM rate edit');
        check(Http::$app['fields']['price_per_hour'] === 600, 'CRM rate must reach app');

        $order = fixture($sync);
        Http::$app['fields']['price_per_hour'] = 700;
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 700, 'App rate must reach CRM');
        Http::$calls = [];
        check($sync->syncOrder($order) && count(Http::$calls) === 1, 'No echo writes after app rate edit');

        $order = fixture($sync);
        Http::$app['fields']['price_per_hour'] = 720;
        $sync->rememberPublication($order, '+79990000000', array_merge(Http::$app['fields'],
            ['source_instance' => GpmAppOrderSync::INSTANCE]), $sync->crmFields($order));
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 720, 'First linkage must preserve legacy app edits');

        $order = fixture($sync);
        Order::$rows[1]->workers_cost = 600;
        Http::$app['fields']['price_per_hour'] = 700;
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 700, 'App wins simultaneous rate edit');

        $order = fixture($sync);
        Order::$rows[1]->workers_cost = 600;
        Http::$app['fields']['description'] = 'App note';
        check($sync->syncOrder($order), 'Different fields merge');
        check(Http::$app['fields']['price_per_hour'] === 600 && Order::$rows[1]->note === 'App note', 'Both directions in one merge');

        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Order::$rows[1]->workers_cost = 600;
        Http::$revisionRace = true;
        check(!$sync->syncOrder($order), 'Stale app revision must defer');
        check(file_get_contents($statePath) === $before, 'Stale revision must not advance baseline');
        check(Order::$rows[1]->workers_cost === 600, 'Rejected PATCH must not save CRM');
        Http::$revisionRace = false;
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 950, 'Retry must retain concurrent app edit');

        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Order::$rows[1]->workers_cost = 600;
        Http::$app['fields']['description'] = 'App note';
        DB::$commitFailure = true;
        check(!$sync->syncOrder($order), 'CRM commit failure must defer');
        check(file_get_contents($statePath) === $before && Order::$rows[1]->note === 'Test note', 'Failed commit must not advance baseline');
        DB::$commitFailure = false;
        check($sync->syncOrder($order) && Order::$rows[1]->note === 'App note', 'Commit retry must converge');

        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Http::$app['fields']['price_per_hour'] = 710;
        DB::$failStateAfterCommit = true;
        check(!$sync->syncOrder($order) && Order::$rows[1]->workers_cost === 710, 'Filesystem error occurs after commit');
        check(file_get_contents($statePath) === $before, 'Filesystem error keeps baseline');
        DB::$failStateAfterCommit = false; $GLOBALS['write_failure'] = false;
        check($sync->syncOrder($order), 'Filesystem retry must converge');

        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Http::$getStatus = 503;
        check(!$sync->syncOrder($order) && file_get_contents($statePath) === $before, 'HTTP failure keeps baseline');

        $order = fixture($sync);
        Http::$app['source_instance'] = 'https://workstaffcrm.ru';
        check(!$sync->syncOrder($order), 'Another CRM instance must be rejected');

        $order = fixture($sync);
        $GLOBALS['crm_url'] = 'https://workstaffcrm.ru';
        check(!$sync->syncOrder($order) && !Http::$calls, 'Main CRM must not contact the API');

        $order = fixture($sync);
        Http::$app['status'] = 'CONVERTED';
        Http::$app['fields']['price_per_hour'] = 900;
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 500, 'Closed app order is protected');

        $order = fixture($sync);
        Order::$rows[1]->status_id = Order::STATUS_COMPLETED;
        Http::$app['fields']['price_per_hour'] = 900;
        check($sync->syncOrder($order) && Order::$rows[1]->workers_cost === 500, 'Closed CRM order is protected');

        $order = fixture($sync);
        Http::$app['fields']['metro'] = 'Unknown metro';
        check(!$sync->syncOrder($order) && Order::$rows[1]->metro_id === null, 'Unknown CRM reference must not corrupt order');

        $order = fixture($sync);
        $order->id = 2; $order->save();
        check(!$sync->syncOrder($order) && !Http::$calls, 'Unlinked orders must not synchronize');
        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Order::$rows[1]->workers_cost = 630;
        Order::$rows[1]->status_id = 0;
        Http::$app['status'] = 'PROCESSED';
        $candidate = $sync->prepareModeration($order);
        check($candidate['fields']['price_per_hour'] === 630, 'Manual candidate stages CRM changes');
        check(Http::$app['fields']['price_per_hour'] === 500, 'Published version stays unchanged');
        check(file_get_contents($statePath) === $before && Order::$rows[1]->workers_cost === 630, 'Staging leaves baseline and CRM unchanged');
        check(count(array_filter(Http::$calls, function($call){return $call[0] !== 'GET';})) === 0, 'Staging has no PATCH');
        $order = fixture($sync);
        $before = file_get_contents($statePath);
        Http::$app['publication_review_hold'] = true;
        Order::$rows[1]->workers_cost = 640;
        check($sync->syncOrder($order), 'Pending review is a safe background skip');
        check(Http::$app['fields']['price_per_hour'] === 500 && file_get_contents($statePath) === $before, 'Cron cannot publish unreviewed fields');
        $order = fixture($sync);
        Http::$app['status'] = 'PROCESSED';
        $blocked = false;
        try { $sync->prepareModeration($order); } catch (\RuntimeException $error) { $blocked = true; }
        check($blocked, 'TS working status blocks manual moderation even if app is approved');
        $order = fixture($sync);
        $GLOBALS['crew_leader_enabled'] = true;
        Http::$app['publication_review_hold'] = true;
        check($sync->syncOrder($order), 'Leader handoff works during publication hold');
        check(\App\Services\Order\GpmCrewLeaderSync::$calls === 1, 'Handoff runs once inside existing order lock');
        $GLOBALS['crew_leader_enabled'] = false;
        $event = str_repeat('b', 32);
        $order = lifecycleFixture($sync);
        check($sync->syncOrder($order), 'Pin first owner');
        Order::$rows[1]->logist_id = 2;
        check($sync->syncOrder($order) && Http::$app['logist_account_id'] === 'user-2', 'Transfer verified TS owner');
        Http::$calls = [];
        check($sync->syncOrder($order) && !in_array('POST', array_column(Http::$calls, 0), true), 'No repeated transfer');
        Order::$rows[1]->logist_id = null;
        check(!$sync->syncOrder($order) && Http::$app['lifecycle']['incident'] === 'owner_missing', 'Alert on missing owner');

        $order = lifecycleFixture($sync);
        Http::$app['logist_account_id'] = 'unknown';
        check(!$sync->syncOrder($order) && Http::$app['logist_account_id'] === 'unknown', 'No historical account adoption');
        check(Http::$app['lifecycle']['incident'] === 'sync_error', 'Report ownership conflict');

        $order = lifecycleFixture($sync);
        Order::$rows[1]->workers_cost = 650;
        Http::$app['fields']['price_per_hour'] = 999;
        check($sync->syncOrder($order) && Http::$app['fields']['price_per_hour'] === 650, 'Authoritative TS edit');
        Http::$app['fields']['price_per_hour'] = 450;
        check(!$sync->syncOrder($order) && Order::$rows[1]->workers_cost === 650, 'Never overwrite TS from GPM drift');

        foreach ([Order::STATUS_DELETE, Order::STATUS_RETURNED, Order::STATUS_COMPLETED] as $status) {
            $order = lifecycleFixture($sync);
            Order::$rows[1]->status_id = $status;
            check($sync->syncOrder($order) && !Http::$calls, 'A closed status alone cannot cancel a shift');
        }
        $order = lifecycleFixture($sync);
        Http::$getStatus = 503;
        try { $sync->cancellation($order, $event, 'prepare', true); } catch (\RuntimeException $ignored) {}
        check(Http::$app['lifecycle']['state'] === 'open', 'Failure before GPM received intent');
        Http::$getStatus = 200;
        check($sync->syncOrder($order) && Http::$app['lifecycle']['state'] === 'pending', 'Pending intent replayed');
        check($sync->cancellation($order, $event, 'prepare', true) === 'pending', 'Repeat preparation');
        $GLOBALS['lost_reply'] = true;
        try { $sync->cancellation($order, $event, 'confirm', true); } catch (\RuntimeException $ignored) {}
        check(Http::$app['status'] === 'JUNK', 'Final cancellation reached GPM');
        Http::$calls = [];
        check($sync->syncOrder($order) && array_column(Http::$calls, 0) === ['GET'], 'Read back receipt after lost reply');
        check($sync->cancellation($order, $event, 'confirm', true) === 'cancelled', 'Confirmation idempotent');

        $order = lifecycleFixture($sync);
        check($sync->cancellation($order, $event, 'prepare') === 'review', 'Unknown work or pay requires review');
        $blocked = false;
        try { $sync->cancellation($order, $event, 'confirm', true); } catch (\RuntimeException $e) { $blocked = true; }
        check($blocked && Http::$app['status'] === 'PROCESSED', 'Cannot bypass manual review');
        check($sync->cancellation($order, $event, 'resume') === 'open', 'Explicitly resume recruitment');
        Order::$rows[1]->status_id = Order::STATUS_JOB;
        check($sync->cancellation($order, str_repeat('c', 32), 'prepare', true) === 'review', 'Active TS work protected');

        $GLOBALS['crm_url'] = 'https://unrelated.invalid';
        Http::$calls = [];
        $blocked = false;
        try { $sync->cancellation($order, $event, 'prepare', true); } catch (\RuntimeException $e) { $blocked = true; }
        check($blocked && !Http::$calls, 'Reject non-TS scope before posting');
        echo "GPM sync service: lifecycle, routing, retries, conflict handling and legacy checks passed\n";
    } finally {
        // Only files created by this test, inside its unique fixture directory.
        foreach (glob(storage_path('app/gpm-app-sync/*')) ?: [] as $path) { unlink($path); }
        foreach (['app/gpm-app-sync', 'app', ''] as $path) {
            $directory = $GLOBALS['fixture_dir'] . ($path !== '' ? '/' . $path : '');
            if (is_dir($directory)) { rmdir($directory); }
        }
    }
}
