# 01 · Context pack и Cursor executor

| | |
|---|---|
| **Код** | Ориентир stage1: новые модули под `cli_dispatcher/` (context/protocol/executor); существующие `providers/chrome_gpt.py`, Cursor CLI provider. Не трогать Bridge `send_journal`. |
| **Слой** | 1 |
| **Статус** | ⬜ см. [MAP](../../MAP.md) |
| **Навигация** | [INDEX](INDEX.md) · [TZ](../TZ.md) |

## Consent → context pack

После confirm собрать пакет для Chrome GPT:

- Цель, путь проекта, conversation id (pin), round/deadline.
- MAP / ТЗ целевого проекта (если есть), нужные tracked text files, `git status` / scoped diff.
- Список **явных omissions** (файл/причина: binary, secret pattern, size, outside allowlist).
- Результаты предыдущего executor + host tests (если round > 0).

Не включать: `.env`, credentials, личные sessions других продуктов, runtime dumps, содержимое `.git/` как blob, symlink targets outside root.

Лимит размера — truncate с записью omission, не молча.

## JSON protocol (координатор)

Ожидать один fenced JSON object (`action` / `instruction` / `reason`). Парсер:

- Лишний prose вокруг fence — допустим, если ровно один валидный object.
- Несколько JSON / битый JSON / `execute|revise` с пустым instruction → stop / `need_user`, executor не стартует.
- Поля кроме трёх канонических — игнорировать; не исполнять как shell.

## Executor (Cursor Auto)

- Model: **auto** (подписка), режим **agent/edit default**, не ask/readonly.
- Не передавать: `--force`, yolo-флаги, `--sandbox enabled` (Windows).
- Instruction = текст из JSON; не смешивать с произвольным shell из GPT.
- Timeout: `min(600s, residual_deadline)`.
- Итог executor — структурированный отчёт (changed paths, diff summary, exit/uncertain), данные для следующего coordinator turn.

## Проверка (после реализации stage1)

```powershell
python -m pytest tests/ -q -p no:cacheprovider -k "project_loop or context_pack or coordinator_json"
```

(имена тестов уточнить при коде; сейчас файла может не быть.)
