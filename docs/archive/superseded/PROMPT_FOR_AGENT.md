# Промпт для агента — CLI Chat Dispatcher

> **Неактуально.** Ноябрьский промпт песочницы `ai-cli-chat-dispatcher`. Актуальный старт: [README.md](../../../README.md), [plan.md](../../../plan.md), [MAP.md](../../../MAP.md), [DEV_HANDOFF.md](../../../DEV_HANDOFF.md).

**Путь:** `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/ai-cli-chat-dispatcher`
**Ветка:** `ai/cli-chat-dispatcher`

1. Сначала **[README.md](../../../README.md)**, **[plan.md](../../../plan.md)** и **[MAP.md](../../../MAP.md)** — цель, план, фактическое состояние.
2. Затем **[docs/TZ.md](../../TZ.md)** и нужный **[docs/parts/…](../../parts/INDEX.md)** — техника, не второй план.
3. Запуск / legacy UI: [cli_dispatcher/README.md](../../../cli_dispatcher/README.md).
4. Снимок передачи: [HANDOFF_CURRENT.md](HANDOFF_CURRENT.md) (не текущая передача).

**Сейчас (см. MAP):** stage0 = ACK floor + TZ/docs. Engine/UI `project_loop` — stage1/2, не смешивать.

**Не делаем без явного разрешения пользователя:** live Chrome Send, push/merge, force/yolo, платные API, правка чужого WIP `cli_dispatcher/model_prefs.py`, удаление `%USERPROFILE%/.cli_chat_dispatcher`, повтор uncertain/`проверка-2`.

**Git:** коммит этапа — по правилам пользователя/координатора; **пуш только по явной просьбе**. Не коммитить runtime, `.env`, `_tmp_run_ux_tests.ps1`, sessions.
