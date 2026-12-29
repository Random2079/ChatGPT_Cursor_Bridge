# Multi-agent routing V1

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). Этот part — техника вертикального среза.

## Цель

Канон формата для ChatGPT — [BRIDGE_PROTOCOL.md](../../BRIDGE_PROTOCOL.md).
Новые задания идут блоком `@bridge` с обязательной строкой `target: <alias>`.
Совместимый блок `<<<CURSOR_TASK>>>` без `target:` по-прежнему уходит
дефолтному исполнителю. Блок `@bridge` без `target:` и без однострочной
`bridge: …` отклоняется.

Зарегистрированный исполнитель может быть `cursor`, `codex`, `worker` или `worker_ai`.
Codex запускается официальным `codex exec --approve-for-me` через текущий ChatGPT login,
в рабочей папке выбранного репозитория. API key Bridge не использует.

Локальный Worker (`worker` / `worker_ai`) не использует Cursor DOM и не вызывает shell:
только `read_file` / `write_file` / `edit_file` внутри выбранной папки, с журналом и
откатом. `worker` принимает структурированный `WORKER_DIRECT` JSON; `worker_ai` —
`WORKER_AI` текст через локальный Ollama `qwen3:4b-instruct` и те же инструменты.
Готовый ответ сразу попадает в существующую durable очередь автовозврата GPT; Cursor
по-прежнему ждёт ответ в закреплённом чате.

## Реестр

Файл `state/multi_agent/agents.json`:

- `alias` — уникальный ключ маршрута
- `executor` — `cursor` (по умолчанию), `codex`, `worker` или `worker_ai`
- `title`, `repo`, `chat_id`, `project_id`
- Один Cursor chat ID — не больше чем у одного агента

RPC: `list_multi_agents`, `register_multi_agent`, `unregister_multi_agent`,
`stop_multi_agent`, `multi_agent_handoff`.

## Маршрутизация

`parse_addressed_command` / `parse_command`:

```
@bridge
target: alpha
тело задания
@endbridge
```

- Для `@bridge` строка `target:` обязательна, если это не управляющая `bridge: …`
- Неизвестный `target` → `unknown_target`, без отправки в другой чат
- Совместимый `<<<CURSOR_TASK>>>` без `target:` уходит дефолтному исполнителю
- Legacy `@Cursor` target не поддерживает

## Очереди и доставка

`MultiAgentHub`: независимые `AgentLane` (busy / queue / stop).
Занятый агент не блокирует process_ready других. Очереди пишутся в
`multi_agent/lanes_queue.json` и переживают перезапуск Bridge; in-flight
`uncertain` автоматически не перезапускается. Для Codex успех хода не равен выходу процесса: после `turn.completed` и итогового ответа результат можно сохранить и вернуть, даже если cleanup занял больше 5 с или stdout оборвался после этих подтверждений. STOP во время delayed cleanup успехом не считается. Живой PID блокирует следующий запуск того же alias. Одновременно не больше
`max_parallel` (по умолчанию 2) async-задач; один `repo` / worktree —
не больше одного running lane. `cancel_task` снимает элемент из очереди.
Дубликаты по `alias+source_id+body` отбрасываются. Перед Send повторно
сверяются `alias` и `chat_id` с реестром.

`bridge_gate.dispatch_once(..., multi_agent=hub)`:

- с `target` → queue + `process_ready(wait=False)` (без sync HOL на Codex/ask)
- без `target` → прежний `cursor.deliver_auto`
- inbox `receive` допускает новые `captured` при живых `pending`; клинит только `uncertain`

## Обратный канал и контекст

- Результаты: `multi_agent/results/<project_id>/<task_id>.json`
  (`project_id`, `chat_id`, `task_id`, `status`, при ответе — `text`)
- Контекст/handoff: `multi_agent/contexts/<project_id>.json`
- Clipboard не является единственным хранилищем результатов маршрута

### Автовозврат в GPT (`gpt_return`)

- После `sent` в Cursor — `expect` (FIFO на `chat_id`)
- Стабильный завершённый ответ → durable очередь `state/gpt_return/queue.json`
- Доставка в закреплённый GPT-чат (extension `recording`+`pin_match` + CDP probe)
- Hold при `composer_draft` / streaming(`busy`) / pin mismatch — без потери item
- Формат `<<<BRIDGE_RESULT>>>…<<<END_BRIDGE_RESULT>>>` без `CURSOR_TASK` (анти-цикл)
- Переключатель `arm_gpt_return` / `stop_gpt_return`; общий STOP гасит и автоотправку, и возврат
- Разрешение process-local (`gpt_return_auth`), на диск не пишется; очередь переживает рестарт

## Адресная доставка / DOM

Исследование (код + MAP):

- Смонтированная, даже скрытая панель: существующий pin-scoped insert/click
- Строка в сайдбаре без панели: один DOM open (`open_cursor_chat`), без фокуса ОС
- Выгруженная панель (`panel_absent_from_dom`): fail-closed, не «угадывать» скрытый чат
- Глобальные хоткеи / Alt+Tab не используются

## UI

Мини-пульт: список `multi_agents.agents` со статусами
доступен / занят / очередь / недоступен / ошибка; Stop на агента и общий STOP.

## Управление исполнителями из ChatGPT

Локальные команды `bridge: …` обрабатывает сам Bridge (без LLM Cursor/Codex).
Ответ уходит в автовозврат как `BRIDGE_AGENT_CONTROL` JSON. Нужны привязка GPT,
автоотправка и автовозврат. Повтор того же `response_id` не исполняется.

Канон — `@bridge`. Совместимый `<<<CURSOR_TASK>>>` с той же однострочной командой тоже принимается. Без `target:` у управляющих команд:

```text
<<<CURSOR_TASK>>>
bridge: list_agents
<<<END_CURSOR_TASK>>>
```

```text
@bridge
bridge: list_agents
@endbridge
```

| Команда | Назначение |
| --- | --- |
| `bridge: list_agents` | Исполнители: id/alias, project, model, mode, session, availability, busy |
| `bridge: list_projects` | Известные локальные проекты Codex / CursorCLI |
| `bridge: list_models <Codex\|CursorCLI\|ACP>` | Каталог моделей |
| `bridge: list_sessions <Codex\|CursorCLI> <project-id> [page]` | Сессии проекта |
| `bridge: create_agent CursorCLI <alias> <project> [model=auto] [mode=agent\|ask] [session=new\|<id>]` | Новый CursorCLI; по умолчанию Agent+Auto+новая ACP-сессия |
| `bridge: create_agent Codex <alias> <project> [session=new\|<id>]` | Новый Codex |
| `bridge: update_agent <alias> [model=…] [mode=…] [session=…]` | Параметры idle-исполнителя; `session=new` пересоздаёт seeded ACP без удаления alias |
| `bridge: select_agent <alias>` | Основной исполнитель для заданий без `target:` |

`session=new` для CursorCLI: `session/new` → минимальный Ask seed → bind ID → close.
Пустой ID без seed после выхода ACP-процесса не загружается (`Session not found`).
Задание не создаёт сессию автоматически. Ошибка `session/load` остаётся видимой.

Примеры. Каждая команда — отдельный завершённый ответ, маркеры на отдельных строках:

```text
@bridge
bridge: list_projects
@endbridge
```

```text
@bridge
bridge: create_agent CursorCLI SubRipper SubRipper model=auto mode=agent session=new
@endbridge
```

```text
@bridge
bridge: update_agent SubRipper session=new
@endbridge
```

```text
@bridge
bridge: select_agent SubRipper
@endbridge
```

Задание после создания:

```text
@bridge
target: SubRipper
Ответь одной строкой: BRIDGE_OK
@endbridge
```

Строки `bridge: …` без `@bridge` / `@endbridge` парсер не принимает.

Cursor IDE через Desktop CDP (`:9226`) в `create_agent` не создаётся: на актуальных
сборках Cursor Desktop CDP обычно недоступен; рабочий путь — CursorCLI/ACP.
Legacy `bridge: catalog|sessions|models|create|select` сохранены.

## Не в этом слое

Задержки расширения, автоочистка черновика Cursor, Live Send в реальные проекты.

## Проверки

`tests/test_multi_agent.py` — три адресата, unknown target, busy isolation,
duplicate, unavailable, open-then-send, раздельные results, handoff, chat mismatch.
`tests/test_gpt_agent_commands.py` — parse/execute list/create/update/select без LLM.
