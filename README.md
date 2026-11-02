## Задачи, история и копирование R2

«+ Новая задача» → ввести текст → «Добавить задачу»: сохраняется черновик, отправок нет.
Открыть черновик → «Подготовить запуск» → preview. Дальше «Разрешить и запустить», затем отдельное «Одобрить план и запустить» перед Cursor. Preview сам ничего не отправляет.
Внутри задачи: «Удалить задачу» (только запись, файлы сохраняются) и «Скопировать отчёт» (итог + проверки + журнал задачи).
«Логи → Скопировать все логи» копирует весь сохранённый журнал без лимита экрана.

## React R2 — безопасный запуск

При запуске Bridge сам поднимает отдельный Chrome-профиль в фоне и находит закреплённый GPT-чат. Окно Chrome не получает фокус. При запуске/повторном подключении окно только выделенного Chrome Bridge сворачивается; основной пользовательский браузер не затрагивается. Значок Chrome на панели задач при этом может оставаться.
Если требуется вход — приложение сообщит об этом; войдите в отдельном Chrome Bridge, затем нажмите «Подключить GPT». Эта кнопка не отправляет сообщений.
Если уже открыта старая sandbox-версия, закройте только её и откройте **Bridge с рабочего стола**. Ярлык не подхватывает окна из другой рабочей копии. У актуального окна вверху **«Bridge · основной»**, отдельная группа панели задач.
Обычный запуск: задача → «Подготовить контекст» → «Разрешить и запустить» → просмотр плана → «Одобрить план и запустить». До одобрения Cursor не работает. Stop отзывает разрешение; крупная доработка снова требует решения.
После обновления перезапустите только Bridge в удобный момент; Chrome перезапускать не нужно.
Проверенный полный фоновый цикл: [приёмка](docs/reports/2026-11-01-background-ui-e2e.md).

Большие запросы (от 2500 символов) передаются GPT как TXT с короткой инструкцией.
ACK проверяет новый user-turn и полное совпадение инструкции; неопределённость запрещает повтор.
Последняя независимая приёмка и ограничения: [TXT audit](docs/reports/2026-11-01-txt-integration-audit.md).

Рабочая копия: **`C:/Dev/DS/ChatGPT_Cursor_Bridge`**. Основной ярлык на рабочем столе: **Bridge**.
Старые worktree и резервные копии сохранены для отката; основной запуск — ярлык Bridge.
`python launch_react_r2.py` (или `launch_react_r2.cmd`) открывает **R2 real adapters, Live Send DISARMED**. Существующий R1 launcher остаётся fixture.
`python tools/r2_preflight_ro.py` и `python desktop_main.py --dry-ui` используют ту же hello-песочницу, ничего агентам не отправляют.
Preview не разрешает Live Send. Python проверяет разрешение до runner и перед каждой отправкой; restart возвращает DISARMED.
Обычному пользователю CLI ARM не нужен: интерфейс выдаёт ограниченное разрешение конкретной задаче, не всему приложению. Legacy CLI-флаг сохранён для совместимости, автоматически не вызывается. Техника: [part07](docs/parts/07-task-consent-and-background-start.md).
При uncertain — остановка без retry. Техника/проверки: [part 05](docs/parts/05-react-desktop-r2.md); очередь: [MAP](MAP.md).

> **Актуальный продукт в этой ветке — CLI Chat Dispatcher.**
> Начать с [MAP.md](MAP.md) (канон очереди), затем [docs/TZ.md](docs/TZ.md) / [docs/PROMPT_FOR_AGENT.md](docs/PROMPT_FOR_AGENT.md), [CLI README](cli_dispatcher/README.md), [передача](HANDOFF_CURRENT.md).
> Цель `project_loop` (GPT Chrome ↔ Cursor Auto) — в TZ/MAP; engine/UI цикла по стадиям. Ниже — справка старого CDP Bridge; не запускать его вместо Dispatcher.

# ChatGPT ↔ Cursor Bridge (MVP)

Локальный Windows-мост между чатом **ChatGPT (браузер)** и **Cursor**: без OpenAI API и без внутренних API Cursor. Обмен через Copy / Paste / Enter и маркеры в тексте ответа.

## Маркеры

| Маркер | Смысл |
|--------|--------|
| `[[BRIDGE:SEND]]` | Ответ готов — переслать другой стороне (маркер **не** передаётся) |
| `[[BRIDGE:STOP]]` | Остановить мост |

Пока маркера нет или UI неоднозначен — мост **ставит на паузу**, а не шлёт наугад.

## Песочница (worktree)

Автономные правки — только в Git worktree, см. [SANDBOX.md](SANDBOX.md):

```powershell
.\tools\sandbox_status.ps1
.\tools\sandbox_new.ps1 -TaskId 001 -Title "short-slug"
```

Без auto merge/push/reset. Секреты и `main` не трогать.

## Быстрый старт

**Ярлык / панель задач:**  
`.\tools\install_desktop_shortcut.ps1` → Desktop `ChatGPT Cursor Bridge.lnk` (иконка `launch\app.ico`) → ПКМ по ярлыку → закрепить на панели.  
По умолчанию `wscript`→`launch.vbs`→`pythonw` (ASR Defender режет свежий `BridgeLauncher.exe`). См. `launch/README.md`.

Или из консоли:

```powershell
cd C:\Dev\DS\ChatGPT_Cursor_Bridge
python -m pip install -r requirements.txt
python app.py
```

1. Режим **Test (mock windows)** → Start.  
2. Два окна сами обменяются скриптовыми репликами до `[[BRIDGE:STOP]]` или лимита.  
3. Лог внизу панели.

Аварийный стоп: **Ctrl+Alt+Shift+B** (на части систем нужен запуск от администратора для глобальных хуков).

## Тесты без GUI-агентов

```powershell
python -m pytest tests -q
```

## Live (осторожно)

1. Открой ChatGPT и Cursor с нужными чатами.  
2. В панели: **Live** → Refresh windows → выбери два окна → кто начинает → Start.  
3. У стартующего агента уже должен быть **завершённый** ответ с `[[BRIDGE:SEND]]`.  
4. Max relays по умолчанию **10**.

### Проверка UIA до живого прогона

```powershell
python tools/inspect_windows.py
python tools/inspect_windows.py --hwnd <id>
```

Ищи Copy/Stop в выводе. Если Copy-like controls = 0:

- Chrome/Edge: перезапусти с флагом  
  `--force-renderer-accessibility`  
  (ярлык или командная строка).
- Cursor: дерево часто неполное — мост честно уйдёт в Pause.

### Промпт для обоих агентов (вручную)

```
When your reply is ready for the other agent, end with [[BRIDGE:SEND]] on its own line.
To end the exchange, end with [[BRIDGE:STOP]].
Do not put secrets, passwords, or system files in replies.
```

## Безопасность MVP

- Лимит пересылок за сессию (по умолчанию 10).  
- Dedup одинаковых payload.  
- Не шлём, пока виден Stop/generating.  
- Буфер обмена трогаем только в активной сессии; чужие окна не биндим сами.  
- Текст от агента недоверенный: не меняет правила моста.  
- Нет автозапуска терминала / install / git push.

## Что обещаем / что нет

| | |
|--|--|
| Работает сейчас | Mock-режим, маркеры, dedup, лимит, пауза, лог, hotkey |
| Нужно ручное подтверждение | Live Copy через UIA на твоих ChatGPT + Cursor |
| Пока ненадёжно | Определение конца генерации без Stop-кнопки в UIA; Cursor webview |

Приоритет: **надёжность и остановка при сомнении**, не «полная автономия».
