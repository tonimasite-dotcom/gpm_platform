# Версии и рабочие материалы

## Точка продолжения

| Назначение | Версия |
| --- | --- |
| [Состояние main на 29.12.2026](https://github.com/tonimasite-dotcom/gpm_platform/commit/98aeabd506818bb53a7278eb7b3d4a408b073ee4) | `98aeabd506818bb53a7278eb7b3d4a408b073ee4` |
| [Рабочий выпуск GPM](https://github.com/tonimasite-dotcom/gpm_platform/commit/8d4ab7cc015b82477bd7412924f5616ab86da5ea) | `8d4ab7cc015b82477bd7412924f5616ab86da5ea`, PR № 114 |
| Дерево исходников обеих версий | `c4e0654c56d2f1a6831f07067b56f70729da0f9a`, 773 файла |
| [Две смены и приемка](https://github.com/tonimasite-dotcom/gpm_platform/tree/69e58cfb61547deafdd912f2b0f4a634cef2779f) | Рабочая ветка `work/ts-two-workers-timed-20261228`, коммит `69e58cfb61547deafdd912f2b0f4a634cef2779f` |
| [Снимок GPM и TS 27 декабря](https://github.com/tonimasite-dotcom/gpm_platform/tree/7e570cb04fa430a007e96cf77907ed0917fceef1) | Исторические проверки, первоначальный план по двум сменам |
| [Снимок 28 декабря](https://github.com/tonimasite-dotcom/gpm_platform/tree/4abba4e7192962ce68e4a4ac6b250ebe9b8a56e7) | Выпуск отображения начислений и первоначальная ручная приемка |

На 29 декабря в GitHub открыты черновики [№ 95](https://github.com/tonimasite-dotcom/gpm_platform/pull/95), [№ 58](https://github.com/tonimasite-dotcom/gpm_platform/pull/58) и [№ 53](https://github.com/tonimasite-dotcom/gpm_platform/pull/53). Последние два относятся к ранним вариантам интеграции. Сверять их с фактическим состоянием перед любой работой.

## Материалы проверки двух смен

Семь ранее опубликованных файлов зафиксированы в [working-code](working-code/) с сохранением путей и идентификаторов Git. Включены [описание](working-code/plans/ts-two-workers/README.md), [проверка двух смен](working-code/scripts/ts_two_worker_check.py), [тест сценария](working-code/tests/test_ts_two_worker_check.py), [тест минимального времени](working-code/tests/test_ts_crew_minimum.py), [обработчик приемки](working-code/integrations/workstaff-test-crm/accepted-shift/GpmAcceptedShift.php), [патч](working-code/integrations/workstaff-test-crm/accepted-shift/ts-hooks.patch) и пример запуска. Пример расположен вне каталога активных сценариев GitHub Actions. Для следующего шага достаточно чтения и изолированных тестов.

## Проверка установленной версии TS

В ходе сверки сравнили идентификаторы Git по содержимому. В таблице приведены только названия ранее опубликованных компонентов.

| Компонент | Сравнение |
| --- | --- |
| `GpmAcceptedShift.php` | Совпадает с рабочей веткой двух смен. |
| `GpmWorkerMatchPolicy.php`, `GpmApprovedWorkersPlan.php` | Совпадают с материалами интеграции в main. |
| `GpmAppOrderSync.php`, `GpmAppOrderPublisher.php`, `GpmLinkedWorkerStatusSync.php`, `GpmTsWorkerTransport.php`, `GpmAssignmentRoster.php` | Установленные версии отличаются от одноименных файлов в main. Перед правкой требуется сверка с новой TS. |

Резервные копии, база, настройки, исходники закрытой части TS и доступы хранятся отдельно. Для восстановления рабочего GPM использовать [документацию резервного копирования](../../PRODUCTION_BACKUPS.md). Перед продолжением проверить актуальность веток и доступ к целевой системе. Все действия с основной CRM исключены.
