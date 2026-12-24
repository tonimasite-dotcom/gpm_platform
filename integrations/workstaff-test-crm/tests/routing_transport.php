<?php
// Pure stdin/stdout test double. No Laravel bootstrap, credentials, real requests or database.
require __DIR__ . '/../app/Services/Order/GpmAppOrderSync.php';
require __DIR__ . '/../app/Services/Order/GpmOrderRouting.php';

use App\Services\Order\GpmAppOrderSync;
use App\Services\Order\GpmOrderRouting;

function config($key) { return $key === 'app.url' ? GpmAppOrderSync::INSTANCE : null; }
function env($key, $fallback = null) { return $key === 'GPM_APP_API_URL' ? 'https://app-api.gpmbot.ru' : $fallback; }

final class FixtureChannel
{
    private $receipt;

    public function post($url, $body)
    {
        echo json_encode(['path' => parse_url($url, PHP_URL_PATH), 'body' => $body], JSON_THROW_ON_ERROR), "\n";
        $this->receipt = json_decode(fgets(STDIN), true, 512, JSON_THROW_ON_ERROR);
        return $this;
    }
    public function successful() { return true; }
    public function json() { return $this->receipt; }
}

$input = json_decode(fgets(STDIN), true, 512, JSON_THROW_ON_ERROR);
$client = new GpmOrderRouting(new FixtureChannel(), $input['order_id']);
$result = $client->send($input, 'sync_error');
echo json_encode($result, JSON_THROW_ON_ERROR), "\n";
