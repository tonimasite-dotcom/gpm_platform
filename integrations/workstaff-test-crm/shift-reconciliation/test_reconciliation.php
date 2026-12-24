<?php
// Pipe only synthetic fixtures from test_shift_reconciliation.py. No Laravel bootstrap.
use App\Services\Order\GpmShiftReconciliation;

require_once __DIR__ . '/../app/Services/Order/GpmAppOrderSync.php';
require_once __DIR__ . '/GpmShiftReconciliation.php';

$input = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
try {
    echo json_encode(GpmShiftReconciliation::compare($input['ts'], $input['gpm'], $input['facts']),
        JSON_THROW_ON_ERROR);
} catch (\DomainException $e) {
    echo '{"invalid":true}';
}
