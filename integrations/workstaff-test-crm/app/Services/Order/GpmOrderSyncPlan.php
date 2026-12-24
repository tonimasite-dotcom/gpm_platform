<?php

namespace App\Services\Order;

/** Legacy three-way merge, with optional TS authority over linked order conditions. */
class GpmOrderSyncPlan
{
    public static function make(array $baseCrm, array $baseApp, array $crm, array $app, bool $tsAuthority = false): array
    {
        $toApp = [];
        $toCrm = [];
        $conflicts = [];
        foreach ($crm as $field => $value) {
            if (!array_key_exists($field, $app)) {
                continue;
            }
            $crmChanged = !array_key_exists($field, $baseCrm) || $value !== $baseCrm[$field];
            $appChanged = !array_key_exists($field, $baseApp) || $app[$field] !== $baseApp[$field];
            if ($tsAuthority) {
                // A manual GPM approval can mirror a TS edit. Stable differences
                // (e.g. historic rates) are not a reason to rewrite either side.
                if ($crmChanged && $value !== $app[$field]) {
                    $toApp[$field] = $value;
                    if ($appChanged) {
                        $conflicts[] = $field;
                    }
                } elseif ($appChanged && $value !== $app[$field]) {
                    $conflicts[] = $field;
                }
                continue;
            }
            if ($appChanged) {
                if ($value !== $app[$field]) {
                    $toCrm[$field] = $app[$field];
                    if ($crmChanged) {
                        $conflicts[] = $field;
                    }
                }
            } elseif ($crmChanged && $value !== $app[$field]) {
                $toApp[$field] = $value;
            }
        }
        return ['to_app' => $toApp, 'to_crm' => $toCrm, 'conflicts' => $conflicts];
    }
}
