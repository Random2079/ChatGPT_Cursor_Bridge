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

## Smoke

```bat
python tools\smoke_cli_dispatcher.py --provider both
```

## Offline tests

```bat
python -m pytest tests\test_cli_dispatcher_offline.py -q
```
