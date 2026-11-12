# MAP — CLI Chat Dispatcher

### Исправление запуска — 2026-11-11
- Запуск R3 падал с `R2 hello project incomplete`: в старой TEMP hello-папке отсутствует `check_result.py`. R3 теперь допускает загрузку каталога с неполной скрытой hello-папкой, не восстанавливает файлы и не запускает старую задачу. Строгая проверка отдельного R2 сохранена.
- Проверено на сохранённом состоянии: настоящий backend загружается в DISARMED; окно `Bridge — проекты и задачи` запущено и отвечает. Физическая визуальная приёмка не заявляется. Live Send не выполнялся.

Обновлено: 2026-11-08 (**UX добавления проекта**, offline; до этого — одно разрешение на задачу; Live/SubRipper — только с явным Live Send). **Канон статуса/очереди.**

## 🎯 Продуктовая очередь: цель → автономная работа → результат

Это актуальная очередь развития. Владелец управляет целями и принимает результаты; Bridge организует GPT/Cursor и проверки. Нижние разделы сохраняют техническую историю, но старые сценарии не заменяют эту очередь.

### Открыть результат задачи — ✅ приложения / ⬜ сайты, 2026-11-12
- Цель: после выполнения задачи проверить приложение или сайт одной кнопкой «Открыть результат» в Bridge, без ручного поиска папок и ярлыков. Первый слой реализован: Python GUI и отдельное окно «Фон» SubRipper. Сайты не реализованы.
- Реализация: `ResultApps` + отдельный дочерний host + RPC `open_result_app(task_id, token)` и кнопка у завершённой задачи (включая историю). Host сам распознаёт ограниченные GUI-точки входа по AST; текст команд модели не исполняется. Проверяются sandbox/привязка к оригиналу/ссылки/новая задача в той же папке/сохранённый manifest. Профиль проверки отдельный; повторные клики не плодят процессы, lock защищает и после рестарта backend. Ошибки с хвостом журнала видны в UI и копируемом отчёте. Это не OS sandbox; неизвестный способ запуска требует поддержки, а не угадывания.
- Приёмка слоя: 24 pytest PASS, 1 SKIP (symlink privilege) для запуска и копий + 27 desktop_service PASS; 46 React PASS, build PASS; настоящий WebView2 → production RPC → отдельное Tk-приложение → GUI callback → статус закрытия PASS (`work/result-app-smoke-bb5b2802/report.json`). Это локальный UI-smoke с seeded complete task, не GPT/Cursor E2E. У сохранённой SubRipper task `431f4d50-904f-419d-ba6a-7b1a0b494c46` рецепт «Фон» найден и result manifest совпал; её окно этим этапом не запускалось, визуальный вид не заявляется проверенным. Live Send/ARM/journal не менялись.
- Шаг 1 — приложения: сохранить для конкретной задачи способ запуска проверенной рабочей копии; кнопка открывает её, показывает «Запускаю / Открыто / Ошибка» и доступный журнал ошибки. Первый пример — окно «Фон» SubRipper. Не переключаться незаметно на уже открытый оригинал.
- Шаг 2 — сайты: запустить локальный сервер нужной копии без лишней консоли, дождаться готовности и открыть его адрес; повторный клик использует тот же сервер. При занятом порте не открывать чужой сайт. Завершать только сервер, запущенный Bridge для этой проверки.
- Общее: агент предлагает способ запуска, host проверяет путь, аргументы и принадлежность результата выбранной задаче/копии. Нет произвольного исполнения текста ответа модели, установки зависимостей, публикаций или новых GPT/Cursor-отправок от кнопки. Если способ запуска неизвестен — конкретная причина вместо ложного успеха.
- Приёмка: приложение и сайт действительно открываются из нужных копий; оригиналы не изменены; повторный клик не плодит процессы; ошибки видны; старая задача не открывает результат новой. Проверять запуск отдельно от тестов и принятия результата.
- Делать по одному слою: сначала приложения, затем сайты; без редизайна и переделки ProjectLoopRunner.

### A. Преемственность проекта — ✅ первый слой готов
- Принять результат → проверенный внутренний снимок → следующая задача продолжает его в независимой копии.
- Старые задачи, версии, WIP и оригиналы сохраняются. Непринятые изменения не подмешиваются.
- Приёмка: две задачи через ProjectLoopRunner с fake-провайдерами + restart/stale/tamper/failed/cancel. 41 backend PASS, 37 React PASS, build PASS. f455a53. Это не live Chrome приёмка.

### B. Одно разрешение на работу по цели — ✅ интегрирован offline в рабочую ветку
- Выбрать проект → написать цель → одно «Разрешить и запустить». Подготовку контекста Bridge выполняет сам.
- GPT составляет план; host сам проверяет границы и пропускает обычные действия внутри разрешённой цели и безопасной копии. Штатный план не требует второй остановки. `requires_approval=false`, `change_size=small` и саморазрешение модели не являются разрешением.
- Реальный submit (CDP/UIA `paste_and_send` и любой запуск Cursor CLI, включая ask/plan/execute) не выполняется, пока host не привязал живой grant к этому тексту. Прямой вызов адаптера и experiment-скрипт блокируются в коде. Process ARM и preview сами ничего не отправляют.
- После Cursor host меряет фактический diff. Автопродолжение только внутри своих пределов: ≤5 явных файлов, ≤200 строк, ≤20000 байт. Иначе, а также если размер не измерить или файл вышел за область, результат не принимается и нужно новое решение владельца.
- Повторный disposable hello не блокируется собственным `hello_dispatcher.txt`. Чужой незакоммиченный файл по-прежнему не перезаписывается.
- Сохранены task/pin/копия/пути/срок, Stop, бюджет времени/executor и ≤3 task-related fix. Глобальный ARM не включён. Оригиналы и защищённый WIP не меняются. Uncertain send не повторяется. Рестарт разрешение не продолжает.
- Интеграция: FF `4a2b0f4` → `1ce570ba` в `cursor/autonomous-project-loop-f69a`; rollback `backup/pre-single-grant-integration-4a2b0f4` + tag `rollback/pre-single-grant-20261107`. Offline приёмка после интеграции: 115 pytest + 37 React + build. Live не гоняли. Disposable E2E fixture: `work/e2e-single-grant-20261107/`.

### UX: добавить проект → задача — 🧪 offline зелёный, ждёт ручной приёмки (2026-11-08)
- Причина «Добавить копию часто заблокирована» — только UI: кнопка была неактивна при пустом поле пути («Выбрать папку» лишь вписывал путь, нужен второй клик) и молча — при открытом подготовленном запуске или идущей задаче; блок стоял внизу сайдбара. Backend добавления работал (журнал: успешные add_project_result).
- Теперь: «+ Добавить проект» вверху сайдбара и в пустом экране → окно выбора папки Windows → сразу `add_local_project`; статусы «выбор / создаю копию / подключён / ошибка» у кнопки; причина блокировки текстом + «Отменить подготовленный запуск» (тот же `stop_task`). Ручной путь — в свёрнутом «Указать путь вручную».
- «+ Новая задача» — в заголовке выбранного проекта, с причиной недоступности. Шкала «Проект → Задача → Разрешение → Результат». Пути/инструкции/проверки/архив проекта — в «О проекте». История задач — отдельное окно (как логи); «Скопировать отчёт» — в «Текущая работа».
- Backend, Live Send, разрешения, Stop, привязка чата не менялись. Проверки: 41 React + build; новый pytest реальной цепочки RPC (chooser → add_local_project) на папке без git: новая выбранная копия, повтор не дублирует, оригинал байт-в-байт, restart сохраняет; широкий pytest exit 0. Live не запускали. Откат: родитель этого коммита (`8cf17da`).

### Визуальный дизайн — 🧪 A Graphite реализован, ждёт ручной приёмки владельца (2026-11-08)
- Сделано: `desktop_ui/src/style.css` переписан (тёмная палитра Graphite, акцент `#5EB8AC`, без стекла/неона), в `App.tsx` только разметка — аватар проекта с оттенком (`--hue` от пути/ID), шапка проекта с цветной полосой, LED-пилюли подключения (подключение/работает/вспышка «подключён»), история — выезжающая справа панель с затемнением. Тексты, действия кнопок, блокировки и логика `41c7d18` не менялись. Узкое окно ≤800px: список проектов за кнопкой «Проекты».
- Проверено: vitest 41/41, build; `tools/smoke_graphite_ui.py` — настоящий WebView2 + Python service, транспорт GPT/Cursor fake (Live Send не взводится, Cursor 0 вызовов): добавление 2 проектов, переключение, черновик → подготовка → «Разрешить и запустить» → план → «Остановить» (grant отозван), история, логи, 1280×760 и 780×640 при масштабе Windows 125%, без горизонтальной прокрутки, оригиналы не тронуты. Скриншоты — `work/graphite-ui-*/` (не в git).
- Откат: ветка `backup/pre-graphite-ui-518316a`.
- Осталось: ручная приёмка владельца в реальном окне; Live E2E на новом стиле не гонялся (нужно отдельное разрешение).
- Прототипы A/B/C: `docs/design-previews/bridge-2026-11/` (`index.html`), рабочий UI не менялся. Выбор владельца: **A Graphite** (тёмный минимализм, один бирюзовый акцент `#5EB8AC`, без теней) + из **C** только цвет проекта на аватаре и шапке проекта (без подсветки фона/стекла). Из B можно взять сегментный прогресс.
- Анимации по прототипу: LED подключения (пульс/вспышка/кольцо), переезд подсветки проекта 260 мс + смена содержимого 140 мс, история — выезжающая панель с Esc, прорисовка этапов. `prefers-reduced-motion` выключает всё.
- Реализация — отдельный слой: только `style.css`/разметка `App.tsx`, логика и тексты кнопок прежние; приёмка — React-тесты + build + кнопки в настоящем WebView2, затем ручная приёмка владельца.

### C. Восстановление после сбоев — ⬜
- Различать: до отправки ничего не произошло / отправка подтверждена / результат действительно неизвестен.
- Самостоятельно перепроверять безопасные состояния, восстанавливать соединение и исправлять обычные технические сбои в пределах бюджета. Никаких слепых повторов отправки.
- Ручное завершение uncertain уже есть как запасной путь; автоматическое восстановление ещё не готово.
- Если без владельца нельзя: что произошло, что Bridge проверил и какое конкретное решение требуется.
- Приёмка: TXT до Send, потеря ACK, disconnect, restart, stale preview; нет дублей, ложного успеха, потери истории и тупика без объяснения.

### D. Проверка выполнения цели — ⬜
- UI-задача → проверка поведения интерфейса; обработка файлов → контрольный вход/выход; исправление логики → воспроизведение ошибки и регрессия.
- Отчёты GPT/Cursor не заменяют фактические проверки. Старые ошибки отделены от новых.
- Итог: что изменено / чем подтверждено / что не работает или не проверено / где результат / готовность к переносу.
- Если нужен человеческий взгляд — дать конкретный объект, ожидаемое поведение и необходимое решение, а не поручение проверить всё.
- Приёмка: зелёные тесты при сломанном целевом поведении не означают complete.

### E. Полный реальный сценарий — ⬜ отдельное разрешение Live Send
- Координатор сам проводит приёмку: настоящий GPT + Cursor на безопасной копии, исправление ошибки, отчёт, принятие и вторая задача с продолжением результата.
- Владелец разрешает конкретный live-прогон, но не выполняет инженерное тестирование вместо агентов.
- Проверить фон Chrome, Stop, restart, отсутствие дублей и неизменность оригинала.
- До этого весь продукт не объявлять готовым по одним offline-тестам.

### Исполнение и границы
- Codex координирует; Cursor можно подключать к конкретному слою с проверяемой задачей. После его отчёта Codex читает diff и самостоятельно проверяет результат.
- Один слой → приёмка → MAP → локальный коммит. Без переписывания приложения целиком.
- Не удалять данные/копии/историю и не ослаблять защиты. Перенос в оригиналы, push и новые Live Send — по отдельному разрешению.

## 📍 Текущая готовность — 2026-11-07

| Слой | Статус |
|------|--------|
| Offline supervisor (prep→plan→Cursor→checks→judge→≤3 fixes→report) | ✅ зелёный (pytest + fixture e2e) |
| Single-grant (host bind + submit gate + Stop revoke) | ✅ offline интегрирован (`1ce570ba`); Live ⬜ |
| Chrome teardown on Bridge close (owned only) | ✅ offline; live UI close не заявляется |
| Live Send / полный auto ACK на реальном проекте | 🟡 нужен explicit permission |
| SubRipper live | 🟡 условно: disposable copy + Live Send «да» + structured pytest |
| Promote в оригинал | ⬜ вручную; Bridge originals не пишет |

`needs_user` — только когда реально нужно решение человека (WIP без безопасной копии, Live/uncertain, Stop, неоднозначность). Не из‑за baseline shared red и не из‑за dirty disposable при известном `source_origin`.

Рабочая ветка с обоими пластами: **`cursor/autonomous-project-loop-f69a`** (включает `d6ab698` Chrome teardown). База foregone: `codex/bridge-react-r1`.

## Autonomous ProjectLoop supervisor — 2026-11-05

- 🎯 Цель: user task → GPT plan → Cursor → host checks → GPT judge → ≤3 task-related fixes → ясный отчёт.
- ✅ Safe prep: при наличии принятой версии следующая задача продолжает её в новой копии (слой A выше). Без принятой версии прежний dirty-copy fallback сохраняется; старые файлы не перезаписываются.
- ✅ Checks: pre-execute baseline; **structured** (pytest) baseline-only failures не блокируют `complete`; **opaque** single-script failures по-прежнему требуют green exit.
- ✅ Cap: `MAX_TASK_RELATED_FIX_ATTEMPTS=3`; artifact `final_report` + `ready_to_promote` / promote_note в result_summary + UI.
- ✅ `needs_user` сужен: не каждый technical red / не каждый dirty copy.
- ⬜ Остаётся: Live path без permission; promote в оригинал ручной; opaque checks без baseline-waiver; uncertain/journal по-прежнему human gate.
- 🧪 Offline: `tests/test_check_baseline.py`, `tests/test_supervisor_e2e_offline.py` + project_loop/desktop regressions. Live/SubRipper в этой сессии не гоняли.
- 🚫 Relay/markers / original mutation / auto-push originals — без ослабления политики.

## Chrome lifecycle / teardown — 2026-11-04

- 🎯 При закрытии Bridge (окно / Exit path) останавливается только Chrome, который **этот** процесс Bridge сам запустил для CDP ChatGPT.
- 📁 Ownership: `bridge/cdp/launch.py` — session flag + launch PID + port + `.chrome-bridge` user-data-dir. Attach к уже живому CDP → `owned=False` (**foreign не убиваем**).
- ✅ Stop: сначала `Browser.close` по CDP; иначе `taskkill /PID … /T` только для PID с совпадением **port+profile** (никогда `/IM chrome.exe`).
- 🔗 Wire: `ChromeConnection.close` · `DesktopService.close` · `desktop_fixture_main` finally · Tk `app.py` / `cli_dispatcher/app.py` `_on_close` (после stop задачи / flush логов).
- 🧪 Offline: cold start / normal close / relaunch / attach-foreign — в `tests/test_cdp_launch.py` (+ смежные). Live ручная приёмка окна не заявляется.
- 🚫 Relay/send/markers/journal не менялись этим пластом.

## 📍 Актуальный проект

- **Основная рабочая папка Bridge R2:** `C:/Dev/DS/ChatGPT_Cursor_Bridge` · актуальная feature-ветка `cursor/autonomous-project-loop-f69a` (поверх линии `codex/bridge-react-r1`). Ярлык Desktop **Bridge** → Python3.12 pythonw → `launch_react_r2.py`, default DISARMED.
- Прежний `bridge-react-r2-fix` сохранён без удаления, detached на опубликованном `4d9f9fb`; не рабочий launcher.
- Tk sandbox (прежний канон GUI): `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/ai-cli-chat-dispatcher` · `ai/cli-chat-dispatcher`.
- Fixture R1: `python desktop_fixture_main.py` / `launch_react_gui.py` (AUMID R1). R2 safe: `python launch_react_r2.py` / `desktop_main.py --dry-ui` (DISARMED, AUMID R2). Tk: `python launch_gui.py`.
- Канон техники: [docs/TZ.md](docs/TZ.md) · parts [docs/parts/INDEX.md](docs/parts/INDEX.md) · React R1 [docs/parts/04-react-desktop-r1.md](docs/parts/04-react-desktop-r1.md) · R2 [docs/parts/05-react-desktop-r2.md](docs/parts/05-react-desktop-r2.md).
- GUI/legacy: [cli_dispatcher/README.md](cli_dispatcher/README.md). Снимок: [HANDOFF_CURRENT.md](HANDOFF_CURRENT.md) — не второй план.
- Старые реализации CDP Bridge сохранены для справки. Рабочая React R2 — именно основная папка выше.

## 🎯 Цель

Один GPT в Chrome руководит; Cursor Auto реально правит выбранный проект (edit/default agent, model auto); мост собирает context/tests/diff и возвращает GPT. Без копирования руками, без платного API / force / yolo / push / merge. Одно разрешение на задачу покрывает безопасный план в рабочей копии; крупное изменение или расширение снова требует решения. Один проект/pin, ≤60 мин / ≤6 executor. Startup DISARMED; preview не разрешает отправку.

## ✅ Что есть сейчас

- Legacy: Чат / Задачи (Queue + Safe-task) / Настройки; Chrome connect flow; ACK virtualized + floor **0.35s** в `chrome_adapter` (проверено: 14 passed, 1 native skipped).
- Docs IDEA-020: `docs/TZ.md` + parts 01–03 под `project_loop` (core и UI реализованы; живой цикл не подтверждён).
- Pending/uncertain не auto-clear; `проверка-2` не трогать. Live Send этой сессией не гонять без отдельного «да».

## Статусы подключения — 2026-11-03

- 🐛 UI «GPT: блокировка» шла из `readiness=blocked` (uncertain journal / ARM), хотя CDP+pin были живы и TXT уже уходил. `gpt_status` теперь только connection/CDP/pin; journal остаётся в readiness_blockers / modeBadge.
- ✅ Кнопка «Подключить GPT» только если подключение реально нужно; при connected — текст «GPT подключён», без лишней кнопки.
- 🔎 Полностью скрытый Chrome (без окна/taskbar): CDP нет `hidden`, `--headless` ломает composer/TXT, OS-hide ранее прятал upload-row. Остаётся проверенный `--no-startup-window` + minimized / no-focus.
- ✅ Cursor Agent CLI (`agent`/`cursor-agent`) отвечает `--version` без окна редактора; UI: доступен / работает / требуется внимание / не найден.
- 🚫 Hello не запускали; journal/uncertain не снимали; push/merge нет.

## 🟡 Очередь

| Stage | Суть | Статус |
|-------|------|--------|
| **0** | ACK floor verify + TZ/docs/MAP | ✅ `170fafd`: 14 passed / 1 native skipped |
| **1** | Context pack, JSON protocol, Cursor Auto executor, persist/core cycle | ✅ `00e2809`: 36 offline tests; защищённый WIP неизменён |
| **2** | UI «Проектная задача» + offline acceptance | ✅ 86 offline passed / 5 skipped; 49 native passed на отдельном desktop; full fake cycle, preview/Stop/restart/legacy |
| **Live** | Новые live Chrome sends | 🟡 попытка `79fa370d` остановлена на insert (budget=2s / ~70k); цикл НЕ пройден |
| **CDP timeout** | Передача timeout в evaluate + cancel pending + insert ≤8s | ✅ `296179e` offline; live не перепроверялся |
| **Sidebar discover** | Список /c/ из боковой панели → выбор в GUI → open только выбранного | ✅ реальный read-only UI: список → выбор → подключение; точный ID совпал |
| **UX Project return** | Connect Chrome из «Проектной задачи» не сбрасывает сценарий в Single/Queue | ✅ snapshot/restore; abort/reconnect/tab hops; без Live Send |
| **UX Мои проекты** | Главный экран: каталог проектов, ход работы, история, логи отдельно | 🟡 Tk path; catalog+stages+history ops; native/offline green; Settings/React не трогали |
| **R1 React Desktop** | Offline fixture: DesktopService + React shell + Stop/consent/stages | ✅ checkpoint `c42796b` + launcher AUMID `fd9530b` |
| **R2 React wiring** | Real Chrome/Cursor via same runner; default DISARMED + readiness | ✅ один контролируемый background TXT UI E2E PASS; default DISARMED; новый live требует разрешения |
| **R3 user projects** | Local project → disposable sandbox copy; hello сохранён | 🟡 UI smoke ✅; Live copy cycle: GPT execute + host PASS (ACK uncertain) |
| **R4** | Live E2E на реальном проекте | ⬜ полный auto ACK/complete ещё не зелёный |
| **TXT Step 2** | Большой контекст → TXT attach; короткий composer; ACK с вложением | ✅ **background UI E2E PASS**, обе TXT uploads/ACK ok, Cursor Auto1, host PASS, GPT complete |
| **Chrome teardown** | Close Bridge → stop only owned CDP Chrome (PID/port/profile) | ✅ offline (`d6ab698`+); attach/foreign не трогаем |
| **Supervisor loop** | Baseline vs new checks; rematerialize dirty copy; ≤3 fixes; final_report | ✅ offline green; SubRipper live условно + Live Send permission |
| **Manual uncertain retire** | UI «чат проверен» → chrome_checked без resend/delivery claim | ✅ offline + React test; Live Send не проверялся |

## Продуктовый сценарий проектов — 2026-11-02

- Обычный R3 старт больше не выбирает hello. Демо и его история сохранены отдельно readonly; backend блокирует select/prepare/add_task для hello в product mode. Без выбранного проекта — нет поля рабочей задачи и disabled «Новая задача». Тестовый fixture path сохранён для legacy tests.
- Исправлен реальный constructor bug: add_extra при регистрации каждого проекта менял selected на последний. Теперь registration select=False, выбранный ранее рабочий проект сохраняется даже при нескольких копиях. Черновики/task identity привязаны к абсолютному пути проекта; backend отвергает неправильный selected project или чужой draft. Новый task editor чистый; текст сохраняется draft перед switch/new/preview. Чистый begin_task не продолжает старую задачу. Несохранённые keystrokes при аварийном закрытии не объявлять сохранёнными.
- Подключение существующей папки: folder chooser или путь → отдельная копия. Git copy=commit, не WIP; original dirty предупреждение явно показано. Profile README/MAP/AGENTS/config/stack; untracked AGENTS/CLAUDE/Cursor rules безопасно перенесены и защищены как WIP. Cursor history не обещается: новая сессия на задачу, resume только внутри неё. Original не меняется.
- Убрана случайная обрезка scope/context по первым24 файлам. Новый preview в project copy имеет scope '.', secret/runtime exclusions/char budget сохранены, реальный approved plan сужает files. Root instructions приоритетны. Старые рабочие копии получают новый scope только при новом prepare/consent, старые records не переписываются.
- Новые host checks не являются no-op: существующие scripts/pytest/npm test или честная static Python/JSON проверка; статический PASS не означает проверку поведения. Legacy no-op сохранён на диске, но больше не используется при подготовке normal R3 задачи. Original code/checks не правятся.
- При ручном входе доступна явная кнопка «Открыть GPT для входа»: только verified dedicated profile, без Send/ARM, автоматический startup остаётся background. Ошибки пользовательских действий больше не исчезают через один healthy poll.
- Native title «Bridge — проекты и задачи», header Main, компактные status, спокойные цвета/контраст, крупное название проекта в preview. Команды/pin/codes/full agents output/timeline убраны в details; краткий итог отдельно (что/проверки/проблемы/где). Scoped permission/первый план/auto minor/Stop/journal/pin/uncertain без ослабления; Chrome connection part07 не переделывался.
- Архив/restore проектов и задач реализованы в прежнем хранилище; records/folders сохранены. Task deletion только запись, project-record deletion отложено (архив уже убирает из active list). Файлового удаления нет.
- Проверки: 135 backend regression passed; отдельно 13 catalog/context и 34 targeted login/consent/workflow passed (наборы пересекаются); 33 React tests + build PASS. Real WebView2 DOM smoke с fake transport/new Git fixture PASS: project registration → clean draft → exact preview/instructions → GPT plan(fake1) → Stop(Cursor0) → task/project archive → restore → restart. Evidence `work/user-projects-ui-a73d4883/result.json`, source_unchanged=true, restart_preserved=true. Real sends0, ARMfalse. Первые smoke выявили ожидание раскрытия архива в test driver и затем настоящую гонку поздней очистки new-task editor. Driver waits и UI race исправлены; добавлен regression, промежуточные артефакты сохранены. При teardown одного smoke logged disposed WebView from late JS poll; активный сценарий и reopen успешны. Физические клики/снимок/новый live E2E не заявляются.
- Следующий шаг: обычный restart основного Bridge и пользовательская визуальная приёмка нового сценария. Любой будущий Live — только явное согласие, старый hello/uncertain не повторять. Без push/merge. Контракт [part08](docs/parts/08-user-project-workflow.md), факты [report](docs/reports/2026-11-02-user-project-workflow.md).

## Устранение путаницы версий и сворачивание — 2026-11-02

- Повторный screenshot снова соответствовал старому R2; actual PID8600 — sandbox `DS/_ai_sandboxes/.../bridge-react-r2-fix`. Main и старый R2 использовали одинаковый AUMID `Yan.DS.BridgeReactR2Hello`, что смешивало taskbar-группу и relaunch. Main теперь `Yan.DS.BridgeMain`, отображаемое имя «Bridge — основной», в header **«Bridge · основной»**. Desktop Bridge.lnk сохранён с текущим target и обновлённой AppUserModel_ID; readback `GetValue()` подтвердил новый ID. Бэкап .lnk — `work/shortcut-main-identity-1793610471536302300/Bridge.lnk`. Старую копию/процесс/ярлыки не удаляли.
- По явной просьбе теперь startup/reconnect сворачивает существующий **проверенный** Bridge Chrome после проверки ownership; ранее сохранял положение existing window. Чужой Chrome не сворачивается. Запрет foreground/activation сохранён, при ошибке minimize не показывается connected. Новая вкладка в пустом endpoint тоже minimized. Это заменяет прежнюю политику сохранения окон только для dedicated Bridge-profile; общего фонового watchdog нет.
- Реальный RO reconnect: Chrome before=minimized/after=minimized, GPT authorized/draft0/5 replies, sends0, ARMfalse. Evidence `work/chrome-reconnect-background-20261102/result.json`. Перевод visible→minimized проверен только offline; живое окно уже было свёрнуто, обратного утверждения нет.
- 30 offline bootstrap/launcher/permissions passed; затем 6 launcher passed с новым noncollision case (наборы пересекаются); 25 React + build. Native WebView DOM smoke с fake transport PASS, проверена надпись «Bridge · основной» и работа consent/Stop/другой блокировки; `work/launch-consent-ui-7bb7038d/result.json`. Real sends0. Старое окно main-данных не закрывали автоматически.
- Задача из screenshot про YouTube Translator назначена hello — неправильная цель. Для неё выбрать/добавить disposable-копию `C:/Dev/DS/YouTube_Translator`, не менять hello и не отправлять этот preview. Следующее действие: закрыть старое окно, открыть Desktop Bridge и убедиться в header «Bridge · основной», затем выбрать нужный проект. Ни старый hello, ни YouTube-задачу не запускали. Без push/merge.

## UI разрешения запуска — 2026-11-02

- Главная причина воспроизведения старого DISARMED-тупика: реальный процесс PID15696 запущен из `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/bridge-react-r2-fix/launch_react_r2.py`, где React по-прежнему вызывает только legacy confirm_start. Desktop `Bridge.lnk` указывает правильно на основной root, но прежний launcher подхватывал любое окно с таким же title, без проверки checkout.
- В основной версии существующее task-scoped разрешение не переписано и global ARM не добавлен. Preview показывает «Разрешить и запустить»; это разрешает отправку конкретной подготовленной задачи и запуск подготовки GPT-плана в том же service process. План изменений согласуется отдельно существующей кнопкой; нового дополнительного подтверждения отправки нет. Stop/finally/restart отзывают grant; journal/pin/uncertain/scope без изменений.
- Launcher признаёт только окно процесса с точным абсолютным путём текущего launch_react_r2.py; поддерживает новый title «Bridge R2 — проекты и задачи». Старую копию не активирует. Если данные заняты старой копией — предлагает закрыть только старое окно, без удаления данных/автоматической остановки пользователя.
- **Настоящий React/WebView2 smoke PASS**: DOM-кнопки prepare → «Разрешить и запустить» → отображение плана → Stop → новый preview с дополнительной блокировкой. DISARMED сам по себе не отключает кнопку; uncertain-блокировка отключает и показывает журнал. Подставной transport, production service/guards; real model sends0, Cursor0, process ARMfalse, grant после Stop null. Это не live E2E и не проверка физической мышью/снимком экрана. Evidence `work/launch-consent-ui-c605d843/result.json`.
- Проверки: 40 backend/launcher tests + после отдельного launcher regression 5 launcher tests (наборы пересекаются); 25 React tests + production build PASS. Старый hello/личные проекты/Chrome не запускали/не меняли. Без push/merge.
- Чтобы увидеть новый интерфейс: закрыть только старое окно Bridge и открыть Desktop **Bridge**. Открытый старый экземпляр намеренно не перезапускали. Техника/приёмка: [отчёт](docs/reports/2026-11-02-ui-live-permission.md).

## Текущий слой — разрешение задачи и холодное подключение

- Новый штатный React путь: «Подготовить контекст» (0 sends) → «Разрешить GPT составить план» (только GPT) → показать краткий план/файлы/проверку/проект → «Одобрить план и запустить» (Cursor Auto). Process ARM не включается; in-memory разрешение привязано к preview/project/pin/check/путям, отзывается при Stop/завершении/истечении. Рестарт не возобновляет цикл.
- Невалидный план, чужой путь/WIP, недостаток readiness и uncertain блокируют исполнение. Первая инструкция всегда ждёт человека; небольшая доработка внутри одобренных файлов автоматическая; large/requires_approval/новые файлы требуют нового решения. Это не OS sandbox: исполнитель по-прежнему ограничен disposable-копией, итоговый scope проверяется host.
- Устранён сброс выбранной копии на hello при рестарте. При смене проекта текст задачи берётся из его binding; выполненный hello не запускается новым сценарием. UI показывает конкретные причины блокировки и действие, без просьбы вводить технический ARM.
- GUI startup запускает single-flight read-only bootstrap отдельного `.chrome-bridge`; `--dry-ui` ничего не запускает. При чужом профиле на :9222 — отказ, его вкладки не читаются/не меняются. Существующие Bridge Chrome окна не активируются/не сворачиваются.
- **Реальный cold bootstrap PASS:** :9222 изначально закрыт → Chrome156 нужного профиля → точный авторизованный pin, пустой composer; Chrome minimized. **755 foreground samples / один HWND**, sends0. Warm postflight: профиль подтверждён, 5 ответов прочитаны, ARM=false. Это проверка production bootstrap, а не ручная приёмка всего нового UI. Evidence `work/cold-start-final-readonly-20261101/{result,postflight}.json`.
- Обычный `--start-minimized` действительно кратко забирал фокус; заменён в startup на `--no-startup-window`, затем CDP `Target.createTarget(background=true,focus=false,newWindow=true,windowState=minimized)`. Неподдерживаемый протокол — отказ без foreground fallback. Login требует ручного входа, не автоматической активации окна.
- **Снимки:** Cursor IDE Browser документирует screenshot веб-страниц. Текущий Bridge вызывает Cursor CLI, отдельный браузерный screenshot-tool в нём не подтверждён. Windows desktop computer-use этим не доказан; официально self-hosted computer-use описан для macOS/Linux. Реальная попытка CDP снимка собственной data-страницы в minimized Chrome дала timeout20s; игры/рабочий стол не снимали. Для гарантированной визуальной проверки нужен отдельный изолированный browser-renderer либо механизм захвата конкретного Windows-окна; пока не внедрён.
- Новый workflow не гоняли live: в этом слое **никаких GPT/Cursor отправок**. Предыдущий TXT UI PASS ниже не считается проверкой нового consent. Offline: 38 bootstrap/permissions/R3, 24 React + build; отдельные legacy regression результаты — в отчёте слоя.
- Техника: [part07](docs/parts/07-task-consent-and-background-start.md). Факты и ограничения: [отчёт](docs/reports/2026-11-01-task-consent-cold-start.md). Без push/merge. Следующий шаг: ручной smoke нового экрана без отправок; новый Live — только по явному разрешению.

## Фоновый путь — полный UI E2E PASS

- Причина блокировки была в backend, не в новом действии пользователя: `ensure_upload_from_computer_trigger` искусственно требовал native visible, восстанавливал окно и вызывал Page.bringToFront. UI корректно показывал отказ backend. Этот gate и команды foreground/window restore удалены.
- `background_page` scoped/reentrant CDP focus-emulation поддерживает активность **renderer**, не Windows-фокус: readiness/connection, полный send→attach→ACK и коррелированное чтение ответа. Reset в finally, включая Stop/uncertain. Native/tab activation fallback отсутствует. Pin/Stop/journal/один submit без изменений. При необходимости новая pin-вкладка создаётся `Target.createTarget(background=true)`, не foreground PUT /json/new.
- В существующем статусе подключения добавлена одна подсказка: «Подключение фоновое — Chrome открывать не нужно». Другого шага активации в UI нет; браузер должен быть запущен/авторизован, pin выбран. Preview/ARM остаются отдельными safeguards.
- По текущему новому разрешению **один** свежий disposable UI цикл: task **b8f0fdf4-8904-4811-81d6-71c7c3629a90**, complete, Cursor **Auto1**, scope_valid=true, host exit0/skipped=false/**TXT_UI_CHECK_OK**, GPT complete. Обе новые coordinator операции outcome=ok; обе uploads READY с inputHits=[]; target bytes отдельно прочитаны и сверены. Не запускать этот тест/старый hello повторно.
- Реальный production React bundle в настоящем WebView2: DOM-кнопки start→preview→confirm, затем UI «Работа завершена». Само тестовое окно создано minimized/focus=false, OS mouse/keyboard не использовались. Native Chrome **minimized до и после**, bounds/windowId неизменны; forbidden activation calls=[] (runtime audit), foreground sample HWND один и тот же весь цикл.
- ARM выключен finally. Old hello, seed files, main history и прежние sessions неизменны. Все старые uncertain сохранены. Evidence: `work/txt-ui-background-e2e-20261101/result.json`, sandbox/state, артефакт task; SHA256 результата 915bd8883f47bb6e91147437a7f531b6b5124dd58450c882a7c891d401f16dc1.
- Проверки: **125 offline passed /1 skipped /2 CDP-fixture deselected**, отдельно **40 connection/background tests passed** (наборы пересекаются); **18 React tests + build passed**. Stale fakes обновлены только под уже существующий attachment keyword. Нативный screenshot/физические клики не заявлять. Старое основное окно автоматически не переоткрывали, чтобы не трогать фокус; новый код подхватится при обычном перезапуске Bridge. Без push/merge.
- Финальное сохранение concurrency: context входит после исходного nonblocking send-lock (base default nullcontext, Dispatcher background). Вторая одновременная отправка сразу отклоняется, не ждёт background-lock. После этой перестановки **89 offline passed /1 skipped**; новый live не повторяли, обычная последовательность send/ACK та же.
- Приёмка только одного synthetic disposable, не всех пользовательских проектов/мультиагентов/длительного soak. Будущая задача требует обычного нового consent; launcher default DISARMED. Очередь дальше отдельно согласовать.
- Подробности: [background E2E](docs/reports/2026-11-01-background-ui-e2e.md).

## TXT readiness — реальный composer после f64efd3

- Доказана причина `composer_scope_missing`: реальный editor — `<div class=ProseMirror contenteditable=true role=textbox>` **без id/testid**. Ancestry read сохранён в `work/txt-readiness-dom-20261101.json`. Теперь селектор соответствует semantic textbox send adapter, видимые editor должны быть уникальны.
- Реальный выбранный TXT `bridge_context_op_e1be90f5bb62.txt` оказался загружен, хотя React очистил `input.files`. Состояние считывается по **реальной composer-attachment карточке**, точному имени, отсутствию progress/error и двум settled samples, не по одному FileList/тексту. Структура карточки и READY сохранены.
- Найдены две stale synthetic карточки v2/v3. Новый probe правильно отказал `unexpected_attachments`; после удаления только старой v2 (CDP mouseMoved→press→release) оставшийся v3 дал cardCount=1, READY=true, inputHits=[]/fileOk=false. Proof: `work/txt-single-card-proof-20261101.json`. Для нового E2E удалена только эта собственная v3 карточка из draft; файлы/сообщения/journals не удалялись, SHA journals неизменён. Composer затем пуст, cards=0.
- Защита от ложного PASS: упоминание имени/старая история не считаются карточкой, лишние файлы и upload-error блокируют без polling retry, spinner/progress блокируют готовность. Никакой архитектуры/UI/journal rewrite; CDP mouse path добавлен hover/mouseMoved для hover-only controls.
- По новому текущему разрешению выполнен один новый v4 UI start→preview→confirm с отдельной пустой sessions и новой песочницей. Task **28cda3cf-8136-40c8-84f8-ac2968ad306c**: **FAIL до upload/insert/Send** — `attachment target remains hidden after Page.bringToFront`. Cursor=0, файла результата нет. ARM=false; old hello/seeds/main history/sessions unchanged. Повторных отправок нет.
- Новый отдельный блокер полного E2E — активация Chrome из настоящего UI. Readiness реального disposable TXT доказан отдельно; не выдавать это за полный E2E. Evidence v4: `work/txt-ui-e2e-20261101-v4/result.json`. Подробности: [readiness report](docs/reports/2026-11-01-txt-readiness-cdp.md).
- Проверки финального readiness: **43 offline passed, 2 CDP-fixture deselected**; actual existing TXT stable proof выше. Diff-check чистый.

## TXT — меню и настоящая UI-приёмка после 39d300c

### Новый owner-approved v3 (после явного «да да давай»)

- Реальный React/WebView start→preview→confirm выполнен один раз. Read-only preflight сначала отказал до attempt/ARM; после активации выделенного Chrome preflight прошёл, затем начался разрешённый v3.
- Task **4a8ae6a5-e483-4bed-86c4-bf02166c8b12**, op **055947d1-35ab-4751-9d06-b18b29321329**: **UNCERTAIN на `upload_ready`**, Runtime.evaluate timeout3.02s. Меню/chooser/setFileInputFiles пройдены, завершение upload не подтверждено, insert/Send и Cursor не начались. ARM=false finally, seed/old hello/main history/sessions unchanged. **После uncertain никаких повторов**.
- Важное уточнение: прежние 3s ошибки v2 нельзя доказанно относить к visibility — у attachment probe тоже timeout3s. Новые phase breadcrumbs впервые однозначно локализовали именно v3 в upload_ready. Причина самого CDP timeout пока не доказана.
- RO postflight v3: composerChars0, затем attachment probe вернул `composer_scope_missing`. Исправлена недоработка проверки: теперь она поддерживает тот же современный `ComposerLayoutRoot-*` без form, что send adapter. Regression modern/no-form passed; живой прогон после этой правки не выполнялся. Это доказанное несоответствие кода, не доказанная единственная причина timeout.
- Проверки после scope-правки: **31 offline passed** (upload-ready, ACK, Chrome provider); diff-check чистый.
- Evidence: `work/txt-ui-e2e-20261101-v3/{result,postflight}.json` и sandbox/state. Новое правило/разрешение не требуется для offline; новый live — только по отдельному согласованию, старые single-shot не запускать.

### Продолжение после повторного запроса

- Актуальный код `3724067` проверен, готовое меню не переписывалось. Menu-only smoke из реального WebView теперь дополнительно использовал настоящий `DispatcherChatGPTAdapter` и baseline pin/Stop guard: PASS. Прежний 3s timeout **не воспроизведён**, его причина по-прежнему не доказана. CDP timings без payload: `work/txt-menu-guarded-smoke/cdp-timing.log`, результат рядом.
- Добавлены диагностические метки `last_phase` (activation_visibility/upload_menu/chooser_event/set_file/upload_ready и т.д.); generic attach-ошибка сохраняет фазу и исходный exception. Бюджеты, journal и no-retry не менялись. Проверки: 32 offline passed (2 CDP fixtures deselected), после нового regression — 13 readiness/phase tests passed.
- Новый single-shot v3 UI driver подготовлен, **не запускался**: auto-review отклонил процесс до старта, поскольку повтор старого задания не засчитан как новое явное согласие после UNCERTAIN. Ни ARM, ни нового проекта/задачи/отправки от v3 не было. Старые uncertain не снимались. Для любого нового live нужен прямой ответ владельца «Да, один новый Live E2E в новой песочнице; старый uncertain не повторять».

- Причина прежнего меню доказана A/B: в minimized/hidden CDP mouse меняет `aria-expanded`, но upload row отсутствует в DOM; после активации без второго клика row появляется. Evidence: `work/txt-menu-ab-labels-20261101.json`. Прежнего Page.bringToFront недостаточно для стабильного запуска из WebView.
- Минимальные правки: восстановление **только окна текущего CDP target**, ожидание visible и двух одинаковых размеров viewport; точный уникальный текст upload item вместо substring-fallback; одинаковые подписи разных DOM-контролов не склеиваются. CDP mouse + intercepted chooser сохранены.
- Ready TXT: только внутри composer, точное имя, готовая карточка без progress/spinner, два последовательных settled probe; input.files сам по себе не PASS, при доступном File.size проверяется размер. Stop/pin/journal/один submit не отключались.
- Menu-only smoke из настоящего WebView с принудительно свёрнутым Bridge Chrome прошёл с trace и затем без trace: restore→visible→точный upload item. Никаких upload/Send в этих smoke. Evidence: `work/txt-menu-webview-smoke/{trace-pass,result}.json`.
- Настоящий React/WebView запуск (production bundle + real provider factory), управление DOM-кнопками, не OS mouse и не прямой вызов confirm_start. Первая попытка `dec06be2-b2dc-4998-a065-bdf89ff8aa0b`: FAIL до upload/Send, hidden после bringToFront, 0 executor. После отдельного menu-only smoke новая песочница/новый payload (старый task не повторялся).
- Финальный UI task **689c1587-114b-4a2d-98ba-b1b80d7a45e6**: **UNCERTAIN**, `CDP Runtime.evaluate response timed out after 3.02s` на activation/visibility probe, до chooser/upload/insert/Send. Cursor=0, target-файл отсутствует; upload-ready не подтверждён. UI показал «Нужно решение». ARM=false finally. **Никаких новых попыток после uncertain**.
- Старый hello, seed-файлы, SHA основной истории и обеих прежних sessions неизменны. Новый uncertain сохранён в отдельном `work/txt-ui-e2e-20261101-v2/sandbox/state/`; не снимать и не перезапускать одноразовые scripts.
- Проверки финального кода: **120 offline passed, 2 CDP-fixture cases deselected**; отдельно ранее 2 настоящих CDP chooser tests на локальном HTML прошли. `git diff --check` чистый. React исходники/архитектура не менялись.
- Следующий единственный блокер: нестабильный CDP Runtime.evaluate при восстановлении Chrome из реального WebView. Причина именно этого timeout пока не доказана; не лечить просто увеличением всех таймаутов. Новая live-попытка — только после отдельного согласия.
- Техника/факты: [TXT UI report](docs/reports/2026-11-01-txt-ui-e2e.md). Push/merge нет; UI/архитектура не переделывались.

## TXT — независимая проверка и новая disposable приёмка

- Проверен существующий `a5fade3`, не переписывался runner: production `ChromeGptProvider` уже автоматически упаковывает prompt ≥2500 символов в TXT, в composer — короткая инструкция. `ProjectLoopRunner` сохраняет исходный digest/pending до вызова provider. Cursor в R2/R3 — **CLI Auto**, порт :9226 для этого пути не требуется.
- Исправлен риск ложного ACK: убрано произвольное includes(instruction); допустим полный нормализованный текст или тот же текст после известного filename/Document-префикса. Добавлены проверки против обёрток/лишних инструкций и другого filename; тест выполняет production JS, а не копию реализации.
- Добавлены guard Stop/pin/пустого composer перед chooser, в ожидании меню и до setFileInputFiles. Intercept отключается в finally. Старые uncertain/pin/journal/submit-latch не снимались.
- Новый единственный live task `242ec5d4-ba0c-4b4a-8c71-7fe2f1d03256` через production DesktopService→ProjectLoopRunner: полный prompt 8638 символов → TXT, инструкция 297 символов; **FAIL до upload/insert/Send**: меню upload-from-computer не появилось. Executor=0, нового результата нет. Нет auto-repeat. ARM выключен finally; защищённые файлы и прежний hello неизменны.
- При ревью координатор убрал прежний Page.bringToFront; неудача произошла с этим изменением, postflight visibility=hidden. Прежняя активация вкладки восстановлена. Это правдоподобная причина сбоя меню, но исправленный вариант заново live не запускался; не объявлять полный PASS. Evidence: `work/txt-runner-acceptance-20261101/{result,postflight,preview}.json` и отдельный sandbox/state.
- Основной ярлык `Bridge.lnk` реально запустил main root: после финального перезапуска PID23792, React→Python handshake seq106; SHA истории задач неизменён. Native клики/визуальная приёмка недоступны. Старый `Bridge R2 — DISARMED.lnk` ведёт в detached старую копию; SHA256 backups обоих ярлыков в `work/shortcut-backup-20261101`. Первый запрос удаления отклонил auto-review. После дополнительной проверки запуска и уточнения актуального разрешения второй прямой запрос одобрен: удалён только устаревший .lnk, на Desktop оставлен Bridge.lnk; резервная копия и все папки сохранены.
- Следующее: отдельно подтверждённая новая live-приёмка с восстановленной активацией вкладки; старый остановленный task и завершённый hello не повторять.

## TXT attach → основной цикл — 2026-11-01

- 🎯 `ChromeGptProvider` при prompt ≥2500 символов: `materialize_prompt_attachment` → короткий instruction в composer + TXT через CDP file chooser.
- 📁 `bridge/adapters/chatgpt_file_attach.py` (production); experiment re-export сохранён. ACK: `stripAttachChrome` / `ackTextMatches` в `chatgpt_send_js.py` — не требовать тело файла в DOM.
- ✅ Live channel Step 1: `op_a7c68030b740` (TXT→GPT JSON ok, adapter ACK тогда uncertain).
- ✅ Live prod Step 2: `ChromeGptProvider` → attach → send → ACK **ok** → reply JSON с op/marker (`work/exp_txt_attach/live_prod_ack_smoke.json`).
- 🐛 Plus-меню ChatGPT: строка «Добавить фото и файлы / Загрузить с компьютера» выше плюса; poll+retry+Escape; не путать с apps/plugins.
- 🚫 ProjectLoopRunner / journal / pin / Stop / no-retry-on-uncertain — без переделки. Push/merge нет.
- ⬜ Обычный UI-запуск: один disposable E2E через runner с **Cursor CLI Auto**, приёмка в окне DISARMED→ARM как раньше. Состояние :9226 относится к отдельному эксперименту и не блокирует этот CLI workflow.

## R3 React — disposable local projects — 2026-11-01

- 🎯 Тот же `DesktopService` / `ProjectLoopRunner`; `desktop_r3.materialize_disposable_copy` + `add_local_project`.
- 🚫 Оригинал не пишется; Live Send DISARMED; hello R2 сохранён; UI «Добавить копию» только при `can_add_projects`.
- 👀 Snapshot: `gpt_status` / `cursor_status` / `can_add_projects` / per-project `test_cmd`+`allowed_paths` / `source_origin`.
- ✅ Offline + live UI smoke 2026-11-01: add→prepare→preview→Отмена; origin SHA неизменен; copy+hello в `projects.json` после рестарта; hello complete history в store. CDP/Cursor RO: cdp_ok, pin authorized draft=0, cursor available. Confirm DISARMED.
- 🔧 Фикс: `persist_projects_index` / `attach_sandbox_projects` — копии переживают рестарт.
- ✅ Live 2026-11-01 (owner ды=да): slim allowlist (без auto-MAP вне scope); insert ок; GPT `execute` получен; ACK `new_turn_text_or_id_mismatch` → UNCERTAIN (digest blocked). Правки статусов GPT/Cursor + `<details>` применены на копии и портированы в origin; host `npm test` 18 passed. Hello не трогали.
- ⬜ Полный auto complete через ACK на длинных user-turn; hello complete не перезапускать.
- Tech: [docs/parts/06-react-desktop-r3.md](docs/parts/06-react-desktop-r3.md).

## Консолидация — 2026-11-01

- Main root переведён через Git с `841ba48` на ветку React R2 `codex/bridge-react-r1`, опубликованная кодовая база `4d9f9fb`. Merge/push не выполнялись; исходники вручную не переносились. Все 13 worktree сохранены, WIP старых worktree не изменён.
- Backup: `C:/Dev/DS/_backups/ChatGPT_Cursor_Bridge/consolidation-20261101-034028`. Проверены SHA256 копий main root, прежней R2-копии, ~/.cli_chat_dispatcher, hello runtime и актуального Chrome профиля; all-refs.bundle проверен, WIP patches/untracked/ярлыки сохранены. Rollback ref: `backup/pre-consolidation-20261101-034028`.
- Основной Chrome профиль теперь `.chrome-bridge/` внутри main root, копия актуального ai-cli profile; прежний main профиль не удалён — сохранён в backup/original-primary-chrome-profile. Старый ai-cli профиль также оставлен.
- Runtime намеренно не переносился: `%TEMP%/Bridge-React-R2-hello` (state/history/hello), legacy `%USERPROFILE%/.cli_chat_dispatcher`. Существующие абсолютные пути и настройки сохранены; runtime полностью резервирован. Не чистить TEMP до отдельного согласованного переноса runtime.
- Основной ярлык **Bridge.lnk** → main `launch_react_r2.py` через Python3.12 pythonw без консоли. Прежние ярлыки не удалены и сохранены в backup/shortcuts.
- Проверено из main: production backend, real mode/DISARMED, отказ confirm до provider, Stop отмены preview; task-history bytes неизменны, прежний журнал сохранён префиксом, 1 successful hello complete и точные bytes файла. Новый E2E/ARM/Send не выполнялись. 15 React tests и build прошли.
- `.chrome-bridge` :9222 отвечает, exact test /c/ авторизован, draft=0, читаются 5 ответов, Cursor CLI найден. Источник frontend/backend — основной root.
- Новый ярлык реально запустил основной root: PID14388, native заголовок DISARMED и startup handshake seq76 «Интерфейс готов». Виден один процесс R2. Старые ярлыки/WIP/legacy guards и байты hello task history повторно сверены с backup.
- Старые worktree/ярлыки не удалять до пользовательской приёмки окна. Native UI tools отсутствуют: Stop проверен backend+React regression, не кликом в реальном окне. Для будущей очистки сначала проверить WIP/backup и перенести TEMP runtime отдельно; это не часть текущего этапа.

## Окно сразу с готовым интерфейсом — 2026-11-01

- R2 запускает WebView скрытым (R1 default прежний). После первого успешного snapshot React подтверждает уже смонтированный экран через ui_ready; host показывает окно один раз. Это только показ окна, не ARM/подтверждение задачи.
- Повторный desktop launch не раскрывает скрытое окно преждевременно. При отсутствии готовности 30s — закрытие скрытого окна и обычная ошибка launcher, не вечный фоновый процесс.
- Проверки: 30 Python (launcher/service) + 15 React passed, build passed. Настоящий запуск подтвердил callback ui-startup «Интерфейс готов», seq72, и видимое native окно PID17848 с заголовком DISARMED. Это подтверждение handshake/показа, не screenshot/проверка всех кнопок.
- Live Send/ARM/новых задач/браузеров не касались. Данные и текущие ярлыки сохранены.

## Ложная ошибка первого открытия — 2026-11-01

- Пользователь уточнил: сообщение «Python bridge недоступен» исчезало через несколько секунд. Причина по коду: React до pywebviewready немедленно трактовал ещё не внедрённый API как ошибку.
- Начальное ожидание теперь нормальное до готовности API, штатное событие pywebviewready сразу будит первый read-only запрос; готовые проекты отображаются после snapshot, без ожидания журнала/истории. Потеря ранее доступного backend по-прежнему снимает READY; отсутствие API >10s даёт реальную ошибку, не бесконечное скрытие сбоя.
- 14 React tests passed + build passed: поздняя API-инъекция без ложного alert, независимость первого экрана от медленных логов, loss-of-backend/Stop/copy/drafts regressions. Native визуальный результат не проверен (UI tools отсутствуют). Без новых sends/ARM/циклов.

## Добавление задач и компактная история — 2026-11-01

- «+ Новая задача» очищает редактор; «Добавить задачу» сохраняет отдельный persistent draft без provider calls. Черновики переживают restart; отдельная «Подготовить запуск» использует прежний preview/confirm/ARM gate. При фактическом старте draft заменяется записью run, не дублируя историю.
- История: короткое название из первой фразы (≤72 символов), максимум две строки; полный промпт внутри/в tooltip. Старый hello отображается как «Проверка связки GPT → Cursor» без миграции данных.
- «Удалить задачу» с подтверждением удаляет только запись истории, не файлы проекта. Active/leased/nonterminal задачи защищены и backend, и UI. Сохраняется существующий sandbox scope; добавление рабочих проектов этим слоем не разрешалось.
- 49 Python (service/R2) + 12 React tests passed, build passed. Только offline fake providers; никаких новых Live Send/ARM/циклов. Native UI и настоящий clipboard visual smoke не подтверждены, UI tools недоступны.

## Копирование и первая загрузка — 2026-11-01

- «Скопировать отчёт»: выбранная задача (или последняя текущего проекта), цель/статус/проверки/итог/Cursor/diff + её журнал с provider events без task_id. «Логи → Скопировать все логи»: весь сохранённый журнал, без UI-лимитов 200/2000. Clipboard API с fallback и явным успехом/ошибкой; ничего не отправляет.
- Задержка startup: SyncCdp.close останавливал loop раньше завершения concurrent Future. Offline baseline 5.014s → после исправления 0.0003s на том же noop; stop loop перенесён после ожидания Future. Send/ACK guards/budgets не менялись. Стартовая надпись стала «Запускаю Bridge…».
- Проверки: 41 Python (CDP timeout/cancel/close + desktop service/export) и 10 React passed; build passed. Clipboard/визуальная скорость native UI не проверены, UI tools недоступны. Изменение загрузится после переоткрытия R2.

## Подготовка задачи без консольных вспышек — 2026-11-01

- При «Начать работу» запускались фоновые git rev-parse/status/ls-files/diff без Windows CREATE_NO_WINDOW. Все четыре вызова project_context.py теперь скрыты; команды, stdout/error и условия безопасности сохранены.
- 33 existing project_loop offline tests passed. Реальные отправки/ARM/новые циклы не выполнялись. Нужен перезапуск открытого R2 для загрузки изменения; визуальный результат в текущем наборе UI tools не проверен.
- Скриншот пользователя/лог подтверждают повторный preview уже завершённого hello, не новую поломку: completed task в истории, hello_dispatcher.txt теперь защищён как существующий WIP, DISARMED блокирует новую отправку. Не советовать повторно запускать этот hello.

## Первый настоящий backend hello E2E — PASS, 2026-11-01

- Владелец явно разрешил один живой hello E2E. Через production DesktopService → ProjectLoopRunner (НЕ визуальный UI click): выбран тот же hello_17c6cdf3, та же GPT /c/ сессия, утверждённый pythonw check_result.py. Настроены hard limits 600s/2 executor, provider ≤240s. Старый DISARMED R2 закрыт штатно для instance lock.
- Task **2f7a5894-f5a0-4651-a418-da9cea6f0af1**: complete, **1 настоящий Cursor Auto executor**, scope_valid=true, last_checks_passed=true. Оба новых Chrome turns outcome=ok. GPT дал execute и после host report подтвердил complete. Старые uncertain не повторялись и не снимались.
- Создан только hello_dispatcher.txt: точные bytes GPT_CURSOR_BRIDGE_OK, без BOM/newline. Host check: exit=0, skipped=False, stdout HELLO_DISPATCHER_CHECK_OK. Координатор отдельно прочитал bytes; README/check_result неизменны по scope gate.
- ARM был только в процессе одобренного запуска и выключен finally; R2 снова запущен safe launcher (DISARMED). Ни push/merge, ни автоматического нового цикла.
- Runtime evidence: C:/Dev/DS/ChatGPT_Cursor_Bridge/work/r2-live-20261031-235927-4de5dfb9/result.json; текущий указатель work/r2_current_live.json. Sandbox теперь содержит результат — не запускать в ней hello повторно и не удалять файл ради зелёного preflight.
- Ограничение: полная цепочка реальная, но подтверждение запуска выполнялось через backend, поскольку UI tools отсутствуют. Не объявлять автоматический запуск кнопками/native UI/Stop под нагрузкой принятым. Следующий продуктовый шаг отдельно согласовать, никаких новых sends автоматически.

## R2 desktop launcher UX — 2026-10-31

- Desktop «Bridge R2 — DISARMED» теперь напрямую вызывает Python3.12 pythonw + launch_react_r2.py: без cmd-консоли. Другие ярлыки не менялись.
- Повторное нажатие для default R2 восстанавливает/поднимает уже открытое окно R2 вместо создания второго backend. Гонка открытия/lock — информационная подсказка, не сообщение о падении. Остальные ошибки сохраняются.
- 3 launcher regression tests passed (mock Win32/focus, no providers). Shortcut target прочитан после сохранения. Фактический foreground/визуальный результат не подтверждены: UI tools недоступны. Отдельный splash загрузки не добавляли.
- ARM/Send/цикл/браузеры не затрагивались. Следующий шаг — нажать тот же desktop ярлык и проверить появление R2.

## R2 window restart — 2026-10-31

- По явной просьбе владельца закрыт только прежний R2 PID12968 штатным taskkill без /F; Bridge Chrome/основной Chrome не закрывались.
- Реальный запуск через .cmd выявил выбор Python3.13 (нет pywebview). Минимальная правка: py -3.12. Проверены import webview и повторный запуск через .cmd.
- Новый процесс Python3.12 PID13412, native MainWindowTitle: Bridge R2 — disposable hello (Live Send DISARMED). Это подтверждение процесса/заголовка, НЕ визуальной проверки содержимого.
- CDP :9222, нужный авторизованный /c/, пустой draft, 5 ответов и Cursor CLI доступны. Shared uncertain hashes сохранены. Никаких ARM/Send/циклов.
- **NO-GO полной UI-приёмки:** инструмент UI по-прежнему недоступен; экран подключения, disabled launch и Stop в настоящем окне вручную не подтверждены, скриншот не получен. Следующий шаг: read-only ручной smoke R2 (без запуска цикла).

## R2 final read-only preflight — 2026-10-31

- Chrome CDP :9222 реальный, отдельный существующий Bridge profile. Точный /c/6ad9065a-8d94-83ed-82dd-f713b472d8df (Dispatcher setup readiness), авторизация/видимый composer подтверждены DOM; прочитаны 5 ответов. После ручной очистки владельцем draft_chars=0.
- Исправлен false GO: общий Python readiness/preflight читает только закреплённую вкладку; непустой draft → composer_not_empty; отсутствующий/нечитаемый composer, login/wrong pin/guest/ошибка чтения → NO-GO. Новые blockers учитываются и в CLI, и перед real provider actions. Draft/тексты не возвращаются в диагностику.
- **78 Python tests passed + 8 React tests passed; build passed.** Отдельно уточнённый isolation-тест legacy guard прошёл. Новые кейсы: draft/guest/wrong-pin/missing composer, preflight NO-GO, Chrome connected/DISARMED/Stop в jsdom (это НЕ native smoke).
- Реальный обновлённый preflight: infra go=true, live_send_armed=false, chat authorized=true, draft_chars=0, assistants=5. Блокировки shared sessions неизменны (SHA256 0D278123D00B70637E78A736B74A2AD80430542F0A8604712F502A8330DEB9B4).
- **Общий E2E NO-GO пока не закрыта визуальная проверка обновлённого R2.** Инструмент native UI недоступен в текущей сессии. Старое окно уже запущено; обновлённый dist собран, но окно/процесс требуют переоткрытия. Stop проверен offline, не объявлять проверенным в настоящем окне этого этапа.
- Следующий шаг владельца: закрыть и заново открыть R2 для финального read-only UI smoke. Никакого Live Send/ARM/реального цикла/GPT или Cursor вызовов/push/merge не было.

## R2 NO-GO fixes — проверка 2026-10-31

- Закрыты Python DISARMED gates (confirm/factory/каждый provider call), честные React статусы и потеря backend, отдельный безопасный R2 launcher/AUMID, единая hello-песочница preflight/UI.
- Старые pending/uncertain и blocked payload digests из legacy sessions читаются без изменения; isolated R2 uncertain сохраняется. Кеш только для отображения, перед действием — свежая проверка.
- **70 Python + 7 React passed; build passed.** Настоящее окно R2 показало real/DISARMED и правильный hello; native preview-кнопка не принята: пользователь остановил Computer Use Escape. Никаких Live Send/insert/реальных executor в продуктовом цикле.
- **NO-GO Live E2E:** в доступной Windows-среде :9222 connection refused; сначала восстановить доступ к тестовому CDP и закончить read-only preview smoke. Затем отдельное разрешение владельца на Live Send. READY/E2E PASS не объявлять.
- Cursor Auto run 20261031-143940-cd7aecb3 timeout 600s → координатор завершил ревью/регрессии. Историческая причина исчезновения прежнего worktree не доказана; новая рабочая копия восстановлена.

## R2 React — NO-GO / DISARMED (2026-10-31)

- 📍 Worktree: `bridge-react-r2-fix` (не старый codex worktrees path).
- 🎯 Тот же `ProjectLoopRunner` через `DesktopService`; factory в `desktop_r2.py` (sandbox + live-send gate).
- 🚫 Default **DISARMED** (`live_send_auth`); `confirm_start` real отказывает **до** providers/runner; direct factory/send тоже 0 calls. Preview ≠ arm. Нет React RPC arm.
- 📁 Snapshot: `mode` / `readiness` (`disarmed|not_ready|blocked|ready|fixture`) + blockers; RO probe cached; legacy sessions read-only fail-closed.
- 🎨 React: без unconditional «тестовые агенты»/«реальных отправок нет» в real; backend loss снимает stale ready; default goal hello; launch disabled пока disarmed/not ready.
- 🧪 Offline: `test_desktop_r2`+service+project_loop **66 passed**; vitest **6 passed**; `npm run build` ok. **Не** заявлено: real Windows UI / CDP.
- 🟡 Launcher R2: `launch_react_r2.py` + AUMID `Yan.DS.BridgeReactR2Hello` (отдельно от R1). Preflight `--data-dir` = desktop_main (`%TEMP%/Bridge-React-R2-hello`); `go` ≠ `live_authorized`.
- Tech: [docs/parts/05-react-desktop-r2.md](docs/parts/05-react-desktop-r2.md).

## R1 React Desktop — 2026-10-31

- 🎯 DesktopService без tkinter; injected fixture providers; consent/preview в Python; React UI (`desktop_ui/`).
- 🐛 Stop: `ProjectLoopRunner.run()` больше не сбрасывает `_stop` на входе — Stop в зазоре confirm→run не теряется; clear только в `finally` после run.
- Stages: evidence-based `project_stages` (ранний needs_user/stopped ≠ done).
- Тесты: `test_desktop_service.py`, `test_project_loop.py` (+ `test_stop_before_run_entry_is_not_cleared`), vitest `desktop_ui`. Push/merge/Live Send нет.
- Tech part: [docs/parts/04-react-desktop-r1.md](docs/parts/04-react-desktop-r1.md).

## UX: «Мои проекты» — 2026-10-31

- Вкладка Tasks → **Мои проекты**: корневая папка → список проектов (+ «Другой…»), цель, статус GPT/Cursor, подготовка/запуск, ход по реальным фазам, история с rename/delete/reorder (активную нельзя).
- Технический «Чат проекта» убран с основного пути; GPT-чат привязывается к проекту через «Подключить GPT…» и `project_catalog.json`.
- События CLI → кнопка «Логи»; «Как работает этот режим» скрыт на project home. PanedWindow minsize; backend project_loop без ломки.
- Тесты: `test_project_catalog.py`, `test_project_home_ux.py` (+ правки loop UI). Чужой WIP `model_prefs.py` / `_tmp_run_ux_tests.ps1` не трогали. Push/merge нет.

## UX: Chrome connect ↔ «Проектная задача» — 2026-10-30

- Причина: `_apply_chrome_connection` всегда ставил Single; выбор чата уводил на «Чат»; `_apply_mode_from_shell` на Chats → Single/Queue; Chrome UI считал is_chrome только при Single → picker ломался при Project.
- Фикс: `_chrome_return_*` snapshot полей; restore после connect/abort; guard в `_apply_mode_from_shell`; Chrome UI на Chats во время pick/connect при Project; pin в `project_chat_box`. Connect сам ничего не шлёт.
- Тесты: `tests/test_project_chrome_return_ux.py` (7 offline + 2 native). Чужой WIP `model_prefs.py` / `_tmp_run_ux_tests.ps1` не трогали. Push/merge нет.

## Проверка перед live — 2026-10-29

- Пользователь разрешил тест в `Dispatcher setup readiness`; прежняя uncertain-операция отмечена штатным `chrome_checked` после ручной проверки. Исходный digest остаётся запрещён к повтору.
- Preflight нашёл ASCII-only эвристику: русские UTF-8 MAP/ТЗ/HANDOFF ошибочно исключались как binary. Cursor Auto исправил; координатор сохранил отсев управляющих байтов и проверил границу UTF-8.
- Приёмка этого фикса: `python -m pytest tests/test_project_loop.py -q -p no:cacheprovider`. Полный живой цикл пока НЕ подтверждён.

## Живая приёмка 2026-10-29 — остановлена, НЕ пройдена

- Пользователь подтвердил отдельный прогон в `Dispatcher setup readiness` и ручную проверку прежней операции. `chrome_checked` сохранил запрет исходного digest.
- Preflight выявил ASCII-only классификацию: UTF-8 русские MAP/ТЗ/HANDOFF исключались как binary. Исправлено `36198e9`: Cursor Auto + ревью координатора; 32 целевых offline теста прошли. WIP model_prefs.py/helper неизменны.
- Новая попытка task `79fa370d-13ce-43de-8312-7b08faefc66e`: phase=insert, CDP evaluate timeout/drop при budget=2.00s. `needs_user`/`uncertain`, executor_count=0, host checks не запускались. Не считать живой цикл работоспособным.
- Повторной вставки/отправки не было. Последующее read-only подключение тоже не удалось: `CDP loop failed to start`; доставка/черновик не подтверждены. Новую uncertain-блокировку не снимать автоматически.
- Следующее: пользователь проверяет, появился ли текст/черновик задачи в выбранном тестовом чате; затем диагностика CDP/insert без повторения старого payload. Не трогать обычные чаты.
- Runtime-отчёт: `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/dispatcher-live-acceptance/result.json`. Полный автоматический прогон UI при этой попытке не проверялся: использован существующий ProjectLoopRunner напрямую.

## Приёмка подключения и исправление — 2026-10-29

- Причина преждевременного отказа установлена по коду и UI: metadata URL вкладки уже мог содержать /c/, пока Runtime page state ещё был about:blank. restore сразу вызывал connect и пропускал наружу AdapterAmbiguity; повторно ожидал только RuntimeError с текстом про composer. ID созданного target терялся.
- Исправлено: ограниченное read-only ожидание загрузки, точный created target id, проверка живого conversation ID и composer; about:blank никогда не ready, чужой ID/login/потеря target останавливают подключение. Ошибка CDP lookup не разрешает fallback.
- Отключён обход списка по сохранённой локальной истории. До подключения поле сообщения и дублирующая подсказка скрыты, сохраняется введённый текст; список и основная кнопка помещаются в 960×620. Полные ошибки сохранены для диагностики, основной текст ограничен.
- Cursor Auto run 20261029-163209-bce9502d завершился timeout 600s; частичный diff проверен и доведён координатором. Результаты: 56 offline passed; 51 native GUI passed на private desktop с fake providers и изолированным clipboard. Это НЕ live provider цикл.
- Реальный UI новой версии: обычная «Подключиться» показала список из 3 разговоров вместо восстановления сохранённого чата; выбран Dispatcher setup readiness (6ad9065a-8d94-83ed-82dd-f713b472d8df). Список и «Подключить выбранный чат» видимы в обычном небольшом окне. Последнюю кнопку нажал пользователь; до наблюдения результата Computer Use остановлен физическим Escape. Финальный live статус/ID на экране НЕ подтверждены.
- Send/insert не выполнялись, старые uncertain/digests не снимались и не повторялись; личные разговоры не открывались. Чужие model_prefs.py и _tmp_run_ux_tests.ps1 сохранены.
- Пользователь явно разрешил коммит и push только в ai/cli-chat-dispatcher; merge запрещён. Следующее действие: посмотреть итоговый статус read-only подключения, не нажимая Send. Полный GPT→Cursor→GPT цикл по-прежнему не подтверждён.

## Read-only подключение — этап закрыт, 2026-10-29

После ручного нажатия пользователя результат проверен через настоящий UI Dispatcher (не mock):
- На вкладке «Чат»: «Выбранный Chrome-чат проверен. Сообщения при подключении не отправлялись», «Проверено 21:57:53. Можно отправлять» и «Сейчас: Подключено — можно отправлять».
- В «Настройки → Техническое → ChatGPT: технические действия» виден полный Conversation ID `6ad9065a-8d94-83ed-82dd-f713b472d8df`, совпадающий с выбранным Dispatcher setup readiness. Панель показывает шаг 4/4.
- Вместе с ранее увиденными списком из 3 разговоров, явным выбором тестового чата и доступной кнопкой в небольшом окне read-only сценарий принят. Исправление кода `85d7b00` уже в origin/ai/cli-chat-dispatcher.
- В этом завершении не было Send/insert/новой попытки uncertain/изменений кода. Старые 56 offline + 51 native GUI тестов не повторялись без изменений.
- Закрыт только этап подключения. Полный живой GPT→Cursor Auto→checks→GPT цикл НЕ подтверждён и требует отдельного согласия; старые uncertain/digests по-прежнему не повторять.

## Полная live-приёмка hello — UNCERTAIN, 2026-10-29

- Новый запуск через реальный UI «Проектная задача», просмотр контекста и ручное подтверждение владельца. Task `341aa899-19f1-49d3-9930-e0f3051b4afd`; одноразовый проект `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/disposable-live-projects/hello_20261029_89e4bb13`.
- Остановлен на первом Chrome coordinator turn: `phase=insert`, `CDP result lost (budget=2.00s); refuse retry (CDP call timed out after 3.00s)`. Отправка/получение GPT НЕ подтверждены. Контекст всего 1921 символ: прежняя гипотеза про единственную причину в большом 70k пакете этим не подтверждается.
- Фактически: state=needs_user; executor_count=0; host checks не запускались; hello_dispatcher.txt отсутствует; отчёт результата GPT не передан, подтверждения complete нет.
- Новый uncertain сохранён. Исходная операция 79fa370d и её payload не повторялись; новый цикл после ошибки не запускался. Код Dispatcher и чужой WIP не менялись.
- Диагностика: `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/disposable-live-projects/acceptance_result_20261029_341aa899-19f1-49d3-9930-e0f3051b4afd.json`.
- Один текущий блокер: отсутствие подтверждённого ответа CDP на вставку даже маленького сообщения. Следующий шаг — узкая offline-диагностика insert/CDP timeout; не объявлять причину доказанной и не просто повышать timeout без проверки. Любой новый live-цикл требует нового согласия; uncertain автоматически не снимать.

## Диагностика insert timeout — 2026-10-29

- Task 341aa899: причина исторической задержки 2s **не доказана**. Доказан и исправлен дефект _submit: внутренний TimeoutError ошибочно маркировался внешними 3s; baseline воспроизведён offline за 0.0s с сообщением про 1s.
- Добавлены opt-in DEBUG timing-метки без текста/JS/URL. Отмена ожидания не откатывает уже начатый JS; поздний ответ после outer timeout не считается успехом. Send budgets/ACK/insert_js/uncertain не изменялись.
- 95 offline passed / 1 skipped. Read-only: noop 31ms; state 125ms; существующий op SHA совпал с task, submitted=false, черновик есть; uncertain fingerprint неизменён. Точный reader innerText дал 1970 символов вместо 1921 — отдельный кандидат на проблему сериализации переносов, НЕ доказанная причина тайм-аута.
- Отчёт: [docs/reports/2026-10-29-cdp-insert-timeout.md](docs/reports/2026-10-29-cdp-insert-timeout.md). Ни Send/insert, ни повторов payload, ни нового live-цикла не было. Auto дал частичную правку до timeout; координатор завершил ревью/проверки.

## ⬜ Следующий шаг

1. Offline после settle/`9404a98`: **209 passed**, 1 skipped (native Tk opt-in — не считать пройденным). Reply settle / insert-cap / ACK / no-resend / JSON — зелёные.
2. E2E prepared: `work/disposable-live-projects/hello_20261030_150857` + `current_acceptance.json` (nonce `E2E_20261030_150857_settle4e8861d`). Pin hint `6ad9065a…`. **Chrome Send только после явного подтверждения в Dispatcher.**
3. Критерий: GPT `execute` → Cursor → `python check_result.py` → GPT `complete` без resume. Пока НЕ объявлять цикл подтверждённым.

## 🔒 Сохранность / запреты

- Чужой WIP `cli_dispatcher/model_prefs.py` — не менять / не коммитить. `_tmp_run_ux_tests.ps1` не трогать.
- Не удалять/чистить `%USERPROFILE%/.cli_chat_dispatcher`. Не писать shared real sessions из тестов.
- Для этого исправления push в `ai/cli-chat-dispatcher` явно разрешён пользователем; без merge/публикаций; нет force/yolo/платных API; нет `--sandbox enabled` на Windows для цикла.
- Не коммитить runtime, ключи, `.env`, dumps. Полный handoff: `C:/Dev/DS/ChatGPT_Cursor_Bridge/HANDOFF_2026-10-28.md`.

---

<details>
<summary>🗄️ Архив прежнего CDP Bridge — не рабочая очередь CLI</summary>

# MAP — ChatGPT ↔ Cursor Bridge

## Статус

**Live CDP-мост собран (минимальный).** Фоновый путь: Chrome `:9222` + Cursor `:9226`.

| | Read | Send | FG |
|--|------|------|----|
| ChatGPT `/c/` | turn-labels `ChatGPT сказал:` | composer + send button | probe OK |
| Cursor Agents | markdown / marker blocks | `Prompt` + `Send Now` | probe OK |

`LiveHotkeyAdapter` / pyautogui — **не использовать**.

## Цель

Локальный мост без переключения окон, мыши и глобальных клавиш (кроме аварийного hotkey).

## Песочница (автономные правки)

См. `SANDBOX.md`. Worktree: ветка `ai/task-XXX` → `C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\…`.
Скрипты: `tools/sandbox_status.ps1`, `tools/sandbox_new.ps1`.
Запрещено автоматически: merge / push / reset / delete branch; секреты и `.env` не трогать.
Роли: GPT-6 координатор, Cursor Auto исполнитель, Astra только по запросу.

## Цепочка

```
app.py / tools/run_live_test.py
  └─ BridgeEngine
        ├─ ChatGPTCdpAdapter  (bridge/adapters/cdp_chatgpt.py)
        └─ CursorCdpAdapter   (bridge/adapters/cdp_cursor.py)
              └─ SyncCdp (bridge/cdp/client.py) — Runtime.evaluate only
```

## Файлы

| Путь | Роль |
|------|------|
| `bridge/engine.py` | relays, dedup, echo skip, pause on doubt, send journal gate |
| `bridge/send_journal/` | durable SQLite send ops + CLI inspect/resolve |
| `bridge/durable_submit.py` | journaled prep/runner/smoke submits (Engine — свой gate) |
| `bridge/mock_journal.py` | per-run mock session journal under `work/mock-sessions/` |
| `bridge/adapters/cdp_*.py` | live CDP |
| `bridge/adapters/simple_mock.py` | headless mock |
| `bridge/cdp/` | client + discover (`/c/` only) + `launch.py` (probe/start Bridge Chrome) |
| `bridge/adapters/chatgpt_guard.py` | pin id, draft conflict, reply correlation |
| `bridge/fg_guard.py` | GetForegroundWindow checks |
| `tools/run_mock_bridge.py` | mock прогон |
| `tools/run_live_test.py` | live тест 1 round-trip, max_relays=2 |
| `bridge/idle_diag.py` | IDLE_WAIT / timeout diagnostics |
| `bridge/adapters/cursor_snap.py` | visible Stop + busy timeout labels |
| `app.py` | UI Start/Pause/Stop |
| `launch/app.ico` + `launch.vbs` | Desktop/taskbar ярлык (wscript); ASR не душит |
| `launch/BridgeLauncher.exe` | опциональный C# stub; без ASR exclusion — Access denied |
| `launch_gui.py` | pythonw-обёртка GUI + AUMID |

## Очередь

1. ~~CDP probe~~
2. ~~CDP adapters + engine echo/dedup~~
3. Последний старый live: relay=0, немедленная pause на BUSY. Скрытый Stop / выбор старого marker block — риски кода, не доказанная причина по старому логу.
4. ~~BUSY/IDLE visible Stop + diagnostics~~ (см. ниже; false-BUSY ужесточён 2026-10-20)
5. ~~ChatGPT conversation pin + draft/turn guard + GUI Connect CDP~~ (2026-10-20)
6. ~~GUI Cursor CDP: offer start / confirm restart (no auto-kill)~~ (2026-10-20)
7. ~~Prep pin-test / preset (safe CDP prep, no auto-Start; refuse switch while busy)~~ (2026-10-20)
   - 2026-10-20: ChatGPT `/c/6ad72e80…` title `Bridge test` (page `E31BF9B6…`) проходит `/bridge test/i` и Refresh. Ложный «not selected»: sidebar `aria-current="page"`, не `aria-selected`. Prep учитывает `aria-current`.
   - 2026-10-20: Prep `already` смотрел `[[BRIDGE:SEND]]` во всём body, Start — только последний ход `ChatGPT сказал:`. Старый маркер больше не считается готовым; сомнение → без seed и Start делает PAUSE. Живой повтор не делался.
8. ~~Desktop `.lnk` + `app.ico` (wscript; C# stub опционально — ASR блокирует)~~ (2026-10-20)
9. ~~CDP `Promise was collected` на Cursor send~~ (2026-10-20): async IIFE + `awaitPromise` → `-32000` часто *после* `click`; sync insert/click + `SEND_UNCERTAIN` без auto-retry. **Offline tests only — live pin-тест не гонялся.**
9b. ~~Durable send journal после `SEND_UNCERTAIN`~~ (2026-10-20, sandbox `task-uncertain-send`): SQLite `work/send_journal.sqlite3`, persist до `paste_and_send`, `SEND_BLOCKED` до `python -m bridge.send_journal resolve …`. Offline **117 passed** на этапе журнала; после двух integration fixes — **146 passed** (headless без `test_engine_mock`, `-p no:cacheprovider`); live не гонялся. Resume/Start/process restart не снимают блокировку; ручное разрешение не повторяет исходное сообщение.
9c. ~~Integration blockers (mock isolation + journaled prep/bootstrap)~~ (2026-10-20): mock Start/`run_mock_bridge` → отдельный `work/mock-sessions/<uuid>/journal.sqlite3` только для proven mock-адаптеров (не по mode alone). Prep/runner/smoke через `bridge/durable_submit.py` (тот же live journal, persist до адаптера). GUI Prep и `run_prep` gate на `SEND_BLOCKED` до CDP. Raw submit в `tools/cdp_probe_send.py` и send-ветки `tools/cdp_probe.py` — fail-closed. Offline **146 passed**, отдельно GUI-controller **2 passed**. Новых live-отправок и переноса в основную ветку не было. Детали: `tasks/task-uncertain-send/INTEGRATION_BLOCKERS.md`.
10. ~~Mock Tk `main thread is not in main loop`~~ (2026-10-20): worker→Tk только в `MockChatWindow` (Test mock / offline); Live CDP не трогает Tk. UI через queue+`after` на Tk-потоке.
11. Один безопасный live pin-тест (только по команде): Preset → Prep → Start
11b. **Prep/Start draft guards** (2026-10-20, sandbox `ai/task-draft-guards`, base `312498d`): `draft`/`composerDraft`, обе стороны до Prep/Start, `PREP_BLOCK` до действий; проверка повторяется перед чтением источника в Engine. Непустой draft (включая равный payload) сохраняется; Cursor проверяет текст перед click. Pin/журнал/FG/лимиты сохранены. **191 headless passed** (45 новых), отдельно **12 GUI-controller passed**, mock smoke 3 relays → STOPPED. Native Tk и live CDP не проверены; в основную ветку не перенесено. Подробности: `tasks/task-draft-guards/REPORT.md`.
11c. **ChatGPT phased send** (2026-10-20, sandbox `ai/task-chatgpt-send-phases`, base `d053e6b`): exact insert → scoped Send wait (8s) → one click → new user-turn ACK (15s). Проверены pin, draft, DOM identity, Stop/PAUSE, no retry/SEND_UNCERTAIN. Read-only CDP подтвердил текущий ComposerLayout/H4 layout и baseline 5 user-turn (не доказательство доставки спорного pong). **250 headless passed** (+59), из них 47 actual JS DOM integration; отдельно 12 GUI-controller, mock 3 relays → STOPPED. Реальные DB/WAL/SHM неизменны по SHA-256; live send/merge не выполнялись. Unpinned home-bootstrap отказан; следующая проверка только после разрешённой интеграции и ручного решения старой операции. См. `tasks/task-chatgpt-send-phases/REPORT.md`.
11d. ~~Cursor `composer_changed_before_click` false positive~~ (2026-10-20): после insert текст оставался в Prompt (`live-r2`), click abort. Guard сравнивал raw `.trim()`; ProseMirror даёт ZWSP/NBSP/`\n`, плюс порядок Prompt. Normalize + выбор Prompt по payload. Offline: `tests/test_cursor_composer_click_guard.py`. Live не гонялся; journal не трогали.
12. Harden Cursor agent-tab binding UX / IDEA-033 GUI polish

## Live 2026-10-20 ~01:25

- relays=0, dupes=0, FG без смены на этапе bridge loop
- 3× «test ping 1» в ChatGPT — **отдельные bootstrap/smoke прогоны**, не дубли моста

## Безопасность

- max relays (live тест: 2)
- dedup + echo filter
- pause on ambiguity / missing marker
- **Send CDP:** sync `Runtime.evaluate` (`awaitPromise=false`). `Promise was collected` / post-insert CDP fail → `SEND_UNCERTAIN` + pause, **без** auto-retry (клик мог уже уйти).
- **Send journal:** SQLite `work/send_journal.sqlite3` — запись до send, неразрешённая операция блокирует сессию; `resolve` после ручной проверки освобождает сессию, но исходное сообщение остаётся запрещено к повтору (см. `tasks/task-uncertain-send/REPORT.md`).
- **FG:** добровольный Alt-Tab OK. Steal = hwnd изменился *за время* paste/send (`begin_action`→`end_action`) → `FG_STEAL`+pause. Wait vs baseline → `FG_WARN`. Pause до paste → `SKIP_SEND` (без OK).
- **FG diag 2026-10-20 17:00:** live 2/2, затем `FG_STEAL` `Cursor Agents` → `Bridge test - Google Chrome` на `after_send` в ChatGPT и PAUSE. Guard не выключен. На границе send пишется `FG_DIAG` (hwnd, pid, title, time). Python send не зовёт SetForegroundWindow; in-page `focus`/`click`/`execCommand` могут поднять окно Chrome/Cursor. Живой повтор после diag не делался.
- no git push / deletes from bridge

## Проверка BUSY/IDLE 2026-10-20

- Cursor CLI: один запуск Composer 2.5, тайм-аут 600s, итогового отчёта нет; частичные правки проверены и скорректированы координатором.
- Seed: 90s до READY + idle, иначе отчёт и abort до ChatGPT bootstrap. Engine: 180s на ожидание; лимит live 2 пересылки.
- Диагностика отличает недавнее изменение ответа, отсутствие наблюдаемого прогресса и стабильный ответ с признаком завершения при BUSY. Это признаки, не доказательство зависания/завершения; видимый Stop не обходится.
- Исправлены пропуск быстрого seed, диагностика после роста текста и критерий успеха (строго две пересылки).
- Изменения архитектуры Tk-мока от Cursor отменены как выходящие за узкую задачу.

## ChatGPT pin / личный чат — 2026-10-20

- Проблема: Bridge держал CDP-вкладку без pin `/c/{id}`; send мог затирать composer и уходить в чат после SPA-навигации; last assistant принимался без привязки к outbound.
- Фикс: `pinned_conversation_id` + `pinned_target_id`; assert перед read/busy/send; send JS re-check до mutate/click; foreign draft → Ambiguity/PAUSE; correlated reply к pending outbound; bootstrap seed один раз только с `[[BRIDGE:SEND]]`. GUI: без auto-select первого `/c/`; кнопка **Connect CDP** (`bridge/cdp/launch.py`) — probe :9222/:9226, при необходимости старт `.chrome-bridge` Chrome; Cursor не убиваем/не рестартим.
- Offline: `test_chatgpt_pin` + `test_cdp_launch` (+ regress) ✅. Live pin-тест не запускался.

## False BUSY: скрытый/чужой Stop — 2026-10-20

- Симптом (глазами): Bridge test protocol idle, ответ `test pong 1 [[BRIDGE:SEND]]`, кнопки Stop generation нет; CDP → `visible Stop` / BUSY.
- Причина: селектор ловил неактивный Stop (human-message «Stop Ctrl+…», opacity/offscreen, Stop другого agent shell, orphan вне composer).
- Фикс в `cdp_cursor._READ_JS`: `isVisible` (checkVisibility + предки opacity/aria-hidden/inert + viewport); ignore `.human-message-action-slot` / composer-human; Stop только внутри `.ui-prompt-input` / prompt-root; scope `activeShell.contains`; реальная генерация по-прежнему BUSY при видимом Stop в composer.
- Локально: `tests/test_cursor_dom.py` + `test_busy_idle.py` → **19 passed**.
- **Live после фикса (2026-10-20 03:40, по команде):** preflight Bridge test protocol IDLE (`visible_stop_count=0`, last=`test pong 1 [[BRIDGE:SEND]]`). ChatGPT `Say hi briefly`. relays=2, confirm_chatgpt_reply ✅ (+1 user turn `test pong 1`), dupes=0, echoes=0, FG без смены. Во время генерации после relay#1 адаптер корректно видел `stops=1` (~10s), затем IDLE — false BUSY не обошёл реальный Stop. Отчёт: `work/live-confirm-once-report.json`.

## Единственная live-попытка после патча (2026-10-20)

- Первый запуск sandbox заблокировал локальный сокет до любых сообщений; после разрешения выполнена одна фактическая попытка.
- Seed отправлен один раз в новый Cursor Agent. Через ~93s безопасный abort: relays=0, ChatGPT bootstrap НЕ отправлен.
- В конце ожидания UI был IDLE, но reader возвращал `Grok 4.7 High` вместо `BRIDGE_READY`.
- Один последующий read-only DOM-срез подтвердил: `BRIDGE_READY` присутствует в `.agent-transcript-row-markdown`, Stop отсутствует, подпись model picker тоже имеет класс markdown. Общий markdown-селектор ошибочно выбирал подпись модели.
- После попытки selector сужен до transcript/assistant roots; глобальный markdown fallback убран. Проверено offline исполнением snapshot JS с ответом, model picker и visible/hidden Stop.
- Повторного live/bootstrap НЕ было. Полный обмен 2/2 остаётся НЕ подтверждён; новый live только по отдельной команде пользователя.
- Отчёт попытки: `tools/live_test_report.json`; старый отчёт и read-only DOM: `work/` (runtime, не коммитить).

## Контролируемый live после selector fix — 2026-10-20 02:34

- По отдельной команде пользователя выполнен один цикл без новых seed/bootstrap. Перед отправками оба чата дважды IDLE; ChatGPT `Test ping 1` (target 774C3268C8A28EF2275C380C48676FE1), Cursor Agents (target D51BB95CC795AF97CF6A5E8E9403988F) с BRIDGE_READY.
- Отправлено: test ping 1 → Cursor; test pong 1 → ChatGPT. Прочитано: Cursor `test pong 1 [[BRIDGE:SEND]]`, новый ответ ChatGPT `test pong 1`.
- relays=2, dupes_blocked=0, echoes_skipped=0; остановка max_relays=2. Foreground не менялся, baseline `Помощь с фильтром GitHub - Google Chrome`.
- Финальная доп. проверка user-turn сначала падала: `[data-message-author-role="user"]` → []. **Исправлено:** label-парсер `Вы сказали:` / `You said:` (`bridge/adapters/chatgpt_turns.py` + `list_user_turns`), harness `work/live_selector_cycle.py` обновлён. Live confirm не перезапускался.
- Одноразовый harness использовал single-click ChatGPT send без fallback retries. Это проверка engine/selector cycle, не полного штатного bootstrap runner.
- Отчёт: work/live-selector-cycle-report.json. Live BUSY/selector blocker пройден; отдельная проблема проверочного DOM-счётчика осталась.

## CLI Chat Dispatcher (отдельный продукт, не CDP Bridge)

📍 Песочница `ai/cli-chat-dispatcher` · канон: `cli_dispatcher/README.md`
🎯 Modes: Single · Relay · Safe task · Queue
✅ Providers: Codex CLI · Cursor CLI · **Chrome GPT** (CDP reuse adapter, **no** Bridge journal)
✅ Budget foundation: `budget.json` request counts + escalate=OFF · pin `/c/`
⬜ Live Chrome GPT — только по разрешению · Queue ещё без Chrome GPT hops
🚫 Нет parallel / yolo / auto-retry / merge-push / правок `send_journal`

## UX Dispatcher — 2026-10-21

Ветка `ai/cli-chat-dispatcher`: основной путь «Задачи», отдельные «Чаты», «Агенты и подключения», «Диагностика». Канон запуска и названий кнопок — `cli_dispatcher/README.md`. Контекстная кнопка, очередь принимает задачи во время работы, полный scrollable approval, отдельное окно результата, статусы/модели, wizard выбора Chrome-чата, раздельные черновики. Backend ролей сохранён (Codex plan/review, Cursor readonly notes); произвольный выбор ролей не реализован. Старый Bridge/SQLite не менялись. Native GUI визуально проверен в изолированном OFFLINE окне; реальные CLI/CDP запросы не выполнялись. Новые регрессии: `tests/test_cli_dispatcher_ux*.py`.

Проверки UX: полный набор Dispatcher — **98 passed, 2 skipped** (повторная инициализация Tcl); после добавления проверки полного approval отдельно native **11 passed**, без предупреждений. Visual: Tasks, Agents/Chrome discovery в настоящем OFFLINE Tk-окне; после небольших финальных правок подписей повторный visual не выполнялся. Посторонняя правка `model_prefs.py` оставлена вне UX-коммита.


## UX Dispatcher: Chrome binding и простой первый запуск — 2026-10-21

В `ai/cli-chat-dispatcher` исправлены provider/key для новых и старых Chrome-чатов, восстановление pin именно выбранного разговора, отдельная история каждого разговора. Ожидание коррелированного ответа повторяет только чтение, не submit. Каталог моделей не смешивает фактический список CLI с неподтверждёнными ID; ручной ввод — в расширенном диалоге. Session ID/pin readonly с копированием. Светлая тема, технические сведения сворачиваются, Approve виден при запросе решения.

Первый запуск: «Подключить ChatGPT» открывает отдельную новую вкладку. Безопасный fallback создания разговора: пользователь сам отправляет подготовленный текст один раз; диспетчер проверяет конкретный target и уникальный первый user-turn, получает conversation ID и открывает Chrome-чат. Автоматического submit/bootstrap нет. `chrome_setup.json` хранит незавершённую подготовку; повторный Start/перезапуск её продолжает, закрытое/неопределённое окно не вызывает повтор сообщения. Личные чаты не выбираются по `/c/` или заголовку. Вход выполняет пользователь. Старый Bridge/SQLite/Queue backend не изменены.

Проверки: весь набор Dispatcher **123 passed**, включая реальные Tk-контроллеры с подставными браузером/ответами. Проверены миграция истории, Connect→Open→Send→Reply offline, поздний ответ после отмены, восстановление подготовки, личный чат/другая вкладка/смена адреса/потеря ответа создания окна. Финальная визуальная проверка прервана пользователем (Escape); после последующих правок нового GUI снимка нет. Реальные Connect→Send→Reply и вход ChatGPT НЕ подтверждены, live сообщений не отправлялось. Предыдущая пользовательская перестановка `gpt-6-luna` в model_prefs сохранена вне коммита. Merge/push не выполняются.


## Dispatcher: конечное ожидание, диагностика и локальная история — 2026-10-21

Причина фактического подключения проверена read-only CDP: уникальный seed найден пятым user-turn в уже существующем разговоре, а не первым в новом. Автоматическое присвоение такого разговора отклоняется; интерфейс теперь прямо предлагает явный выбор существующего чата без повтора seed. Конкретное зависание пользовательского «проверка» до конца не воспроизведено. Подтверждены дефекты кода: worker без catch оставлял busy после исключения; тайм-аут ответа не ограничивал весь вызов; неопределённый результат предлагал Resume/Send.

Добавлены общий GUI deadline 120s, этапы/секунды, catch worker и сохранения, отсечение поздних результатов, SEND_UNCERTAIN без autosubmit. Собственные операции Dispatcher в sessions.json блокируют pending/uncertain по conversation ID и сохраняют запрет спорного payload после ручной проверки. Resume/архив/новая локальная запись не сбрасывают блокировку; живой worker запрещает ручную разблокировку. Ничего не объявляется доставленным без ответа. Старый Bridge и SQLite не изменены.

«Скопировать диагностику» доступна во время ожидания. Локальная история отличается от вкладок Chrome, строки содержат дату/локальный ID. Переименование и обратимый архив относятся только к локальной истории, не удаляют разговоры браузера. README содержит точные кнопки.

Проверки: весь Dispatcher **129 passed**; затем native Tk **22 passed**, включая два дополнительных теста Resume/сбоя записи. Mock провайдеры, изолированные данные; фактические handlers кнопок exercised. Live отправок не было. Финальный внешний вид не проверен захватом экрана; полного Connect→Send→Reply с реальным ChatGPT пока нет. Следующая проверка — одна ручная попытка в явно выбранном тестовом разговоре, при проблеме скопировать диагностику, не повторять отправку. Merge/push не выполнялись.


## Dispatcher ACK при виртуализации DOM — 2026-10-21, готово к отдельной live-проверке

Read-only исследование сохранённой CDP-операции: baseline node:1…5; после submit тот же main, submitted=true, видимые user nodes node:2…6. Старый ACK требовал N+1 со всем baseline и выдавал ambiguous_user_turn_delta при удалении первого узла виртуализацией. Реальный assistant-контейнер имеет data-markdown-text-style=assistant-message, а не .markdown. Старый reader pairing users[i]/assistants[i] также ненадёжен при несимметричном удалении старых ходов.

Исправление только Dispatcher: адаптер-наследник сохраняет все pre-submit проверки и единственный click; ACK принимает строго неизменный непустой суффикс baseline + один новый точный user-turn. Нет пересечения/изменения/перестановки/два новых хода/смена pin → uncertain. Ответ связан с соседним assistant-блоком именно ACK turnId, стабилизируется двойным чтением. Диагностика хранит контекст операции отдельно от выбранного экрана, в том числе для прежней uncertain после рестарта.

Проверки: targeted native+JS+provider **50 passed**; добавленный полный GUI→production provider→actual JS→virtualized ACK→reply→history/reopen прошёл, файл DOM tests **14 passed**. Общий набор с native в одном процессе упёрся в повторную инициализацию Tcl (121 passed, 23 setup errors, 1 Tcl failure); изолированный native прогон успешен. Финальный общий offline-прогон: **118 passed, 29 skipped** (native opt-in выключен). Сквозной LIVE пока НЕ проверен, задача по критерию пользователя НЕ завершена.

Реальное сообщение проверка-2 не повторялось. Операция чата 6ad72e80-cc10-83ed-999b-49a373f0f210 проверена read-only и осталась uncertain с исходной ошибкой. Bridge-код и SQLite не менялись; live-сообщений, merge/push не было. Следующий шаг — отдельное разрешение на один live-прогон в новом тестовом чате, без автоматического разрешения старой операции.


## Dispatcher: единый путь Chrome GPT — 2026-10-22

Ветка `ai/cli-chat-dispatcher`, база `2556df5`. Подключение существующего Chrome-разговора стало основным путём: «Чаты» → Chrome GPT → «Подключить ChatGPT» → явный выбор вкладки → «Открыть выбранную вкладку» → переписка. Сохранённая локальная история восстанавливается по своему conversation ID и повторно проверяется; закрытая вкладка открывается по точному URL один раз, без submit. После рестарта сохранённый pin не выдаётся за проверенное соединение. Новый разговор с ручным первым сообщением оставлен отдельным действием; дубли открытия/Resume и служебные кнопки убраны с основного пути.

Верхний контекст показывает выбранный разговор, активность — время и результат фактической проверки pin/composer, действие — итог последней операции. Черновик/генерация требуют повторной проверки готовности, не вызывают submit. Локальная история и вкладки Chrome находятся в разных списках. Pending/uncertain видны и блокируют отправку; подключение/переоткрытие не разрешают старую операцию.

Реальный Tk-дефект: отключение выбранной Notebook-вкладки снимало selection, после ответа оставалась пустая страница. Теперь блокируются только остальные вкладки, текущая остаётся видимой. Проверено кнопками в видимом Tk-окне: подключение → выбор → сообщение → подставной ответ, элементы страницы сохраняются. Отдельно через настоящий GUI выполнено production read-only подключение к `Dispatcher setup readiness`: точный conversation ID и composer подтверждены; все отправки в QA-окне были запрещены.

Регрессии: общий offline **122 passed** (native opt-in выключен); отдельный Tk-контроллер **32 passed**, в том числе новый экземпляр приложения после рестарта, конфликт глобального pin, сохранение uncertain, ошибка восстановления, draft/streaming, видимость страницы после ответа. Виртуализированный DOM+native production provider **14 passed**. Оболочка UX отдельно: 7 passed/1 skipped из-за повторной инициализации Tcl; пропущенный Notebook-тест отдельно **1 passed**.

Полный GUI→ChatGPT→GUI LIVE остаётся для одного ручного сообщения пользователя. Автоматических live-отправок не было. В раннем native-тесте новый restore-путь создал пустую вкладку `selected-pin`; её единственную закрыли, fixture теперь изолирует также connect/restore/discovery, а не только send. Старая `проверка-2` не разрешалась/не очищалась/не повторялась; Bridge и SQLite не менялись. Посторонняя правка `model_prefs.py` сохраняется вне коммита. Merge/push не выполнялись. Подробности: `tasks/cli-chat-dispatcher-chrome-ux/REPORT.md`.

Дополнительно устранена повторная сборка всего интерфейса при ошибке необязательного taskbar/icon setup в main(); native-регрессия проверяет единственный экземпляр App при такой ошибке.

</details>


## Проектные дубли / TXT / понятные ошибки — 2026-11-05

- Каталог R2 группируется по resolved source_origin, со стабильным logical ID. Старые регистрации, копии, WIP и записи задач не мигрируются и не удаляются. Повторное добавление выбирает существующую запись до materialize. Задачи всех alias видны вместе; draft готовится в собственной копии. Фокус задачи запоминается при переключении и перезапуске.
- TXT: сохранённый work/txt_attach_e2e_live/live_result.json показывает ожидание chooser после клика на плюс («Добавить файлы и другое»), который открывает меню. Generic fallback на этот элемент убран. Предпочтение структурной label/file-input связи в composer, затем известному menu control; ambiguity — остановка. Прямой set по индексу не возвращён: ATTACH_FIX_STATUS.json фиксирует files.length=0 при формальном успехе CDP.
- Pin/cancel, attachment-ready, filename/size, upload-settle, единичный Send, ACK, журнал uncertain и Live Send gates сохранены. При неподтверждённом вложении нет вставки и Send.
- Ошибки в главном статусе объясняют причину/этап/безопасную проверку. Исходные технические подробности доступны в раскрываемом отчёте и журнале.
- Новая реальная загрузка и Live Send НЕ проверялись; нужны отдельное разрешение владельца и проверка актуальной страницы Chrome. Оригинальные пользовательские проекты не менялись. Без push.
- Проверки: 162 offline PASS на изолированной копии (runner/supervisor/baseline/consent/pin/send journal); 33 изменённых сценария PASS на основном Bridge; 35 React PASS + production build PASS. Наборы пересекаются; это не Live E2E.

## Восстановление после ручной проверки чата — 2026-11-05

React предлагает явно завершить только старую uncertain-попытку: подтверждение пользователя + совпадение digest + idle. Используется существующий `chrome_checked`; blocked digests/ошибка/история сохраняются, Send не вызывается, доставка не объявляется. Pending/активная/изменившаяся операция не снимается. В экспорт отчёта добавлена причина старой блокировки. Live Send не проверялся.


## Преемственность принятых результатов — 2026-11-05

- Один исходный проект имеет принятую внутреннюю версию. «Принять для следующих задач» — явное принятие владельцем завершённого проверенного результата, НЕ перенос в оригинал. Перед публикацией снимка Bridge повторно запускает разрешённую проверку в отдельной копии; baseline-only red учитывается прежней классификацией.
- Каталог хранит append-only историю принятых версий (task/revision/parent/hash). Завершённые новые задачи привязываются к отпечатку файлов; изменения после завершения, устаревшая родительская версия, ошибки проверки/отмена не меняют принятую основу.
- Следующая задача получает свежую независимую копию принятой версии, а не HEAD оригинала. Сохранение включает новые code-файлы и удаления, инструкции; runtime/ignored-файлы не подмешиваются, секреты и ссылки блокируют снимок. Принятая версия проверяется перед копированием; при её повреждении автоматического возврата к оригиналу нет.
- Старые задачи/копии/WIP и оригиналы не изменяются. Legacy complete-результаты не принимаются автоматически: только явное принятие и повторная проверка. Непроверенные/stopped/failed результаты не принимаются.
- Это первый слой продуктового сценария. Единое разрешение на автономный цикл и полностью автоматическое восстановление ChatGPT ещё отдельные слои. Live Send и перенос в оригиналы не запускались.
- Проверки слоя: 41 offline PASS (включая две последовательные задачи реального ProjectLoopRunner с fake-провайдерами, restart, WIP, stale/tampered/failed/cancel); 37 React PASS, production build PASS. Наборы не означают live-приёмку Chrome.
