# CLI Chat Dispatcher

Минимальный Windows Tk-чат поверх **Codex CLI** и **Cursor Agent CLI** (подписки). Без Chrome, без платного API, без Bridge SQLite / CDP.

## Запуск

```bat
C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher\cli_dispatcher\run.bat
```

или из корня worktree:

```bat
python -m cli_dispatcher
```

Данные сессий: `%USERPROFILE%\.cli_chat_dispatcher\sessions.json`  
Workspace CLI: `%USERPROFILE%\.cli_chat_dispatcher\workspace`

## Modes

- **Single** — один провайдер, как раньше.
- **Relay test** — стартер отвечает → диспетчер передаёт ответ другому → максимум **2** пересылки. Отдельная история `Relay` в `sessions.json`. Stop обрывает текущий CLI и следующие hops. Cursor: `--mode ask` (без авто-tool). Codex: `--sandbox read-only`.
- **Safe task** — одна задача по коду в **отдельном git worktree** (`~/.cli_chat_dispatcher/task_worktrees/`). Send = plan (Codex read-only / Cursor `--mode plan`, **без** `--force`/`--yolo`). Показ команд → **Approve** / **Deny**. Apply выполняет только одобренные shell-команды внутри worktree, лимит шагов (hard cap 8), Stop. Итог: git diff + tests → `logs/latest_safe_task_report.txt`. CDP Bridge / SQLite не трогаются.

## Smoke

```bat
python tools\smoke_cli_dispatcher.py --provider both
```

## Offline tests

```bat
python -m pytest tests\test_cli_dispatcher_offline.py tests\test_cli_dispatcher_relay.py tests\test_cli_dispatcher_safe_task.py tests\test_cli_dispatcher_transcript_log.py -q
```
