# Task-scoped consent и фоновый старт Chrome

Очередь и статус — только [MAP](../../MAP.md). Этот контракт дополняет R2/R3 и заменяет требование CLI ARM для обычного React сценария. Legacy fixture/confirm/CLI остаются совместимыми.

## Разрешения

UI preview: **«Разрешить и запустить»** вызывает `request_plan(..., consent=true)` без отдельного технического ARM. Это разрешение на отправку конкретной задачи и подготовку плана, а не одобрение плана изменений. Следующее существующее согласование плана не выдаёт второго отдельного согласия на Send.

`prepare_task` не создаёт permission/provider. `request_plan(preview_id, request_id, consent=true)` проверяет выбранный project/binding/pin/test_cmd/preview hash, fresh readiness и journal, выдаёт только одно in-memory coordinator planning send. Неверный/повторный request_id не создаёт повторной отправки. Process ARM остаётся false.

`TaskAuthorization` связан с одним preview/project/pin, deadline≤3600s, отзывается на Stop/finally. `LiveSendGuardProvider` проверяет grant до каждого send/execute, workspace/session_id и прежний legacy digest. Нельзя использовать плановое согласие как Cursor.send/execute. Без grant действует прежний process-ARM gate. Backend API не предоставляет global arm.

GPT execute/revise содержит `plan`: summary, steps[], files[], change_size=small|large, requires_approval=bool. Неверная структура/выход за preview paths/защищённый WIP → needs_user. Первое выполнение всегда awaiting_plan. `approve_plan(plan_id, operation_id, consent=true)` сверяет текущий проект и первое preview на дрейф; сужает rec.allowed_paths до объединения одобренных файлов и снимает ожидание. Small revision внутри этих файлов допускается автоматически; large/requires_approval/расширение файлов — новый план. Изменение списка проверок/preview scope требует нового контекста.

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
