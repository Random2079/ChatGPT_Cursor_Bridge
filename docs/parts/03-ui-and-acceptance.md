# 03 · UI «Проектная задача» и offline acceptance

## Локальная проверка приложения — контракт R3, 2026-11-12

- `get_task(id).result_app` содержит `available`, `token`, `project`, `label`,
  `status` (`idle/running/closed/error/unavailable`), `message`, хвост `log` (до 8000 байт).
- `open_result_app(task_id, token)` — отдельный локальный RPC. Только completed scope-valid
  disposable copy с подтверждённым `source_origin`, внутри `sandbox/projects`, без ссылок.
  Повторно проверяет задачу, точку входа и сохранённый result manifest, если он есть.
  Более новая недрафтовая задача в той же папке блокирует запуск старого результата.
- Host определяет только ограниченные Python GUI-рецепты по файлам/AST: `main.py/app.py/gui.py`
  с GUI-импортом либо `overlay_player.open_overlay_player`. Произвольные команды/аргументы
  модели не исполняются; известные singleton-точки входа не используются.
- Дочерний Python: явный argv, `shell=False`, cwd точной копии, без консоли Windows;
  отдельные HOME/USERPROFILE/APPDATA/LOCALAPPDATA в state/result_apps. Это не OS sandbox.
  Lock живёт в дочернем процессе и предотвращает дубли после рестарта backend.
  Процесс без подтверждённого окна обозначается «запущен», не «визуально проверен».
- Проверки: `python -m pytest -q tests/test_result_apps.py tests/test_user_project_workflow.py tests/test_project_versions.py`;
  `cd desktop_ui; npm test; npm run build`. Native: `python tools/smoke_result_app_ui.py`
  создаёт отдельный локальный Tk-проект, нажимает кнопку в настоящем WebView2 и проверяет
  запуск/закрытие; task seeded, провайдеры запрещены, Chrome/ARM/модельный E2E отсутствуют.

| | |
|---|---|
| **Код** | Ориентир stage2: вкладка Задачи / `ux` рядом с Queue и Safe-task; без React. |
| **Слой** | 2 |
| **Статус** | ⬜ см. [MAP](../../MAP.md) |
| **Навигация** | [INDEX](INDEX.md) · [TZ](../TZ.md) |

## UI

Один тип задачи: **Проектная задача**.

Поток:

1. Выбор проекта, цель, привязка уже подключённого Chrome conversation, allowlist checks/paths.
2. **Один** primary preview контекста (с omissions) → **Confirm** once.
3. Панель статуса: stage, round, elapsed, stopped/error, ссылка/кнопка отчёта, **Stop**.

Не добавлять: parallel multi-project controls, лишние Resume/Retry для uncertain Chrome payload, управление моделью ChatGPT.

Chrome: после login/selection пользователя — background CDP; без foreground automation.

Legacy **Очередь** / **Одна задача** остаются доступны без ломки сценария из [cli_dispatcher/README.md](../../cli_dispatcher/README.md).

## Offline acceptance (stage2)

- Isolated temp dirs; mock Chrome + mock Cursor; no real sessions.json writes.
- Consent → 1 executor → host test → complete.
- Uncertain mid-cycle → UI needs_user, clicks=1 equivalent (no resend).
- Stop → stopped; restart fixture → needs_user.

Native Tk — только `DISPATCHER_NATIVE_TESTS=1`, targeted; не весь старый UI-suite по умолчанию.

## Live

Новые live Chrome sends — **отдельное** разрешение пользователя. Старую uncertain/`проверка-2` не повторять и не auto-resolve.

## Read-only connection readiness

- Sidebar metadata is discovery only; never proof of a loaded /c/ conversation.
- One explicit pick opens at most one chosen target. Retain returned target id; read only that target and confirm actual conversation ID plus composer.
- Transitional about:blank/missing composer may be polled within the navigation wait budget. Wrong conversation, login/foreign URL, closed target or failed CDP lookup must stop; no fallback to another target.
- Saved local history must not bypass sidebar selection on a disconnected main Connect action.
- At 960×620 both picker list and primary action must stay visible. Hide message input until connection; preserve its draft. Full diagnostic text remains available, rather than expanding the primary panel indefinitely.
- Offline commands: `python -m pytest tests/test_cli_dispatcher_chrome_gpt.py tests/test_cli_dispatcher_chrome_restore_ready.py tests/test_cli_dispatcher_binding.py tests/test_chatgpt_sidebar_discover.py tests/test_cli_dispatcher_chrome_setup.py -q -p no:cacheprovider`; `python tools/run_dispatcher_native_tests.py tests/test_cli_dispatcher_ux_native.py tests/test_project_loop_ui.py`.
- Live UI is separate: observe list → explicit test-chat pick → connect → exact ID/readiness, without Send/insert. Escape stops Computer Use; report unobserved steps honestly.
