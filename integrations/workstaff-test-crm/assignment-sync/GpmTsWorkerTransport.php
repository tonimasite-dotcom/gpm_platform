<?php

namespace App\Services\Gpm;

use App\Services\Order\GpmAppOrderSync;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

final class GpmTsWorkerTransport
{
    private const API = 'https://app-api.gpmbot.ru';

    public static function enabled(string $flag): bool
    {
        return rtrim((string) config('app.url'), '/') === GpmAppOrderSync::INSTANCE
            && filter_var(env($flag, false), FILTER_VALIDATE_BOOLEAN);
    }

    public static function assertTsScope(): void
    {
        $database = (string) env('GPM_TS_WORKER_SYNC_DATABASE', '');
        $socket = (string) env('GPM_TS_WORKER_SYNC_SOCKET', '');
        $connection = DB::connection();
        if (rtrim((string) config('app.url'), '/') !== GpmAppOrderSync::INSTANCE
            || $database === '' || $connection->getDatabaseName() !== $database
            || $socket === '' || $connection->getConfig('unix_socket') !== $socket) {
            throw new \RuntimeException('Нужны отдельная база и сокет TS');
        }
    }

    public static function token(): string
    {
        if (rtrim((string) env('GPM_APP_API_URL', ''), '/') !== self::API) {
            return '';
        }
        return (string) env('GPM_APP_API_TOKEN', '');
    }

    public function assignments(string $orderNumber, string $sender): array
    {
        return $this->request('/app-api/integration/crew-attendance/' . rawurlencode($orderNumber), [
            'operation' => 'approved_workers_sync',
            'source_instance' => GpmAppOrderSync::INSTANCE,
            'sender_crm_id' => $sender,
        ]);
    }

    public function assignmentState(string $number, string $sender, array $binding = []): array
    {
        return $this->request('/app-api/integration/ts-assignment/' . rawurlencode($number), [
            'operation' => $binding ? 'bind' : 'inspect',
            'source_instance' => GpmAppOrderSync::INSTANCE,
            'sender_crm_id' => $sender,
        ] + $binding);
    }

    public function roster(string $number, string $sender, array $rows = []): array
    {
        $payload = [
            'operation' => $rows ? 'confirm' : 'inspect',
            'source_instance' => GpmAppOrderSync::INSTANCE,
            'sender_crm_id' => $sender,
        ];
        if ($rows) {
            $payload['rows'] = array_values($rows);
        }
        return $this->request('/app-api/integration/ts-assignment-roster/' . rawurlencode($number), $payload);
    }

    public function shiftSnapshot(string $number, string $sender): array
    {
        if ($number === '' || $number !== (string) env('GPM_TS_SHIFT_RECONCILIATION_ORDER', '')) {
            throw new \DomainException('Заявка не выбрана для сверки');
        }
        return $this->request('/app-api/integration/ts-shift-reconciliation/' . rawurlencode($number), [
            'source_instance' => GpmAppOrderSync::INSTANCE,
            'sender_crm_id' => $sender,
        ]);
    }

    public function statuses(string $cursor): array
    {
        return $this->request('/app-api/integration/ts-worker-statuses', [
            'source_instance' => GpmAppOrderSync::INSTANCE,
            'cursor' => $cursor,
        ]);
    }

    private function request(string $path, array $payload): array
    {
        self::assertTsScope();
        $token = self::token();
        if ($token === '') {
            throw new \RuntimeException('Связь с GPM не настроена');
        }
        $response = Http::connectTimeout(3)->timeout(6)->withOptions(['allow_redirects' => false])
            ->acceptJson()->asJson()->withHeaders(['X-GPM-App-Token' => $token])
            ->post(self::API . $path, $payload);
        if (!$response->successful() || !is_array($response->json())) {
            throw new \RuntimeException('Не удалось получить данные GPM', $response->status());
        }
        return $response->json();
    }
}
