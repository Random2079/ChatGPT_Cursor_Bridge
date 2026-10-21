# CLI Chat Dispatcher

Минимальный Windows Tk-чат поверх **Codex CLI** и **Cursor Agent CLI** (подписки). Без Chrome, без платного API, без Bridge SQLite / CDP.

## Запуск

Без консоли (как Bridge) — ярлык на `pythonw` + `launch_gui.py`:

```
Target:  C:\Users\Home\AppData\Local\Programs\Python\Python312\pythonw.exe
Args:    "C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher\launch_gui.py"
Start in: C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher
```

Создать ярлык на рабочий стол:

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_cli_dispatcher_shortcut.ps1
```

Или bat (с окном консоли на ошибках):

```bat
C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher\cli_dispatcher\run.bat
```

Данные сессий: `%USERPROFILE%\.cli_chat_dispatcher\sessions.json`  
(v2: каталог `chats[]` + `active` — New chat не стирает старые; Open/double-click → resume `session_id`)  
Workspace CLI: `%USERPROFILE%\.cli_chat_dispatcher\workspace`  

GUI: слева Saved chats, снизу Live CLI events (реальный JSONL: status/stage/tool/error/result + duration; без фейкового %).  
Model: из CLI-события или `~/.codex/config.toml` / env Cursor; иначе `unknown` (не выдумываем).  
Обрыв/stall (idle timeout): статус + session ID сохраняются; **Resume** только вручную, без авто-повтора.

## Modes

- **Single** — один провайдер, как раньше.
- **Relay test** — стартер отвечает → диспетчер передаёт ответ другому → максимум **2** пересылки. Отдельная история `Relay` в `sessions.json`. Stop обрывает текущий CLI и следующие hops. Cursor: `--mode ask` (без авто-tool). Codex: `--sandbox read-only`.
- **Safe task** — одна задача по коду в **отдельном git worktree** (`~/.cli_chat_dispatcher/task_worktrees/`). Send = plan (Codex read-only / Cursor `--mode plan`, **без** `--force`/`--yolo`). Агент может предложить unified **`diff`** + `commands`. Показ diff → **Approve** / **Deny** (без авто-Approve). Apply: только проверенный патч внутри worktree (`git apply --check`→apply); пути с `..`/абсолютные/секреты — блок. Основная копия репо не меняется. После патча — только test/status-команды + поле Tests. Hard cap шагов 8, Stop. Отчёт: `logs/latest_safe_task_report.txt`. CDP Bridge / SQLite не трогаются.

## Smoke

```bat
python tools\smoke_cli_dispatcher.py --provider both
```

## Offline tests

```bat
python -m pytest tests\test_cli_dispatcher_offline.py tests\test_cli_dispatcher_relay.py tests\test_cli_dispatcher_safe_task.py tests\test_cli_dispatcher_transcript_log.py -q
```
