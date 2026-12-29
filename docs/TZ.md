# ТЗ — CLI Chat Dispatcher: project_loop (GPT Chrome ↔ Cursor Auto)

Явное применение результата в оригинал и проверенный откат — [part12](parts/12-result-promotion.md).
Эта локальная операция не включает Live Send и не заменяет принятие внутренней версии.

Отдельный исследовательский GPT-only офлайн-контракт — [part09](parts/09-gpt-analysis-offline.md).
Он дополняется отдельным React-входом и типом host-разрешения, не ослабляя проектный
runner/готовность/разрешения. План разработки, этапы и приоритеты — в [plan.md](../plan.md);
фактическое состояние и результаты проверок — в [MAP.md](../MAP.md).

## Цель

Один GPT в Chrome руководит; Cursor Auto реально редактирует выбранный проект; мост собирает context / tests / diff и возвращает GPT — без копирования руками. Legacy Queue / Safe-task сохраняются.

## MVP / слои

| Слой | Технический контракт |
|------|----------------------|
| 0 | ACK floor и документация |
| 1 | Context pack, JSON protocol, Cursor Auto executor, persist/core |
| 2 | UI проектной задачи и offline acceptance |
| Live | Отдельно подтверждённый живой прогон |

План разработки — [plan.md](../plan.md). Фактическое состояние — [MAP.md](../MAP.md).
Parts — техника: [parts/INDEX.md](parts/INDEX.md).

## Сохранить / добавить

- **Сохранить:** Queue, Safe-task, Chrome GPT chat path, ACK/uncertain guards, без Bridge SQLite journal.
- **Новый workflow:** `project_loop` — один проект за раз, закреплённый Chrome conversation, Cursor model **auto** в **настоящем edit/default agent режиме** (не ask), без `--force` / yolo.
- **Windows:** не передавать `--sandbox enabled`. Платные API не использовать.
- Модель в Chrome выбирает пользователь; Dispatcher **не** переключает модель через UI ChatGPT.

## Актуальный React consent

Для обычного R2/R3 одно «Разрешить и запустить» покрывает задачу: GPT составляет план, host сам проверяет границы и выполняет безопасные действия в рабочей копии. Крупный, расширенный или опасный план снова требует решения. Контракт [part07](parts/07-task-consent-and-background-start.md), пользовательский сценарий проектов [part08](parts/08-user-project-workflow.md). Глобальный ARM не включается; legacy протокол ниже сохранён для совместимости.

## Initial consent (legacy preview + confirm)

Перед стартом цикла пользователь явно подтверждает:

1. Путь к **одному** git-проекту.
2. Цель (текст).
3. Конкретный Chrome **conversation** (уже выбранный/проверенный pin).
4. Preview контекста (что уйдёт в GPT) с **явными omissions**, без тихого обрезания.
5. Разрешённые проверки (команды) и допустимые пути изменений.

**Не передавать в контекст:** секреты, `.env`, личные данные, runtime pid/логи, `.git` internals как payload, symlinks outside project root.

**Передавать (bounded):** MAP / ТЗ целевого проекта при наличии; необходимые tracked text source + diff; список omissions если что-то выкинуто лимитом.

Один старт consent разрешает до **60 мин wall-clock** и до **6 executor**-раундов. Новый consent — новый старт.

## Протокол решений GPT

Ответ координатора — **один** JSON object в fenced `json` блоке:

| Поле | Тип | Правило |
|------|-----|---------|
| `action` | string | `execute` \| `revise` \| `complete` \| `need_user` |
| `instruction` | string | Для `execute`/`revise` — непустая; иначе может быть пустой |
| `reason` | string | Краткая причина |

- Никаких произвольных shell commands из ответа GPT.
- Разрешённые проверки задаёт пользователь при consent; результат Cursor / host tests — **данные для GPT**, не shell directives.
- Неизвестный / битый JSON → `needs_user` / stopped, без auto-retry.

## Цикл

```
prepare → coordinator (Chrome GPT) → executor (Cursor Auto) → host tests
  → coordinator review → repeat | done | needs_user
```

- **complete** только если: ≥1 успешный executor, фактические разрешённые checks успешны, GPT дал `complete`, scoped diff/WIP сохранены (не затёрты).
- Max **6** executor rounds; **60 min** wall-clock; каждый provider call ≤ **600s** и не длиннее residual deadline.
- `unknown` / `uncertain` / `deny` / `timeout` / `cancel` → `needs_user` / stopped.
- Запрещено: autoretry, silent resend, автопродолжение после restart процесса Dispatcher.

## Persist и блокировки

Перед каждым side-effect писать durable state: `task_id`, `state`, `round`, `deadline`, coordinator+cursor session ids, scoped/baseline file hashes, `last_safe_phase`, `pending_operation`.

- Одна активная `project_loop` на процесс; **единая блокировка** с обычными Chrome/CLI send.
- Stop останавливает только **свои** активные процессы цикла.
- Restart при active → `needs_user`, **no resend**.
- Тесты: не писать в shared real `%USERPROFILE%/.cli_chat_dispatcher` sessions; только isolated fixtures.

## WIP / worktree / commit

- Default: работа в **existing main active project** (пользователь не любит лишние worktrees).
- Preexisting WIP: forbidden paths + hash baseline; overlap с чужими правками → **pause** (`needs_user`), не overwrite / не stage чужое.
- Auto-commit закрывающего слоя — только после review координатора цикла; **не** коммитить чужой WIP (`model_prefs.py` и т.п.).
- Нет automated publishing / push / merge / торговых ордеров.

## UI (слой 2)

- Вкладка **Задачи**: один сценарий **«Проектная задача»** (рядом с legacy Queue / Safe-task).
- Один primary preview + confirm once; статусы: stage / round / elapsed / stopped / error / report / **Stop**.
- Не React; не parallel multi-loop; не плодить лишние кнопки.
- Chrome остаётся background после user login/selection — без foreground automation (мышь/focus steal).

## Не делаем

- Не смешивать несколько слоёв в одном коммите; текущий этап смотреть в [plan.md](../plan.md), состояние — в [MAP.md](../MAP.md).
- Платный API, force, yolo, `--sandbox enabled` на Windows для этого цикла.
- Push / merge / publish из цикла.
- Управление моделью ChatGPT через UI.
- Автоповтор uncertain / resend после restart.
- Live Send без отдельного разрешения.
- Правка/коммит чужого WIP `cli_dispatcher/model_prefs.py`; трогать `_tmp_run_ux_tests.ps1`.
- Обещать «тесты = ноль багов».

## Готово когда

### Stage 0

- ACK floor: tiny timeout → ≥0.35s; uncertain без retry click (offline).
- `docs/` bootstrap + MAP обновлён под project_loop.
- Координатор ревьюит и коммитит stage0 (исполнитель **не** коммитит).

### Stage 1–2 / Live

- Этапы — [plan.md](../plan.md), состояние — [MAP.md](../MAP.md); complete-критерии цикла — выше.

## Регрессия / тесты

### Контракты

1. CDP evaluate budget для send-phase ≥ **0.35s** даже near deadline; не 1ms.
2. После click при uncertain/timeout — **повторный click запрещён**.
3. `project_loop` и обычный Chrome/CLI send не пересекаются без единой блокировки (stage1).
4. Consent omissions явные; silent truncate запрещён (stage1).
5. GPT JSON без валидного `execute`/`revise` instruction → не запускать executor (stage1).
6. Restart active loop → needs_user, no resend (stage1).
7. Тесты не пишут shared real sessions (всегда).

### Команда (stage0 ACK)

```powershell
python -m py_compile cli_dispatcher/providers/chrome_adapter.py
python -m pytest tests/test_cli_dispatcher_chrome_virtualized.py -q -p no:cacheprovider
```

Native opt-in **только** при `$env:DISPATCHER_NATIVE_TESTS='1'` (не гонять весь UI-suite на stage0).

### Не тестируем автоматом

- Live Connect→Send→Reply; визуальный Tk «на глаз»; cold start ярлыка; реальный Cursor agent run.

### Ручной смоук (после stage2, по разрешению)

1. Offline fixture cycle без CDP.
2. Consent preview показывает omissions.
3. Stop на mid-cycle → stopped, no resend.
4. Один разрешённый live — отдельная команда пользователя.

### Политика агента

Правка ACK / chrome_adapter → targeted virtualized file. Правка project_loop стыка → тесты из будущего part + этот блок. Нет теста на новый стык → минимальный offline fixture.

## Проверка (ожидание stage0)

- `py_compile` — без ошибок.
- Virtualized tests: passed; native GUI test skipped без `DISPATCHER_NATIVE_TESTS`.
- Нет изменений в `model_prefs.py` / `_tmp_run_ux_tests.ps1` от этого этапа.

## Таблица parts

| Part | Содержание | Код |
|------|------------|-----|
| [01-context-and-executor](parts/01-context-and-executor.md) | Consent, context pack, JSON, Cursor Auto | stage1 modules + providers |
| [02-project-loop](parts/02-project-loop.md) | Cycle, deadlines, persist, WIP, commit | stage1 core |
| [03-ui-and-acceptance](parts/03-ui-and-acceptance.md) | Tasks UI + offline acceptance | stage2 GUI |
