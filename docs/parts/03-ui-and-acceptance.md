# 03 · UI «Проектная задача» и offline acceptance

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
