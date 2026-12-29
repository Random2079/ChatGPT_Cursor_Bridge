# Task-scoped consent и фоновый старт Chrome

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). Этот контракт дополняет R2/R3 и заменяет требование CLI ARM для обычного React сценария. Legacy fixture/confirm/CLI остаются совместимыми.

## Разрешения

UI preview: **«Разрешить и запустить»** вызывает `request_plan(..., consent=true)` без отдельного технического ARM. Это одно разрешение на задачу: отправить её в выбранный чат, дать GPT составить план и выполнить обычные действия внутри этой рабочей копии. Штатный безопасный план не показывает вторую обязательную кнопку. Просмотр контекста сам ничего не отправляет.

`prepare_task` не создаёт permission/provider. `request_plan(preview_id, request_id, consent=true)` проверяет выбранный project/binding/pin/test_cmd/preview hash, fresh readiness и journal и создаёт одно in-memory разрешение. Неверный/повторный request_id не создаёт повторной отправки. Process ARM остаётся false. Разрешение нельзя выдать на путь оригинала.

`TaskAuthorization` связан с одним preview, project, task, pin, goal, work copy, allowed paths и deadline≤3600s. Оно не пишется на диск и не восстанавливается после рестарта. Stop/finally/истечение отзывают его. `LiveSendGuardProvider` проверяет grant до каждого send/execute, workspace/session_id и прежний legacy digest. Без grant действует прежний process-ARM gate. Backend API не предоставляет global arm.

GPT execute/revise содержит `plan`: summary, steps[], files[], change_size=small|large, requires_approval=bool. Host сам решает, покрывает ли уже выданное разрешение этот план. `requires_approval=false`, `change_size=small` и любые поля саморазрешения не являются доказательством. Неверная структура, выход за grant paths, секрет или защищённый WIP → needs_user, без исполнения. Автопродолжение возможно только когда host сам видит явный список не длиннее 5 файлов внутри grant и disposable-копии. Крупный план, расширение файлов, неизвестное или опасное действие оставляет существующую кнопку `approve_plan(plan_id, operation_id, consent=true)`. После выполнения host измеряет git diff: больше 200 строк или 20000 байт, бинарный или неизмеримый diff, либо путь вне области — результат не принимается, продолжения нет. Смена цели, чата, копии или области требует нового разрешения. Uncertain send не повторяется.

Реальная отправка невозможна без одноразовой привязки host к этому тексту. `paste_and_send` у CDP/UIA и любой запуск Cursor CLI (ask, plan, execute) проверяют её до побочного эффекта. Experiment TXT-attach и прямой вызов адаптера её не получают: фразы `OWNER_ALLOWS_*` и preview сами submit не открывают. Повторный disposable hello не считается грязным из-за `hello_dispatcher.txt`; любой другой незакоммиченный файл по-прежнему блокирует перезапись.

Runner проверяет Stop/бюджет до и после ожидания плана, сохраняет прежние journal/pin/deadline/no-retry, выполняет scope check и host checks. План не является OS filesystem sandbox; работа R3 остаётся в disposable-копии.

## Cold bootstrap

`desktop_main` создаёт ChromeConnection только для GUI (после dry-ui return). Один поток, повторный клик пока connecting не создаёт второй запуск. Нет providers/ARM/Send/insert.
Проверяется принадлежность существующего :9222 процессу Chrome с выделенным user-data-dir; чужой/непроверенный профиль — fail closed до чтения вкладок. Occupied non-CDP порт не запускает ещё один Chrome.
Новый процесс: `--no-startup-window`, затем `Target.createTarget` с background=true/focus=false/newWindow=true/windowState=minimized. Нет fallback bringToFront/activate/SetForegroundWindow. Старый background=True без windowless сохраняет legacy semantics; его no-focus не обещается. Существующие окна неизменны.
Ожидание точного /c/pin + read-only composer/auth probe. Fresh loading tab не дублируется; existing missing pin — одна новая background tab, при отсутствии страниц — minimized unfocused window. Дубликат pin, login, CDP failure показываются как конкретное состояние, не READY. Reconnect не выдаёт task permission.

## Проверки

`python -m pytest -q tests/test_task_consent.py tests/test_chrome_connection.py tests/test_cdp_launch.py tests/test_desktop_r2.py tests/test_desktop_r3.py tests/test_desktop_service.py tests/test_project_loop.py tests/test_cli_dispatcher_chrome_setup.py tests/test_cdp_background.py`

`cd desktop_ui; npm test; npm run build`

Офлайн transport подставной; host Git/check настоящий во временной папке. Реальная read-only приёмка cold bootstrap — отдельно от UI и Live E2E. Не повторять single-shot скрипты предыдущих sends.

## Launcher и проверка UI

Повторный запуск подхватывает только окно процесса с абсолютным путём текущего `launch_react_r2.py`; title без process/root проверки недостаточен. Чужой checkout не активируется. При занятой общей БД старым окном — понятное сообщение, без force-close/сброса истории.

`python tools/smoke_launch_consent_ui.py` создаёт новый disposable Git и настоящий WebView2 с production bundle/service/guards, но исключительно подставными transport. Проверяет preview DISARMED enabled, scoped consent, отдельное отображение плана, Stop revoke и другой blocker disabled. Никаких Chrome/Cursor/Live Send. Результат — в новой `work/launch-consent-ui-*/result.json`. Не подменяет live E2E/физические клики/визуальную приёмку.

## Уточнение 2026-11-02: existing Chrome и main identity

По запросу владельца `connect_chrome_readonly` после проверки профиля сворачивает выделенный Chrome при startup/reconnect. При ошибке minimize — failed, не connected. Чужой/неподтверждённый endpoint отвергается до сворачивания. Lower-level start_bridge_chrome по-прежнему не меняет existing окна; политика применяется только проверенным connector. Не используется restore/activation. Нет фонового периодического принуждения, пользователь может открыть Chrome вручную.

Main AUMID `Yan.DS.BridgeMain` отделён от архивного `Yan.DS.BridgeReactR2Hello` и fixture. Desktop .lnk и window property должны использовать main ID; RelaunchCommand ведёт в main root. Пользовательский header «Bridge · основной» позволяет определить версию. Старые pin/окна не удаляются. Если общий data lock у старого процесса — закрыть его вручную; preview/hello не пересылать.
