# Рабочие ветки и материалы TS

Эти ветки сохранены отдельно от `main`. Для продолжения проверять их текущие версии и историю, выбирать только код, относящийся к поручению.

| Ветка | Назначение | Состояние |
| --- | --- | --- |
| [`work/ts-accepted-shift-20261227`](https://github.com/tonimasite-dotcom/gpm_platform/tree/ca1d4871f018f34326135bbaa8a19c3dac5ea095) | Новая TS, приемка, фактическое время и начисления | Код интеграции 4cb4f4a79cf7a0b6106ca94c65b7f8faa2976cfb. Тест двух исполнителей 29027dc6728b4e178d60cd1e3564c8bf039e7d10. CI [52165813285](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/52165813285) успешен. Обработчик установлен только в новой TS. |
| [`work/ts-attendance-reconciliation-20261224`](https://github.com/tonimasite-dotcom/gpm_platform/tree/76a32271b3bd82fc8be503c03c87db313906f20f) | Чтение и сверка источников часов, приемки и начислений | Отдельный проект сверки. CI [51660068362](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51660068362). Установки этого пакета нет. |
| [`work/gpm-ts-routing-alerts-20261224`](https://github.com/tonimasite-dotcom/gpm_platform/tree/4b5d2491fd19185f4bff7ad052671359660f226f) | Уведомления логистов и маршрутизация | CI [51656927779](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51656927779). Отдельная доработка без выпуска. |
| [`work/ts-orders-logist-alerts-20261224`](https://github.com/tonimasite-dotcom/gpm_platform/tree/c331ba735ca0919e8e78c11586a2dd6de49a8116) | Ранний вариант обмена и уведомлений | CI [51656113223](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51656113223). Исторический черновик. Отмена отложена. |
| [`codex/gpm-profile-steps-20261225`](https://github.com/tonimasite-dotcom/gpm_platform/tree/dacb58ac200e649a686ced5a7d5d2770051cf4b4) | Обучение «По шагам» | [Черновик № 95](https://github.com/tonimasite-dotcom/gpm_platform/pull/95). Требуется решение владельца. |
| [`codex/gpm-ts-assignment-demo`](https://github.com/tonimasite-dotcom/gpm_platform/tree/f68a5ead9e621e799d3efeb13898984b3bb0617f) | Ранний вариант назначения | [Черновик № 53](https://github.com/tonimasite-dotcom/gpm_platform/pull/53). Сверить с действующим в новой TS обменом. |
| [`codex/ts-real-worker-verification`](https://github.com/tonimasite-dotcom/gpm_platform/tree/c71db9a6709e1ee947181459d6c7bd2dbaaa1eaf) | Передача статусов паспорта и НПД | [Черновик № 58](https://github.com/tonimasite-dotcom/gpm_platform/pull/58). Сверить с действующей реализацией. |

[Сверка смены 24 декабря](https://github.com/tonimasite-dotcom/gpm_platform/blob/76a32271b3bd82fc8be503c03c87db313906f20f/PROJECT_HANDOFF_2026-12-24_GPM_TS_SHIFT_REVIEW.md) · [Сверка маршрутизации 24 декабря](https://github.com/tonimasite-dotcom/gpm_platform/blob/4b5d2491fd19185f4bff7ad052671359660f226f/PROJECT_HANDOFF_2026-12-24_GPM_TS_ROUTING_REVIEW.md)

## Файлы текущей доработки

- [Обработчик приемки TS](working-code/integrations/workstaff-test-crm/accepted-shift/GpmAcceptedShift.php)
- [Патч шлюза, обмена и формы логиста](working-code/integrations/workstaff-test-crm/accepted-shift/ts-hooks.patch)
- [Тест GPM на две смены](working-code/tests/test_ts_crew_minimum.py)
- [Приемка № 005/26](../2026-12-27-ts-accepted-shift/PROJECT_HANDOFF.md) и [проверка двух смен до отмененного запуска](../2026-12-27-ts-two-shifts/PROJECT_HANDOFF.md)

Копии в `working-code` предназначены для сверки. Они сохранены отдельно от исходного дерева приложения. Перед доработкой использовать рабочую ветку и сопоставить ее с текущим `main`. Установка на новой TS опирается на закрытое состояние и реальные исходники этой TS.

## Переход на другой компьютер

Проверить подключение к GitHub, доступ к Actions и подтвержденный профиль SSH для TS. На исходном компьютере проверен `gpm-ts`. Доступ к GPM через Actions и доступ к TS по SSH независимы. Не переносить приватные ключи, пароли, данные пользователей и архивы через чат или публичный репозиторий.

После подтверждения сервера прочитать закрытые `DEMO_STATUS.md`, `CONTINUE_PRIVATE.md` и `TS_LIVE_STATUS.md`. В последнем есть запись об отмененном запуске. Каталоги и доступы уточнить у владельца или по закрытой записи проекта. Откат и повторная публикация без отдельного поручения не нужны.

## История снимка

[Снимок 25 декабря](https://github.com/tonimasite-dotcom/gpm_platform/tree/bf7b985491e2b93a124630a238dca1daed8492f7) · [Сверка 23 декабря](https://github.com/tonimasite-dotcom/gpm_platform/tree/f055c5770d21ddc10c4d3a9b67b0daef5417a86c/snapshots/2026-12-23-ts-roster) · [Точка продолжения](PROJECT_HANDOFF.md)
