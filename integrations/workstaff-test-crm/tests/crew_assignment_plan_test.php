<?php

use App\Services\Order\GpmCrewAssignmentSync;

require_once __DIR__ . '/../app/Services/Order/GpmCrewAssignmentSync.php';

$existing = ['19'];
$desired = ['21', '21', '22'];
$available = ['21', '22'];
$add = GpmCrewAssignmentSync::additions($existing, $desired, $available, 3);
if ($add !== ['21', '22']) {
    throw new RuntimeException('Each worker must be added once');
}
$after = array_merge($existing, $add);
if ($after !== ['19', '21', '22'] || GpmCrewAssignmentSync::additions($after, $desired, $available, 3)) {
    throw new RuntimeException('Repeating the exchange must preserve the roster');
}
foreach ([[['21'], 3], [$available, 2]] as [$workers, $capacity]) {
    try {
        GpmCrewAssignmentSync::additions($existing, $desired, $workers, $capacity);
    } catch (DomainException $error) {
        continue;
    }
    throw new RuntimeException('Reject incomplete or over-capacity assignments before any write');
}
echo "TS assignment plan passed\n";
