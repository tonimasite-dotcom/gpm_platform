<?php
require __DIR__ . '/GpmApprovedWorkersPlan.php';
use App\Services\Order\GpmApprovedWorkersPlan as Plan;

function expect($condition, string $message): void {
    if (!$condition) throw new RuntimeException($message);
}
function blocked(callable $fn): void {
    try { $fn(); } catch (RuntimeException $error) { return; }
    throw new RuntimeException('Invalid envelope must fail closed');
}
function event(string $status, string $id, string $submitted, ?string $reviewed): array {
    return ['status'=>$status, 'submission_id'=>$id, 'submitted_at'=>$submitted, 'reviewed_at'=>$reviewed];
}
function sample(array $rows, int $deferred=0): array {
    return ['protocol'=>Plan::PROTOCOL, 'source_instance'=>Plan::INSTANCE,
        'order_id'=>'SYNTHETIC/CREW', 'sender_crm_id'=>'1', 'eligible'=>true,
        'rows'=>$rows, 'deferred_count'=>$deferred];
}
if (in_array('--from-gpm', $argv, true)) {
    $snapshot = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
    // In-memory TS fixture only: apply the plan to the one original order.
    // These are not the native Laravel model or production database tables.
    $orders = ['SYNTHETIC/CREW'=>['workers'=>['303'], 'manual_rate'=>500],
               'SYNTHETIC/OTHER'=>['workers'=>['404'], 'manual_rate'=>700]];
    $original = 'SYNTHETIC/CREW';
    $unrelatedBefore = $orders['SYNTHETIC/OTHER'];
    $plan = Plan::make($snapshot, $original, '1', true, $orders[$original]['workers'], ['101','303'], 2);
    expect($plan['add'] === ['101'], 'Approved worker reaches original order, manual worker survives');
    expect(count($plan['status_updates']) === 2, 'Both verification statuses cross the contract');
    foreach ($plan['add'] as $id) $orders[$original]['workers'][] = $id;
    $receipts = [];
    foreach ($plan['status_updates'] as $entry) $receipts['id:' . $entry['crm_worker_id']][$entry['type']] = $entry['event'];
    expect($orders[$original] === ['workers'=>['303','101'], 'manual_rate'=>500], 'Original row changed only by adding one worker');
    expect($orders['SYNTHETIC/OTHER'] === $unrelatedBefore, 'Other order unchanged');
    $repeat = Plan::make($snapshot, $original, '1', true, $orders[$original]['workers'], ['101','303'], 2, $receipts);
    expect(!$repeat['add'] && !$repeat['status_updates'], 'Repeat causes no additional write');
    echo "Python-to-PHP contract passed\n";
    exit(0);
}
$d1='2026-01-01T10:00:00.000000+00:00';
$d2='2026-01-02T10:00:00.000000+00:00';
$d3='2026-01-03T10:00:00.000000+00:00';
$first=event('verified','doc-a',$d1,$d2);
$latest=event('pending','doc-b',$d3,null);
$row=['crm_worker_id'=>'101','verifications'=>['identity'=>$first,'npd'=>$first]];
$s=sample([$row],1);
$plan=Plan::make($s,'SYNTHETIC/CREW','1',true,['303'],['101','303'],2);
expect($plan['add']===['101'] && $plan['deferred_count']===1, 'Only accepted, linked workers; unlinked deferred');
expect(count($plan['status_updates'])===2,'Independent identity and NPD status receipts');
expect(Plan::make($s,'SYNTHETIC/CREW','1',true,['303','101'],['101','303'],2,
    ['id:101'=>['identity'=>$first,'npd'=>$first]])['status_updates']===[], 'Repeated status receipt is idle');
expect(Plan::make($s,'SYNTHETIC/CREW','1',true,['303','101'],['101','303'],2)['add']===[], 'Repeated assignment is idle');
$full=Plan::make($s,'SYNTHETIC/CREW','1',true,['303'],['101','303'],1);
expect(!$full['add'] && $full['deferred_count']===2, 'Manual worker may not be displaced to free slot');
$unavailable=Plan::make($s,'SYNTHETIC/CREW','1',true,['303'],['303'],2);
expect(!$unavailable['add'] && !$unavailable['status_updates'] && $unavailable['deferred_count']===2, 'Missing/inactive TS card deferred');
$new=sample([['crm_worker_id'=>'101','verifications'=>['identity'=>$latest]]]);
expect(count(Plan::make($new,'SYNTHETIC/CREW','1',true, ['101'],['101'],2,
    ['id:101'=>['identity'=>$first]])['status_updates'])===1, 'New submission resets older approval');
expect(Plan::make($s,'SYNTHETIC/CREW','1',true,['101'],['101'],2,
    ['id:101'=>['identity'=>$latest,'npd'=>$first]])['status_updates']===[], 'Late verification event ignored');
$invalidated=event('rejected','doc-a',$d1,$d3);
expect(count(Plan::make(sample([['crm_worker_id'=>'101','verifications'=>['identity'=>$invalidated]]]),
    'SYNTHETIC/CREW','1',true,['101'],['101'],2,['id:101'=>['identity'=>$first]])['status_updates'])===1, 'Profile change invalidates prior verification');
expect(Plan::make($s,'SYNTHETIC/CREW','1',false,['303'],['101','303'],2)['add']===[], 'Closed TS order unchanged');
$closed=sample([]);$closed['eligible']=false;
expect(Plan::make($closed,'SYNTHETIC/CREW','1',true,['303'],['303'],2)['add']===[], 'Closed GPM order unchanged');
blocked(function() use ($s){Plan::make($s,'OTHER/ORDER','1',true,[],['101'],2);});
blocked(function() use ($s){Plan::make($s,'SYNTHETIC/CREW','2',true,[],['101'],2);});
blocked(function() use ($s){$bad=$s;$bad['source_instance']='https://example.invalid';Plan::make($bad,'SYNTHETIC/CREW','1',true,[],['101'],2);});
blocked(function() use ($row){Plan::make(sample([$row,$row]),'SYNTHETIC/CREW','1',true,[],['101'],2);});
blocked(function() use ($s){$bad=$s;$bad['rows'][0]['phone']='forbidden';Plan::make($bad,'SYNTHETIC/CREW','1',true,[],['101'],2);});
blocked(function() use ($s){$bad=$s;$bad['rows'][0]['verifications']['identity']['status']='unexpected';Plan::make($bad,'SYNTHETIC/CREW','1',true,[],['101'],2);});
blocked(function() use ($s){Plan::make($s,'SYNTHETIC/CREW','1',true,['303','303'],['101'],2);});
$merged = Plan::mergeVerificationEvents(['identity'=>$first,'npd'=>$first]);
expect($merged === ['identity'=>$first,'npd'=>$first], 'Both linked-worker statuses recorded');
expect(Plan::mergeVerificationEvents(['identity'=>$latest],$merged) ===
    ['identity'=>$latest,'npd'=>$first], 'New identity status keeps the existing NPD status');
expect(Plan::mergeVerificationEvents(['identity'=>$first],['identity'=>$latest,'npd'=>$first]) ===
    ['identity'=>$latest,'npd'=>$first], 'Stale independent status leaves both receipts intact');
blocked(function() use ($first){Plan::mergeVerificationEvents(['other'=>$first]);});
echo "TS approved workers and linked status contract passed\n";

require_once __DIR__.'/../app/Services/Order/GpmAppOrderSync.php';
require_once __DIR__.'/GpmAssignmentRoster.php';
$envelope=['protocol'=>'gpm-ts-assignment-roster-v1','source_instance'=>Plan::INSTANCE,
           'order_id'=>'SYNTHETIC/CREW','sender_crm_id'=>'1','deferred_count'=>0];
$a=['state'=>'approved','revision'=>str_repeat('a',32),'crm_worker_id'=>'','phone_proof'=>str_repeat('1',64)];
$b=['state'=>'approved','revision'=>str_repeat('b',32),'crm_worker_id'=>'404','phone_proof'=>str_repeat('2',64)];
$c=['state'=>'declined','revision'=>str_repeat('c',32),'crm_worker_id'=>'101'];
$parse=static fn(array $rows,array $diff=[])=>\App\Services\Order\GpmAssignmentRoster::validate(
    $diff + ['rows'=>$rows] + $envelope, 'SYNTHETIC/CREW','1');
expect(count($parse([$a,$b,$c]))===3, 'Mixed decisions for three workers');
expect($parse([])===[], 'Empty list cannot remove anybody');
foreach ([
    [$a,$a], [$a,$b,['crm_worker_id'=>'404']+$c], [['phone'=>'unexpected']+$a],
    [['revision'=>'']+$b], [['crm_worker_id'=>'']+$c], [['state'=>'missing']+$c],
    [['phone_proof'=>$a['phone_proof']]+$b,$a], [null], ['bad'],
] as $cases) blocked(static fn()=>$parse($cases));
foreach (['sender_crm_id'=>'3','order_id'=>'OTHER','protocol'=>'v0','source_instance'=>'https://invalid.example',
          'deferred_count'=>-1] as $field=>$value) blocked(static fn()=>$parse([$b],[$field=>$value]));
echo "TS assignment roster envelope passed\n";
