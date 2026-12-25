# APP.GPMBOT.RU · Снимок на 25 декабря 2026 года

[Текст для нового чата](../../PROMPT-FOR-CODEX.md) · [Проверки](QA.md) · [История задач](BACKLOG-30.md) · [Запуски GitHub Actions](CHECKS.json)

## Что открывать с другого компьютера

Сначала сверить [текущий main](https://github.com/tonimasite-dotcom/gpm_platform/tree/main) с [зафиксированной версией](https://github.com/tonimasite-dotcom/gpm_platform/commit/b9a5ed3bd43c59526e4426dbd0e2759d90f7f224). Эта ветка сохраняет дерево приложения на момент снимка и документы передачи. Локальная ветка на компьютере может отставать. Сохранить ее незавершенные изменения до обновления. Проверять правила в актуальных [AGENTS.md](https://github.com/tonimasite-dotcom/gpm_platform/blob/main/AGENTS.md), [навыке проекта](https://github.com/tonimasite-dotcom/gpm_platform/blob/main/.agents/skills/gpm-application/SKILL.md) и [CONTINUE_PROJECT.md](https://github.com/tonimasite-dotcom/gpm_platform/blob/main/CONTINUE_PROJECT.md). Запись за 24 декабря в этой версии CONTINUE_PROJECT.md отражает более ранний этап.

| Компонент | Версия на момент паузы | Подтверждение |
| --- | --- | --- |
| Код main и API | [b9a5ed3b](https://github.com/tonimasite-dotcom/gpm_platform/commit/b9a5ed3bd43c59526e4426dbd0e2759d90f7f224) | [№ 96](https://github.com/tonimasite-dotcom/gpm_platform/pull/96) и [выпуск только API](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51795962004) |
| Веб-приложение | [b10cc535](https://github.com/tonimasite-dotcom/gpm_platform/commit/b10cc535f144616d491772f26463db22d52f723a) | [№ 94](https://github.com/tonimasite-dotcom/gpm_platform/pull/94) и [выпуск веб-приложения](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51784543520) |
| Публичное демо | Сборка main после № 96 | [Сборка и публикация](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51795913224) |
| Обучение «По шагам» | [dacb58ac](https://github.com/tonimasite-dotcom/gpm_platform/tree/dacb58ac200e649a686ced5a7d5d2770051cf4b4) | [Открытый черновик № 95](https://github.com/tonimasite-dotcom/gpm_platform/pull/95), отдельно от main |

[Разница между № 94 и № 96](https://github.com/tonimasite-dotcom/gpm_platform/compare/b10cc535f144616d491772f26463db22d52f723a...b9a5ed3bd43c59526e4426dbd0e2759d90f7f224) ограничена обработчиком API и его тестами. Рабочий интерфейс в № 96 не пересобирали. Повторный выпуск не требуется.

## Что сделано

- В [№ 87](https://github.com/tonimasite-dotcom/gpm_platform/pull/87) и [№ 88](https://github.com/tonimasite-dotcom/gpm_platform/pull/88) обновлены обучение, проверка времени при QR и оценки. Вход в обучение исполнителя доступен над заявками и в профиле.
- В [№ 90](https://github.com/tonimasite-dotcom/gpm_platform/pull/90), [№ 91](https://github.com/tonimasite-dotcom/gpm_platform/pull/91) и [№ 92](https://github.com/tonimasite-dotcom/gpm_platform/pull/92) упрощены шапка, управление уведомлениями, главная исполнителя и поиск чатов. В заявках появились иллюстрации к обучению и акции.
- [№ 93](https://github.com/tonimasite-dotcom/gpm_platform/pull/93) обновил чаты, меню и кнопки. Обычное сообщение и запрос помощи различаются. [Выпуск веб-приложения и API](https://github.com/tonimasite-dotcom/gpm_platform/actions/runs/51767804296).
- [№ 94](https://github.com/tonimasite-dotcom/gpm_platform/pull/94) обновил профили, каталог исполнителей, уведомления, даты и аналитику. Доступны 80, 90, 100, 110 и 120 процентов масштаба. Начальное значение 100 процентов. Для укомплектованности и недобора учитывается открытый набор. Проверка документов доступна из каталога при наличии соответствующих прав.
- [№ 96](https://github.com/tonimasite-dotcom/gpm_platform/pull/96) учитывает Москву и Санкт-Петербург в начале адреса до запятой при пустом поле города. Заполненный город сохраняет приоритет. Исправление действует при чтении ранее опубликованных заявок. Сохраняются фильтры по статусу, модерации и гражданству. Изменены [обработчик](../../app/app_orders_api.py) и [тесты](../../tests/test_app_orders_api.py).

## Что осталось отдельно

Ветка [codex/gpm-profile-steps-20261225](https://github.com/tonimasite-dotcom/gpm_platform/tree/dacb58ac200e649a686ced5a7d5d2770051cf4b4) содержит вариант № 2 «По шагам». У исполнителя четыре шага, у логиста компании пять, у стороннего логиста четыре. Черновик был создан на базе № 94. Перед любым выпуском сверить его с новым main, сохранить № 96, повторить проверки и дождаться решения владельца по демо. Ветки с примерами не сливать вместе с рабочим кодом.

Сначала сравнить текущее состояние с этим снимком и уточнить последнюю задачу по записи владельца. Снимок не разрешает слияние, выпуск или восстановление. История коммитов остается в GitHub. Архив кода не содержит рабочей базы, пользовательских загрузок или ключей. Для продолжения разработки восстановление рабочих данных не требуется.
