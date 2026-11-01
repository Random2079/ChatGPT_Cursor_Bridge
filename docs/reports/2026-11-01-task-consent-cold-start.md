# Task consent + cold start — 2026-11-01

## Для Яна

Новый порядок: задача → подготовить контекст → разрешить GPT составить план → увидеть план → одобрить Cursor. Нужные разрешения выдаются кнопками для выбранной задачи, а не скрытой командой. При Stop они отзываются. Выбранная копия проекта больше не сбрасывается на старый hello после перезапуска.

Chrome Bridge теперь поднимается автоматически в фоне при обычном запуске приложения. Реальный тест стартовал с закрытым :9222: нужный профиль, правильный авторизованный чат, пустой composer, minimized; 755 замеров фокуса показали один и тот же HWND. Отправок не было. Ручную приёмку нового UI и live-цикл с новым consent не заявляем: для них пройдены автоматические тесты с подставными моделями.

Со снимками есть ограничение: Browser в IDE Cursor умеет снимать веб-страницы. Это не подтверждает такой tool в нашем Cursor CLI и не даёт захвата Windows-окна. Собственная data-страница через CDP в minimized Chrome не снялась: timeout20s. Игру, рабочий стол и личные чаты не снимали. Отдельный стабильный механизм пока не подключён.

## Для агента — изменения

- `task_authorization.py`: grant только на один preview/project/pin/check/пути, in-memory, deadline, planning1send, Cursor только execution. Process ARM не меняется. Stop/finally revoke.
- `task_plan.py`, `desktop_service.py`, `project_loop.py`: структурированный план до execute; первый план всегда требует человека; small внутри approved paths автоматически, large/expanded scope снова требует одобрения. Невалидный JSON/план, чужой WIP, drift первого preview, unready/uncertain не исполняются. Original projects всё ещё защищены disposable-копией; это не OS sandbox.
- `desktop_r2.py`: те же реальные providers под новыми backend guards; прямой legacy start без ARM по-прежнему запрещён. Cursor workspace/Chrome session и blocked digest проверяются до transport.
- `desktop_r3.py`: persisted copies загружаются до валидации selected. UI не переносит цель hello в выбранный другой проект. Выполненный hello запрещён новым task-permission путём.
- `chrome_connection.py`, `desktop_main.py`: bootstrap только GUI, не dry-ui/preflight; single flight; проверка ownership профиля на :9222 до чтения вкладок; чужой профиль untouched. Только отдельный `.chrome-bridge`. Reconnect не даёт task consent.
- `bridge/cdp/launch.py`: обычный --start-minimized на этом ПК действительно кратко делал Chrome foreground. Без фокуса сработал --no-startup-window, затем локально поддержанный CDP createTarget background=true/focus=false/newWindow=true/windowState=minimized. При неподдерживаемом протоколе fail closed, нет foreground fallback. Existing CDP окна больше не сворачиваются вызовом start.
- `chrome_setup.create_tab` сохранил default signature semantics; optional minimized используется только если в existing endpoint нет страниц.
- React: ясные blocker/action, отдельные planning/approval кнопки и read-only «Подключить GPT». No backend/CDP — не READY. Legacy/fixture интерфейсы сохранены.

## Реальные проверки без сообщений

1. Первый cold test: `.chrome-bridge`, CDP/GPT connected, но HWND на короткое время изменился на Chrome PID17064 — NO PASS для фокуса. Evidence `work/cold-start-readonly-20261101/result.json`.
2. Windowless hidden-target эксперимент не дал discoverable pin; не включён в реализацию. Стабильный путь — обычная minimized вкладка с explicit focus=false.
3. Финальный cold production bootstrap: before CDPfalse → startedTrue → connected, authorizedTrue, draft0, minimized, foreground755samples/одинHWND. `work/cold-start-final-readonly-20261101/result.json`. Последующий screenshot data-page timeout вызвал nonzero exit общего diagnostic script; ошибка относится к снимку, а не подключению. Собственная data-вкладка закрыта finally, GPT не менялся.
4. Отдельный warm postflight: ownershipTrue, connectedTrue, draft0, assistant_turns_read5, processARMfalse, model_sends0. `postflight.json` рядом. Старые journal/pin/uncertain и прежний E2E не повторялись. Созданный тестом Chrome остался minimized; основной личный Chrome не закрывали.
5. Новый workflow: только offline fake GPT/Cursor, но production service/runner/guards + реальные Git-файлы и host check. Не выдавать за live-цикл.

## Автоматические проверки

- 103 passed: desktop_service, desktop_r2, project_loop, cli_dispatcher_chrome_setup, cdp_background.
- 38 passed: chrome_connection, cdp_launch, task_consent, desktop_r3; затем добавлен отдельный case защиты .ENV/WIP и повторён task_consent.
- 24 React passed; TypeScript + Vite production build PASS.
- Проверены: planning без Cursor, явное approval, неверные/stale IDs, Stop, малые/крупные revisions, невалидный план, другой project/pin, expiry/unready, uncertain без повторов, saved selection restart, foreign Chrome refusal, single-flight, no-startup-window/focus=false параметры. Legacy suites дополнительно проверяют journal/restart/no-retry.
- No real model calls, no ARM, no push/merge. Скрипты `work/*e2e*once*` и старый hello не запускались.

## Что умеет Cursor: подтверждение и пределы

Официальный [Cursor Browser](https://cursor.com/docs/agent/tools/browser) описывает screenshots веб-страниц во встроенной browser pane и MCP tools. Локальный Bridge использует `CursorCliProvider` и терминальный Agent; наличие IDE Browser не доказывает доступность такого tool в данной CLI-сессии. Агент для проверки не вызывался.

Официальный [self-hosted computer-use](https://cursor.com/docs/cloud-agent/self-hosted/computer-use) описывает opt-in desktop screenshots/control для macOS и Linux workers. Поддержка Windows desktop capture этим не подтверждена. Устанавливать worker, выдавать новые разрешения или вызывать модель для этой проверки не стали.

Практический вывод: веб-демо можно проверять отдельным изолированным браузерным renderer; для нативного Windows-приложения нужен механизм захвата конкретного окна без активации. Надёжность CDP captureScreenshot при minimized Chrome на этом ПК не подтверждена (реальный timeout). Ни screenshot mechanism, ни перехват рабочего стола сейчас не добавлены.

Следующее действие/очередь — MAP. Новый UI следует открыть обычным ярлыком; старое открытое окно автоматически не перезапускалось, чтобы не вмешиваться в работу пользователя.
