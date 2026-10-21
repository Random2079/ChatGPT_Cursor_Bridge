# CLI Chat Dispatcher

Минимальный Windows Tk-чат поверх **Codex CLI** и **Cursor Agent CLI** (подписки). Без Chrome, без платного API, без Bridge SQLite / CDP.

## Запуск

Без консоли (как Bridge) — ярлык на `pythonw` + `launch_gui.py`:

```
Target:  C:\Users\Home\AppData\Local\Programs\Python\Python312\pythonw.exe
Args:    "C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher\launch_gui.py"
Start in: C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher
```

Создать ярлык на рабочий стол (с AppUserModelID — иначе pin на панели превращается в Python):

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_cli_dispatcher_shortcut.ps1
# сразу на панель:
powershell -ExecutionPolicy Bypass -File tools\install_cli_dispatcher_shortcut.ps1 -PinTaskbar
```

Если уже закрепился голый Python: открепи его → переустанови ярлык скриптом выше → закрепи **CLI Chat Dispatcher** с Desktop → один раз открой из нового ярлыка.

Или bat (с окном консоли на ошибках):

```bat
C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\ai-cli-chat-dispatcher\cli_dispatcher\run.bat
```

Данные сессий: `%USERPROFILE%\.cli_chat_dispatcher\sessions.json`  
(v2: каталог `chats[]` + `active` — New chat не стирает старые; Open/double-click → resume `session_id`)  
Workspace CLI: `%USERPROFILE%\.cli_chat_dispatcher\workspace`  

GUI: слева Saved chats, снизу Live CLI events (реальный JSONL: status/stage/tool/error/result + duration; без фейкового %).  
Model: в GUI два combobox (**Codex model** / **Cursor model**) → override через CLI `-m` / `--model` на каждый вызов. Пусто = default из `~/.codex/config.toml` / Cursor. Сохраняется в `~\.cli_chat_dispatcher\models.json` (config.toml не переписываем). Live-событие по-прежнему может уточнить label.  
Обрыв/stall (idle timeout): статус + session ID сохраняются; **Resume** только вручную, без авто-повтора.

## Modes

- **Single** — один провайдер: **Codex** / **Cursor** / **Chrome GPT** (CDP `:9222`). Chrome GPT: **Connect Chrome GPT** поднимает отдельный профиль `.chrome-bridge` **видимым** до настройки `/c/` (не headless); если окна нет — **Show Bridge Chrome**, после выбора чата — **Hide**. Авто-поиск `/c/`; несколько вкладок — список ★/●/○. С обычным Chrome **профиль не общий**. Затем Send. Uncertain без авто-повтора; journal Bridge не пишем. Budget: счётчики + escalate=OFF.
- **Relay test** — стартер отвечает → диспетчер передаёт ответ другому → максимум **2** пересылки. Отдельная история `Relay` в `sessions.json`. Stop обрывает текущий CLI и следующие hops. Cursor: `--mode ask` (без авто-tool). Codex: `--sandbox read-only`.
- **Safe task** — одна задача по коду в **отдельном git worktree** (`~/.cli_chat_dispatcher/task_worktrees/`). Send = plan (Codex read-only / Cursor `--mode plan`, **без** `--force`/`--yolo`). Агент может предложить unified **`diff`** + `commands`. Показ diff → **Approve** / **Deny** (без авто-Approve). Apply: только проверенный патч внутри worktree (`git apply --check`→apply); пути с `..`/абсолютные/секреты — блок. Основная копия репо не меняется. После патча — только test/status-команды + поле Tests. Hard cap шагов 8, Stop. Отчёт: `logs/latest_safe_task_report.txt`. CDP Bridge / SQLite не трогаются.
- **Queue** — последовательная очередь задач (одна активная). **Codex** = план + ревью, **Cursor** = read-only заметки после apply. Send = добавить задачу; остальные ждут. Цикл: Codex plan → **Approve** → apply в worktree → Cursor ask → Codex review → отчёт. Ошибка / uncertain / Stop → очередь **paused**, без авто-повтора и без перехода к следующей (Resume = unpause + next waiting). Состояние: `%USERPROFILE%\.cli_chat_dispatcher\task_queue.json` (переживает перезапуск GUI; mid-flight → failed). Параллели / yolo / автопокупка лимитов — нет. Отчёт: `logs/latest_queue_report.txt`.

## Smoke

```bat
python tools\smoke_cli_dispatcher.py --provider both
```

## Offline tests

```bat
python -m pytest tests\test_cli_dispatcher_offline.py tests\test_cli_dispatcher_relay.py tests\test_cli_dispatcher_safe_task.py tests\test_cli_dispatcher_transcript_log.py tests\test_cli_dispatcher_queue.py -q
```

## Ручной прогон Queue (один цикл)

1. Ярлык **CLI Chat Dispatcher** (не Bridge) → Mode **Queue**.
2. Project → Browse на git-репо; Tests оставить `git status --short`.
3. В input: простая задача («добавь строку-маркер в README.md») → **Send** (Codex planning).
4. Дождаться **Awaiting Approve** → проверить diff → **Approve** (или Deny).
5. Дождаться отчёта (Cursor notes + Codex PASS/FAIL). При FAIL/ошибке очередь paused → **Resume** только вручную для следующей waiting.
6. Опционально: Send ещё 1–2 задачи до/после — они видны слева как `[waiting]` / `[done]`. Перезапуск GUI: `task_queue.json` сохраняет очередь; mid-flight помечается failed.
