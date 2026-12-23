# Подготовка мобильной проверки GPM

23.12.2026. [Проверка](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51282807283) подготовила один отдельный тестовый профиль GPM и задание на одного исполнителя. Для него включился режим «Один исполнитель · свой QR». Временные файлы [PR № 79](https://github.com/tonimasite-dotcom/gpm_platform/pull/79) удалены в [PR № 80](https://github.com/tonimasite-dotcom/gpm_platform/pull/80). Дерево [main](https://github.com/tonimasite-dotcom/gpm_platform/commit/edeacd3a0f6ec7ea96dcd2b18ea148afc9c44778) совпало с состоянием до проверки.

## Границы проверки

Связь синтетического профиля подтверждена явно по ID. Проверка документов для этой задачи не проводилась. Два повторных обмена сохранили одно назначение без предупреждений. Подготовка не рассылала уведомления и не создавала отметок прихода или ухода. Основная CRM исключена из работ. Код приложения, схема, права, конфигурация и службы не менялись.

Нового выпуска GPM не было. Действуют API `46fe422` и веб-приложение `de746aa`. [CI](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51281643232) · [Резервная копия](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51275705204) · [Выпуск API](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51276176350).

## Следующий шаг

Проверить реальную подписку на каждом устройстве. Серверная готовность не подтверждает доставку. Место согласовать до первого QR. Проверить приход и уход с гостевым подтверждением и итог каждой отметки. Уведомления отправлять только на согласованные тестовые устройства. Отмену проверять после завершения остальных сценариев с заявкой.

[Промпт](PROMPT-FOR-CODEX.md) · [История предыдущей проверки](https://github.com/tonimasite-dotcom/gpm_platform/blob/f055c5770d21ddc10c4d3a9b67b0daef5417a86c/snapshots/2026-12-23-ts-roster/PROJECT_HANDOFF.md)
