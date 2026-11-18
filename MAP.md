# MAP — ChatGPT_Cursor_Bridge: контекст агентов и история

Обновлено: **2026-11-16**.

### Перепривязка GPT-чата без ремонта — 2026-11-18
- Кнопка «Сменить GPT-чат» показывает уже открытые чаты служебного Chrome :9222. Один чат подтверждается явно, несколько выбираются из списка. Pin меняется только после подтверждения.
- Проект сохраняется. Незавершённая операция блокирует смену, черновик не переносится. После смены Live Send выключен.
- Сборка `desktop_ui/dist/assets/index-BuFnAFx2.js`. Запуск ярлыком `launch_react_r2.py` не менял сохранённый pin и ничего не отправлял.

- **Концепции, внутренние этапы и активная продуктовая очередь — в [plan.md](plan.md).** Владелец выбрал отдельный документ; полный план здесь не дублировать.
- **Текущий фокус:** автопередатчик, К2.3 из plan.md. Выбранный сценарий: ограниченное разрешение → новое @Cursor запускается автоматически → отчёт в отдельном компактном окне. Автоматический Send отчёта в GPT не требуется; Auto Transfer возвращает ответ вставкой в черновик composer без Send.
- Этот файл хранит технические факты, найденные ошибки, коммиты, ограничения и историю проверок. Подробные контракты — docs/TZ.md и docs/parts/.
- Исторические очереди и PASS ниже относятся к своим версиям/режимам. Они не переопределяют актуальные решения владельца в plan.md и не разрешают повторные Live Send или закрытие uncertain.

## 🗄 История проекта и подтверждений

### UI+backend готовы к перезапуску — 2026-11-16
- Dist пересобран: `desktop_ui/dist/assets/index-Bzr4HmW6.js` (кнопка «Закрыть незавершённую попытку», `unsent_close_kind=gpt_return_ack`). Старый `index-CZzId8_Z.js` больше не в index.html.
- Backend на диске: `f525e9a` + текущие модули `py_compile` ок. Живой процесс не останавливал. `c0b81727…` остаётся `inflight/uncertain`. Новое окно подхватит код только после ручного перезапуска ярлыка.

### Подготовлено закрытие GPT-ACK `c0b81727…` — 2026-11-16, НЕ применено
- 📍 Journal `work/send_journal.sqlite3`: attempt `c0b8172775a8469288630be3be5680ca` `inflight/uncertain`, recipient GPT pin `6af2fef3…`, payload `BRIDGE_OK c47e29b801f64aa5b3d09c728ef1456a`, ошибка `ChatGPT phase=ack` CDP 2s Uncaught. Других unresolved нет.
- 📍 Engine `TEMP/Bridge-React-R2-hello/state/auto_transfer_cdp/state.json`: task `b4f0855a…` `uncertain`, recipient GPT, dispatch/Cursor `46659260…` journal `resolved/ok`. `return_text` пустой. leftover `unsent_resolution` от 7269 и `blocked_resolution` от b8bb.
- ✅ Штатное закрытие через существующий UnsentClosure + кнопка «Закрыть незавершённую попытку». Preview readonly; confirm только после отдельного согласия. Journal → `abandoned` (не `not_attempted`); Cursor-нога и история не переписываются; ответ пишется в `return_text`; payload SHA tombstone; новые независимые задачи разблокируются. Live/Send/CLI/закрытие этой операции не выполнялись.

### Cursor→GPT Main: draft insert без Send — 2026-11-16
- Причина сбоя обратного пути: GPT leg делал `paste_and_send` + ACK; CDP timeout 2s / JS Uncaught на `phase=ack` → `inflight/uncertain`. Сообщение могло уже оказаться в Main — повтор запрещён.
- Исправление только Auto Transfer: `ChatGPTCdpAdapter.insert_composer_draft` (baseline+insert+verify draft, без click_send/ack/Enter). `CdpEndpoint._deliver_gpt_draft`: непустой черновик / pin / вкладка → `GptReturnHeld(awaiting_action)`; потеря подтверждения → `unconfirmed`; успех → `draft_inserted`. Ответ всегда в `return_text` локально; journal не блокирует на GPT-leg после старта insert. Project Loop / `paste_and_send` не менялись.
- Статусы UI: «Вставлено в черновик» / «Ожидает действия» / «Не удалось подтвердить». Одна попытка вставки, без ретрая.
- Офлайн: `test_auto_transfer_gpt_draft` + `test_auto_transfer` + `test_acp_pair` — **68 PASS** (мок CDP). Op `c0b81727…` не трогали (отдельное безопасное закрытие после проверки). Live/push нет.
- До одной живой проверки: рестарт Bridge backend + одна новая `@Cursor` на пустом composer Main; убедиться, что текст только в черновике и Send не нажат.

### UX после stopped/abandoned — 2026-11-16
- После завершённой попытки UI больше не требует «закрыть» без кнопки. Нет открытой операции → статус «Ожидание новой команды @Cursor». ACP после abandoned переподключается к наблюдению (confirmed pin ≠ watching). Реальные uncertain/blocked показывают ID+причину; uncertain сохраняет «Проверить незавершённую попытку»; blocked/paused_restart не авто-сбрасываются. React AutoTransferLivePanel 33 PASS; dist `index-u5RmWC9D.js`. Journal/baseline не трогали; Live/push нет.

### ACP b8bb4318… closed as stopped — 2026-11-16
- По явному разрешению владельца: lane task `b8bb4318-f83a-4d2d-9c27-0ef3a1032400` `blocked` → `stopped` / `closure_outcome=abandoned`. Cursor attempt `f8e8ad92…` остался journal resolved/ok (`BRIDGE_OK e0d71c3a…`); GPT return `731e5aa0…` остался resolved/not_attempted. Journal побайтно неизменен; seen/used_payloads/history (плюс audit `owner_abandoned_blocked_return`) сохранены. CLI/GPT send не запускались; baseline не сбрасывался. Tombstones: task + оба attempt ID. Backup `work/close-b8bb4318-deaaedf2/`. UI-кнопки для `blocked` по-прежнему нет — закрытие было one-shot вне UnsentClosure.

### Диагностика отказа согласия — 2026-11-16
- DesktopApi.start_acp_pair_live сохраняет в памяти backend исходный ответ RPC: preview ID, ok, полный code/message. Guards, вызов service и порядок исполнения не менялись. Ошибка не стирается обычным polling; новый вызов того же RPC заменяет запись, restart её не восстанавливает.
- Копируемый отчёт отдельно показывает отказ с точными code/message/preview ID и наличием owner_consent именно для этого ID в engine history (актуальная память, иначе сохранённый history). Старый последний journal не принимается за доказательство нового согласия. Итог BLOCKED поясняется точным отказом RPC, а не общей причиной readiness.
- Адресные offline-проверки: test_auto_transfer_diagnostics — 7 PASS, включая реальный отказ service RPC до consent, Popen=0 и неизменные тестовые engine/journal; полный длинный текст ошибки не обрезается. Пользовательский journal/операции не менялись, Live/commit/push не выполнялись. Для работающего окна нужен перезапуск Python backend; React не менялся.
- Совместимость: diagnostics + ACP prebound-launch + ACP pair — 54 PASS. Проверка diff без ошибок.

### ACP 7269d9f8… завершена по отдельному разрешению владельца — 2026-11-16
- После свежего read-only preview выполнен существующий UnsentClosure.confirm с consent=True под эксклюзивными InstanceLock основного state и ACP lane. Journal attempt 7269d9f8a49e442e864185e75aea9b31 → resolved/abandoned; state task df92b653-5e50-4ade-b206-db88d88d3423 → stopped, closure_outcome=abandoned.
- Проверены сохранность исходных payload/source/error, всей прежней истории, seen/used SHA и tombstones обоих IDs. Все остальные записи journal побайтно равны прежним по значениям полей. CLI/Send не запускались; разрешение на новую диагностику не выдавалось.
- Контрольная копия до завершения и verification.json: work/abandon-7269d9f8-257fca19. Без commit/push. Запись ниже описывает предыдущий этап подготовки, а не текущее состояние операции.

### Подготовлено завершение ACP 7269d9f8… — 2026-11-16, НЕ применено
- Расширен существующий UnsentClosure: только известная audited double-consume попытка до Popen, точные attempt/task/native-message IDs, payload SHA, source/recipient и ошибка. Общие проверки состояния, owner PID, fingerprint и отдельного consent сохранены; другие ACP uncertain этим не закрываются.
- RPC: prepare_acp_unsent(attempt_id) — только preview; finish_acp_unsent(attempt_id, preview_id, consent=True) — только после отдельного решения владельца. Reuse intent/finalizing_unsent → journal.manual_resolve(abandoned) → state stopped; IDs/hash/история/tombstones сохраняются. При частичном сбое блокировка остаётся, завершение можно продолжить после нового preview/consent. Состояние активного backend синхронизируется с диском; активный ACP/CLI запрещает процедуру.
- Офлайн: test_acp_unsent_close + прежний test_auto_transfer_close — 37 PASS. Тесты только на временных данных, Popen запрещён. Пользовательская операция не завершалась; Live/CLI/commit/push не выполнялись.

- Диагностика транспорта по точному preview: выбрана тестовая копия, завершённый ответ Main состоит из строки @Cursor и строки «Ответь ровно одной строкой: BRIDGE_OK <32 строчных hex>». Владелец подтверждает preview кнопкой «Разрешить одну передачу». Результат с меткой и exit code 0 сохраняется в истории операции, показывается в «Ответ». Реальный прогон ожидает отдельного согласия. К2.3б остаётся заблокирован до Popen.

### К2.3б — привязка реализована, запуск ограниченного допуска заблокирован, 2026-11-16
- Reuse предварительного AcpPairAuthorization, engine history/lock, journal, Stop, existing CursorCliProvider. Наблюдатель связывает подходящий новый turn без второго клика; atomic save фиксирует native ID, полный текст, область, расход и replay SHA до host registration/действия. Неподходящие команды не расходуют допуск.
- Финальный gate перед Popen закрывает повторный execute и повторно проверяет разрешение. Callback adapter-start перенесён к Popen; TypeError delivery больше не вызывает повтор адаптера. Обычный exact-preview путь сохранён; новый путь не отправляет отчёт GPT.
- Конкретный блокер: agent-p/auto-review не обеспечивает точный file/action allowlist. Для ограниченного допуска сохранён fail-closed `scope_enforcement_unavailable` до процесса; это не успешный автозапуск. К2.3б в plan.md оставлен открытым. Новая система изоляции/исполнитель не создавались. Live/ARM/commit/push и пользовательские uncertain не трогались.
- Финальные проверки: ACP prebound/preauthorization/pair/selected-cwd + host gate — 100 PASS; после добавления конкурентного execute отдельный prebound — 15 PASS. Настоящие execute/gate/provider, подменены Popen/CDP. `git diff --check` и py_compile пройдены. Первые прогоны выявили исправленный тестовый сценарий restart и потерю ordering-prefix при отклонении команды; отдельно был WinError 5 в fixture project_catalog и Git fixture под системным TEMP. Итоговый прогон в отдельной work/k23b-final-20261116 прошёл без этих ошибок; пользовательское состояние не сбрасывалось.

### К2.3а — предварительный допуск, 2026-11-16
- В существующий AcpPairAuthorization добавлен офлайн-контракт до появления команды: GPT pin/target, Cursor CLI Auto, зарегистрированная disposable-копия, явные файлы/действия, срок до 600 секунд, max_tasks=1. Reuse: ACP engine lock/history, journal guard, Stop; отдельной системы разрешений нет.
- DesktopApi умеет выдать/отменить допуск; он process-local, не создаёт engine.grant/host-submit, не ARM и не разрешает отправку. Смена проекта/области, срок, Stop и restart не оживляют старое разрешение. Проверка закрытой декларативной команды не расходует допуск, свободный текст fail-closed. Cwd не считается файловой изоляцией.
- К2.3б–д, UI и запуск не реализовывались. Технический контракт: docs/parts/11-auto-transfer-offline.md; продуктовый статус — plan.md. Пользовательские journal/uncertain не открывали для изменения; Live/commit/push не выполнялись.
- Проверки: финальный test_acp_preauthorization — 45 PASS. Совместный прогон ACP pair/selected_cwd/предварительного допуска + Project Loop — 113 PASS, 10 SKIP (до добавления одного pin-кейса; он вошёл в финальные 45). `git diff --check` без ошибок. Реальный UI и live не проверялись.

<details>
<summary>Развернуть прежние записи: реализации, эксперименты, решения и старые очереди</summary>

### Пропавший список проектов — проверка 2026-11-15
- Владелец уточнил: нужен только YouTube_Translator, остальные добавлять не требуется. Оригинал существует в C:\Dev\DS\YouTube_Translator. Активная копия: %LOCALAPPDATA%\Temp\Bridge-React-R2-hello\projects\copy_YouTube_Translator_4eff59ca_745628; запись/индекс указывают именно на неё, archived=false, kind=disposable_copy.
- Главный Desktop Bridge.lnk и работающий launch_react_r2.py ведут в C:\Dev\DS\ChatGPT_Cursor_Bridge без --data-dir. Default runtime по коду — tempfile.gettempdir()/Bridge-React-R2-hello, проекты берутся из projects.json, metadata из state/project_catalog.json. Переключения на другой checkout не обнаружено.
- Текущий event log фиксирует add_project/add_project_result YouTube_Translator в 22:10:59–22:11:00 +05:00, до этой диагностики. После смены процесса владельцем (PID 48932, 22:17:06) read-only Windows UI Automation подтвердил видимую карточку «YouTube_Translator Рабочая копия» и «Новая задача для YouTube_Translator». Визуальный screenshot/click-through не заявляется.
- Старый runtime ранее содержал project_tasks/sessions/artifacts (есть прошлые SHA checkpoints), теперь их нет; нынешние projects/index созданы сегодня заново до диагностики. Старые пользовательские copies/catalog не найдены в проверенных repo worktrees/backup/catalog paths; backup 1 ноября содержит только hello. Кто и почему очистил TEMP — не доказано. Нельзя считать новую копию восстановлением прежних результатов.
- Никаких проектов/копий/записей не создавали, не удаляли, не переименовывали, старую историю не подменяли. Отображение нужного проекта уже восстановлено ранее и подтверждено в настоящем окне. Ярлык не менялся; Live Send/ARM не выполнялись. Изменение на этом шаге — только запись результатов диагностики в MAP.

### Аудит GPT → ACP → GPT, 15 ноября
- При чтении GPT проверяются отдельно pin, содержимое хода и порядок относительно сохранённой границы. При подключении и последующих наблюдениях полностью прочитанный текстовый ход любой роли может связать два пересекающихся окна истории по pin, receipt, native ID, роли и SHA. Только завершённый assistant-кандидат допускается к preview. При отсутствии пересечения передача блокируется.
- Live E2E ожидает проверки существующего Main. Во время аудита локальный CDP 9222 отказал в соединении. В сохранённой передаче состояние stopped/abandoned, сохранённых подтверждений порядка после anchor — 0. Отдельный реальный текстовый тест ACP отмечен владельцем как пройденный.

### Исправление запуска — 2026-11-11
- Запуск R3 падал с `R2 hello project incomplete`: в старой TEMP hello-папке отсутствует `check_result.py`. R3 теперь допускает загрузку каталога с неполной скрытой hello-папкой, не восстанавливает файлы и не запускает старую задачу. Строгая проверка отдельного R2 сохранена.
- Проверено на сохранённом состоянии: настоящий backend загружается в DISARMED; окно `Bridge — проекты и задачи` запущено и отвечает. Физическая визуальная приёмка не заявляется. Live Send не выполнялся.

Обновлено: 2026-11-16 (**фон: pin @Cursor, chat не блокирует**). **Канон статуса/очереди.**

### Фон после @Cursor — 2026-11-16
- 👀 Bridge постоянно смотрит Main; реагирует только на новое завершённое `@Cursor`. После обнаружения в preview/grant фиксируются: message ID, текст, выбранный проект, исходный чат.
- 👀 Обычная переписка после команды **не** отменяет операцию и **не** требует tip-last на время Cursor/возврата. Возврат в GPT — по закреплённому чату; черновик composer не перезаписывается (blocked / not-attempted).
- 👀 Смена выбранного проекта после preview → cancel. Один consume → один CLI; pre-CLI сбой → `blocked`/`release_not_attempted`, не false uncertain. Успех CLI только при confirmed `result` (или text-only ACP protocol).
- 👀 Lock движка не держится на время CLI; Stop/status доступны. Replay/consent/Stop сохранены. Op `7269d9f8…` не трогали.
- ✅ Офлайн: ACP pair/cwd/readiness/auto_transfer **83 PASS**. Live E2E — только после согласия. Без push.

### E2E №2 uncertain — двойной consume — 2026-11-16
- 🐛 `7269d9f8…` / state op `df92b653…`: preview+consent ок, journal begin_send, за ~43 мс `Не разрешён этот текст/повтор ACP-пары`. Cursor/`agent -p` не стартовал; файла нет.
- 👀 Причина: `AcpCursorEndpoint` уже `consume(acp_pair.py)`, затем `CursorCliProvider` снова `assert_granted_submit` → второй consume. Защита от повторов сработала ложно.
- ✅ Фикс: после ACP-consume — `mark_acp_pair_submit_open`; CLI идёт через `assert_submit_open`. Чужой payload / повтор по-прежнему denied. Операцию не закрывали/не повторяли.
- ✅ Офлайн: `test_acp_selected_cwd`+pair 28 PASS.

### Наблюдение после подключения — 2026-11-16
- 👀 Вместо baseline/witness/ordering_unproven: при подключении ACP-пары видимые ID и хеши `@Cursor` отмечаются прочитанными; дальше только неизвестный хвост у низа чата.
- 👀 Прокрутка вверх с известным tip не запускает старые задания; повторы режутся по ID и хешу (`seen` / `baseline_ignored_payloads` / `used_payloads`).
- ✅ Офлайн: ACP pair/readiness/cwd 44 PASS; AutoTransferLivePanel 31 PASS; dist `index-D2D-i7qz.js`.

### GPT→Cursor→GPT blockers — 2026-11-15
- 👀 ACP cwd: выбранная `disposable_copy`/`hello` под `sandbox/projects` (не оригинал). Иначе `acp_pair_workspace`.
- 👀 Доставка в выбранную копию: рабочий `agent -p` execute. Text-only ACP (tools reject) — только для не-project workspace / тестов.
- 🟡 Один согласованный live E2E в копии YouTube_Translator; uncertain не закрываем/не повторяем; без push; TV_Bot/торговлю/оригиналы не трогаем.
- ✅ Офлайн: `test_acp_selected_cwd` + `test_acp_pair` (на момент blockers).

### Автопередача: простой экран — 2026-11-15
- 👀 Главный экран: GPT, Cursor, общий статус (готов / требуется действие / работает) и одна главная кнопка. Техника (baseline/journal/UUID/ACP/fingerprint/CDP, служебные кнопки) — в «Диагностика». Сырые backend-ошибки тоже там; на главном — простые слова.
- ✅ Офлайн: AutoTransferLivePanel 31 PASS; dist `index-BQaG7RAV.js`. Реальное окно Bridge открыто и проверено. Uncertain не закрывался. Live Send не запускался.
- 🚫 Проверки, согласие на одну передачу, uncertain и запрет повторов сохранены.

### ACP: протокол, закрытие uncertain и GPT baseline — 2026-11-15
- 👀 Ответ принимается только если совпали session ID и request ID `session/prompt`, `stopReason=end_turn`, а все решения — `reject-once` или `cancelled` и в протоколе нет tool event. Текстовый UUID записывается, но сам по себе успех не доказывает и не требуется, если протокол доказан. Неполный протокол остаётся uncertain. Повтор по-прежнему запрещён.
- 🎯 Отправленную uncertain-операцию закрывает отдельная кнопка: fingerprint, заметка «запрос доставлен CLI, ответ не подтверждён протоколом», второе подтверждение владельца, `abandoned`. Ответ и payload остаются. Операцию `8b81058be15346e692ee69d2a6f170c7` эта кнопка показывает, но подтверждение не нажималось: journal пользователя не изменён.
- 👀 В ACP есть «Установить GPT baseline — только новые задания». Два одинаковых чтения GPT, текущие ID и старые @Cursor помечаются прочитанными, после anchor нового задания быть не должно. Пока journal uncertain, кнопка заблокирована. CDP-baseline из ACP по-прежнему запрещён.
- ✅ Офлайн: ACP Python 56 PASS, панель и App 83 PASS. Dist `index-C20LU5SN.js`. Live Send, ARM, E2E и повтор старой операции не выполнялись. Journal операции остаётся inflight/uncertain.

### Запуск ярлыка — 2026-11-15
- 🐛 Окно не открывалось: `%TEMP%\Bridge-React-R2-hello` осталась после закрытия, а файла `BRIDGE_R2_SANDBOX` в ней не было. Защита правильно отказалась принять чужую папку.
- ✅ Восстановление только для папки с этим именем, если внутри лишь `state/`, `projects/` и сам маркер. Папка с чужими файлами по-прежнему отклоняется. Маркер возвращён в штатную TEMP-папку; `state/` не удалялся.
- 👀 Старых копий проектов в этой папке нет: не было `projects/` и `projects.json`. Рядом в TEMP другой Bridge-папки нет. Следующий запуск создаст новую hello. Live Send не выполнялся.

### Диагностика подключения — 2026-11-15
- 👀 В «Автопередаче» отдельная кнопка «Скопировать диагностику подключения». Это не отчёт проекта. Текст сразу готов для вставки в ChatGPT: время, сборка окна и dist, GPT CDP/pin, baseline и видимость anchor, ACP без запуска CLI, последняя операция без текста задания, journal, итог READY или BLOCKED и одно действие.
- 🚫 Проверка не читает DOM, не переключает окна, не ставит baseline и не пишет journal. Live Send, ARM и модель не запускались. Офлайн: 4 Python PASS и панель вместе с App, 82 React PASS. Dist пересобран (`index-VtrUWvwm.js`); уже открытое окно увидит кнопку после закрытия и нового запуска ярлыка Bridge.

## 🎯 Продуктовая очередь: цель → автономная работа → результат

### GPT → ACP → GPT: подключён офлайн, без нового live — 2026-11-15
- По явному поручению владельца один запуск Cursor Auto через cursor-dispatch (run 20261115-143052-569aa5b1) подготовил основу. Достигнут timeout 600 s; повтор не запускался. Координатор проверил частичные правки, исправил ошибки и выполнил регрессии. WIP checkpoint: work/acp-route-checkpoint/source-before.zip.
- ACP-пара подключена к backend/RPC/React: строгий новый @Cursor → точный preview → одно consent → скрытый ACP text prompt → host/journal-защищённый возврат GPT → конец. Отдельный тип exact grant; без Cursor Agent Chat/CDP и без общего ARM. Stop, denied tools, pending/uncertain, replay tombstones, source pin/target/content и запрет следующей автоматической задачи сохранены. Текстовый smoke не перезапускался.
- Baseline не сбрасывается: durable native ID/SHA witnesses привязаны к точному GPT pin и baseline receipt/anchor. При исчезновении anchor порядок может быть доказан таким witness; старый witness другой границы отвергается. Неизвестная история без proof остаётся ordering_unproven, а не объявляется новой. Polling восстановится только при реальном подтверждении порядка. Переподключение не теряет ещё не выполненное post-boundary задание.
- Офлайн цикл с mock ACP/GPT пройден, 27 React PASS, build PASS. Расширенная проверка: 201 backend PASS; старый transport-test ожидал прежний текст отказа и автоматическое создание CDP lane при выборе ACP. Формулировка восстановлена, тест проверяет отсутствие CDP-конструкции и инъекцией stale uncertain подтверждает сохранность запрета переключения; целевая регрессия PASS (всего 202 уникальные backend проверки). Дополнительно 8 host-send-gate PASS с basetemp внутри work (системный sandbox TEMP ломал Git fixture). Техника part11, отчёт docs/reports/2026-11-15-acp-pair-offline.md.
- Все 18 защищённых JSON/journal совпали с checkpoint. Рабочее окно/Chrome/Cursor не перезапускались; baseline, abandoned и пользовательские данные не менялись. Без Bridge Send/ARM/нового live/commit/push. Остаточное ограничение: при отсутствии anchor и заранее доказанного witness исторический порядок нельзя выдумать; живой маршрут пока не проверен и разрешения на него нет. ACP остаётся text-only, запросы действий/файлов отклоняются.

### ACP: отдельная проверка GPT без Cursor CDP — 2026-11-15
- Найдена действующая ошибка маршрута: get_auto_transfer_live_state вызывал CDP pair observe до проверки выбранного транспорта; React одновременно пропускал GPT auto-connect в ACP. Cursor error попадал в общий статус. Теперь ACP poll/discovery/selection не создают CDP-пару и не читают Cursor Agent Chat/pin; stale Cursor ошибки не публикуются. CDP-режим сохранён.
- Read-only GPT source проверяет профиль Bridge, точный target URL/native pin, composer, завершённость, legacy/journal и сохранённую GPT baseline. Ничего не вооружает/не записывает: только обнаруживает новый завершённый строгий @Cursor после видимой сохранённой границы, без preview/grant/отправки. Невидимая/отсутствующая граница, неоднозначность, Stop/busy и pending/uncertain остаются блокировками; парная baseline-инициализация из ACP запрещена.
- Реальный production CdpEndpoint.read(): Main pin 6af2fef3-3c7c-83ed-80c8-b1e374a3d37f подтверждён, target CB0A6992DF70F1A859E7B464F4332E6B, 2 строки, draft=0, streaming=false. ACP text-test state=complete (это ранее выполненная владельцем операция, здесь не запускалась). Сохранённая граница сейчас отсутствует в загруженном фрагменте: **NO-GO к объявлению готовности обнаружения**, без сброса baseline. Journal и все пользовательские JSON SHA неизменны. Артефакт work/acp-readiness-check/result.json.
- UI отдельно показывает GPT pin/границу, результат ACP и «Cursor CDP не требуется»; честно сообщает, что автоматическая связка GPT → ACP → GPT пока не подключена. 118 backend tests PASS, 26 React PASS, build PASS. Запущенный backend PID 14060 из основной папки стартовал 19:05:53 +05:00 до правок; новые source checks выполнены отдельным production RO probe, не hot-patch рабочего окна. После переоткрытия только Bridge загрузится новая сборка. Без Send/модели/ARM/E2E/commit/push.

### Один текстовый ACP-тест — подготовлен, не отправлен — 2026-11-15
- 👀 В режиме «Фоновый ACP» есть подготовка одной новой операции: показаны operation ID, точный текст и SHA-256. Подготовка не запускает Cursor CLI и не тратит лимит модели.
- 🎯 Отправка начнётся только после отдельного подтверждения этого ID. Запрос текстовый: команды, чтение и правки файлов просит не делать, а любой ACP-запрос действия отклоняется. Ответ принимается только если в нём есть тот же ID и `stopReason=end_turn`.
- 🚫 Старые задания не переигрываются. Повтор после запуска, ошибка и Stop становятся uncertain и сами не отправляются снова. Парная кнопка CDP при ACP остаётся выключенной. Окон и перехвата фокуса нет: процесс ACP по-прежнему скрытый и создаётся только внутри уже подтверждённого запуска.
- ⬜ Живой `agent acp` в этом этапе не запускался. `session/load` настоящего CLI всё ещё не доказан; одноразовая проверка использует только `session/new`. Проверено на mock: 7 Python PASS для подготовки и 24 React PASS. Journal/Stop/uncertain сохранены.
- 👀 Ярлык Desktop `Bridge.lnk` открывает основной `launch_react_r2.py`, а окно берёт `desktop_ui/dist`. Исходник уже показывал «Фоновый ACP» через `AutoTransferPanel` → `AutoTransferLivePanel`, но сборка dist была от 01:44 и этого переключателя не содержала. Dist пересобран 2026-11-15 17:01. В режиме ACP выбор Agent Chat скрыт и не требуется. Уже открытое окно держит старую страницу, пока его не закроют и не откроют ярлык заново. Live Send не выполнялся.

### ACP этап 1 — 2026-11-15
- 👀 Скрытый ACP-клиент умеет `session/new`, `session/load`, `session/cancel` и ответ текстом. Проверено только на локальном mock: 7 Python PASS, 23 React PASS, без модели.
- 🚫 Команды, правки файлов, вопросы и план автоматически не разрешаются. Выбор ACP в окне не вооружает отправку.
- 🟡 Успешный `session/load` у mock не доказывает, что настоящий Cursor CLI восстановит сессию после перезапуска. Потерянный ID новую сессию сам не создаёт.
- ⬜ GPT, journal, Stop, single-grant, baseline и uncertain остались на прежнем CDP-пути. Следующая подготовка одной текстовой операции описана выше; этот этап сам её не отправлял.

### Фон: свой чат читается, отправка в скрытый чат запрещена — 2026-11-15
- 👀 Точный Cursor pin читается даже из `data-keep-alive-hidden`. Видимый чат не переключается, окно не активируется. Без pin по-прежнему видна только одна открытая панель; чужой или повторенный ID не подменяется.
- 🚫 Скрытая панель — `surface=cached`. Ввод туда запрещён: текущий insert делает `focus()` редактора и забрал бы экран. Разрешение Send при cached выключено. Это не имитация фоновой отправки.
- ✅ Первое спокойное подключение GPT само записывает границу и переживает перезапуск того же pin. Смена Cursor pin границу не сбрасывает. Старые задания из этой границы не переигрываются. Новое задание после неё видно, но Send по-прежнему отдельное разрешение.
- 🟡 Если старая граница временно не в загруженном куске, уже сохранённые ID не повторяются. Незнакомый ID можно показать, но отправка блокируется, пока граница снова не видна. Незавершённая попытка, черновик и генерация границу сами не ставят.
- ⬜ Запуск прежний: ярлык Bridge.lnk, один backend, CDP Cursor только если он уже открыт с портом. Stop и запреты сохранены. Офлайн: 141 PASS (CDP/DOM/чаты) и 22 React PASS. Живое read-only чтение не перехватило фокус: GPT-вкладки читаются, у Cursor сейчас открыта одна панель и старый Bridge Test в ней не смонтирован. Скрытую отправку это не доказывает. Live Send/ARM/E2E не выполнялись. Владельцу после переоткрытия Bridge один раз оставить нужный Agent Chat; отправку не включать без отдельного разрешения.

### Пропущенный тест автопередачи №5 — 2026-11-15
- Исходный GPT ответ `573955bd-4293-4e62-af9d-e33d1cb1aab7` найден production CDP в Main: индекс 6, baseline `35e4690f-d52e-463c-9d5a-e70cd86d3516` — индекс 3. Ответ не seen/ignored/отправлен. Это не пропуск из-за слишком позднего baseline.
- Исторический отменённый user turn ошибочно давал всему GPT snapshot streaming=true при отсутствии Stop/busy. Исправлено только terminal cancelled user; cancelled assistant и настоящая генерация по-прежнему блокируют. После правки реальный endpoint: точный pin, streaming=false, тест №5 complete=true.
- В самом №5 перед @Cursor есть вступление. Строгий маршрутизатор намеренно не исполняет такой ответ; UI теперь объясняет требование первой строки всего сообщения. Старые №2–5 не пересылать. Отдельно Cursor Bridge Test сейчас cached keep-alive, а не активная панель; скрытые cached panels исключены из readiness/catalog/guards.
- 83 focused backend/closure/composer PASS, 22 React PASS, build PASS; RO production evidence и подробности: docs/reports/2026-11-15-handoff-five-diagnosis.md. Journal/lane SHA неизменны, abandoned сохранён; без Send/ARM/нового baseline/commit/push. Новые исправления проверены отдельным production endpoint, запущенное окно не перезапускалось.

### Явная инициализация baseline — 2026-11-15
- Старый connect автоматически ставил anchor последнего GPT row только в памяти; observe останавливался при его отсутствии в новом DOM. Это потеря границы, а не обязательно отсутствие первоначального baseline. GPT snapshots виртуализируются/меняются; точный потерянный ID не сохранялся. Текущий пользовательский state — прежний abandoned без baseline receipt. При RO чтении Main ещё streaming, baseline к пользовательским данным не применялся.
- Новый штатный UI: подключить пару → «Установить baseline — только новые задания» → «Готов к новым заданиям». Два свежих стабильных read, завершённый последний assistant, точные pins, idle/draft/journal/worker/grant guards. Current native IDs и @Cursor body SHA атомарно отмечаются как прочитанные; receipt/audit append-only. Старый тест №2 и его body с новым ID не переигрываются. Send grant/ARM не создаётся.
- Restart/reconnect/смена чата требуют нового явного baseline; receipts и запреты сохраняются. Missing anchor прекращает наблюдение и предлагает явную границу без автоматического rebase. Ошибка baseline не стирает подтверждённые pins. Stop/ошибка записи/pending/uncertain не снимают блокировки. Завершённый revoked auth не мешает свежим RO probes и не используется повторно.
- **104 backend/core/RPC/closure PASS**, затем **13 focused baseline/revoked PASS** с ещё одной регрессией; **21 React PASS, build PASS**. User journal/lane SHA неизменны. Отчёт docs/reports/2026-11-15-baseline-initialization.md, техника part11. Без Live Send/ARM/E2E/commit/push.
- Следующий шаг владельца: переоткрыть Bridge, подключить пару, дождаться завершённого ответа GPT и нажать baseline. Только после ready написать **новое** @Cursor задание; старый тест №2 не повторять. Реальная отправка остаётся отдельным разрешением.

### Cursor native turns: реальная read-only приёмка — 2026-11-15
- Сбой воспроизведён на живом выбранном target 610F7FBD2D4FD0580A44213335FF4403 / pin 15a1f0d2-d5a4-4471-a3f6-fce5f218a111: две completed tool cards (data-message-kind=tool, role=ai) без собственного message-id наследовали общий work-group ID. Поэтому turn_ids_missing_or_ambiguous был настоящим дублем в результате неверной классификации metadata, не отсутствием native chat ID.
- Known tool cards с native tool-call ID исключены только из диалоговых Cursor rows. Unknown tool ID/status сохраняет блокировку/busy. Настоящие duplicate human/assistant IDs по-прежнему fail closed. UI connecting отделён от dirty/unconfirmed selection: после ошибки spinner гаснет, старый preview остаётся скрытым.
- **Настоящие production CdpEndpoint.read() PASS для обоих чатов**, без mock/runner/authorize/deliver: GPT Main pin точный, 2 строки; Cursor Bridge Test pin точный, **10 уникальных native сообщений**. У обоих draft=0, streaming=false, grant отсутствует. Legacy Main unblocked, journal unresolved=0; старая попытка остаётся abandoned. Journal/lane SHA не изменились. Артефакты work/cursor-turn-check/, отчёт docs/reports/2026-11-15-cursor-native-turns.md.
- Запущенный backend PID 36180 из основной папки стартовал 00:39:33, после предыдущего panel fix 00:27–00:28: прошлое исправление действительно загружено. Новая tool-card правка проверена отдельным read-only production endpoint process; GUI-процесс не hot-patched/не перезапускался. Для загрузки нового кода в окно требуется переоткрыть только Bridge.
- **77 backend/DOM PASS, 19 React PASS, build PASS**. Нативный GUI-click-through не заявляется. Проверка подключения настоящими CDP-адаптерами выполнена, Live Send/ARM/E2E/commit/push не выполнялись. Следующий шаг: переоткрытие Bridge → read-only «Проверить чаты для нового задания»; новая передача только по отдельному разрешению владельца.

### Подключение Cursor Bridge Test — 2026-11-15
- Живая read-only причина: Cursor target 610F7FBD2D4FD0580A44213335FF4403 содержит 3 видимые main Agent Chat panels, включая выбранный native ID 15a1f0d2-d5a4-4471-a3f6-fce5f218a111. Global snapshot требовал единственный Prompt → cursor_prompt_ambiguous. Выбранный ID/target не устарел. Main target 8DB0B695455A9455782283629F9BD016 в той же проверке ok/pin точный. Cursor-exception ошибочно стирал подтверждённый GPT pin в service.
- Добавлен exact native pin scope: catalog подтверждает уже открытую выбранную панель без click; endpoint/guards/read/busy/draft и поиск Prompt/Send в существующем adapter используют один и тот же ID. Отсутствие/дубликат выбранной панели и Side Chat fail closed; без explicit pin старый глобальный ambiguity guard сохранён. GPT/Cursor статусы разделены, при ошибке Cursor вся пара остаётся неготовой к отправке.
- **103 backend/scoped DOM проверки PASS** (94+7+2), **19 React панели PASS**, build PASS. Искусственный двухпанельный click берёт только Send выбранной shell. Живых insert/click/Send/ARM/E2E нет; journal/lane SHA неизменны. Отчёт docs/reports/2026-11-15-cursor-selected-panel.md.
- Post-fix живая read-only проверка заблокирована approval reviewer usage limit; обхода/повтора не было. Настоящее окно/старый backend после правки не перезапускались. **GO к Live не заявлен**: владельцу переоткрыть Bridge → «Проверить чаты для нового задания» (без разрешения передачи) → сверить два pin. Без commit/push.

### Применение результата в основной проект — 2026-11-15
- Добавлены ResultPromotion + отдельный React-блок рядом с открытием результата (обычный и компактный режим). «Применить к основному проекту» → точная папка/список файлов/команда → «Подтверждаю перенос». Без отдельного согласия ничего не применяется; пользовательский YouTube_Translator/SubRipper не переносился.
- Только delta задачи против её baseline, не protected WIP/runtime/секреты; hash результата, source binding, scope, исходные байты и staged-конфликты проверяются снова. Git LF/CRLF учитывается только как разница представления, без merge/collapse текста. Backup с before/after bytes и durable receipt предшествует изменениям. Новые задачи сохраняют head_revision; legacy требует проверяемый Git baseline.
- Проверки основного проекта до/после через прежний host runner, без создания GPT/Cursor провайдеров. Новые ошибки → check_failed, прежние baseline failures явно показаны. Stop/сбой сохраняет interrupted и блокирует новый перенос. Отдельный подтверждаемый откат сверяет файлы/receipt/поздние переносы и не перезаписывает последующие правки. Есть открытие original через прежний app recipe с отдельным профилем.
- Дополнительная защита зависимой принятой версии: если исходного internal commit нет в оригинале, вся базовая основа должна уже совпадать. Отсутствующий файл предыдущего принятого результата блокирует cherry-pick последней задачи. Отдельный искусственный тест missing parent→родитель присутствует PASS; 9 unit path/parent проверок PASS без доступа к пользовательским данным.
- Изолированная приёмка: **64 backend PASS / 11 SKIP** (10 private Tk tests и 1 symlink privilege), **92 React PASS**, production build PASS; отдельно версии/пользовательский workflow 31 PASS до последних узких уточнений. Проверены реальный файловый перенос, checks, конфликт, staged/WIP, rollback/restart/Stop/частичная запись, недоступный baseline и новое падение. Нативный GUI-click-through не заявляется; оригиналы тестов находились только в work/.
- Канон техники docs/parts/12-result-promotion.md. Backup рабочего WIP work/promotion-checkpoint/. Без применения к реальным проектам, Send/ARM/E2E/commit/push. После переоткрытия Bridge кнопка доступна в завершённой проверенной задаче; при missing origin/старом недоказуемом baseline — понятный отказ.
- **Следующая порученная владельцем задача:** read-only исправление подтверждения Cursor Bridge Test / GPT pin в «Автопередаче», без отправок и изменения journal. Выполнить после этого слоя.

### GPT content error ≠ pin mismatch — 2026-11-15
- Доказано по коду: PinnedCdp выдавал auto_transfer_pin_unverified для любого !snapshot.ok; actual=message_content_missing был reason, не фактическим chat ID. Read-only Main target 8DB0B695455A9455782283629F9BD016 подтверждён по точному URL/pin. Исходный ошибочный turn уже не воспроизводится; его ID и гипотеза image-only **не установлены**, успешный старый snapshot тоже зафиксирован до правки.
- Разделены identity_verified/pin и content reason/messageId. Известные native DIL/media units (image/audio/video/file, обе роли) сохраняют ID с text='' / non_text; имя вложения не становится командой. Unknown missing content остаётся блокировкой действия, но диагностируется как auto_transfer_content_unverified, не ложная смена pin. Полные текстовые complete @Cursor + stable baseline/pin/grant/Stop/journal обязательны.
- 37 DOM-сценариев, 33 CDP и 81 core/catalog регрессий PASS (включая targeted уточнения). Реальный RO snapshot: identity_verified=true, точный Main pin, сообщения читаются, явных @Cursor-команд в последнем снимке нет. Исходный missing content на реальном media-turn не воспроизведён. Journal/lane SHA неизменны; без Send/ARM/E2E/commit/push. Отчёт docs/reports/2026-11-15-gpt-content-pin.md, backup/artifacts work/gpt-content-check/.
- Следующий шаг: обычное переоткрытие Bridge для нового Python-парсера, затем read-only подключение выбранных чатов. Обнаружение новых текстовых заданий проверено офлайн; реальную передачу не запускали.

### Первая попытка уже abandoned; отображение итога — 2026-11-14
- **Фактический статус изменился вне действий этого захода:** journal 4af1694b0eb544998b73bf6787898bad resolved/abandoned с 23:47:15 +05:00, lane f7d6dc2a-6852-4ab7-9dce-705bfe0127ff stopped/abandoned/error пустой. Intent/note/owner confirmation/audit согласованы, tombstones сохранены. Это заменяет прежний статус «ещё uncertain» выше по истории. Повторное завершение не выполнялось; readonly prepare отвергает уже завершённую попытку.
- Production RO verifier: выбранный native Bridge Test подтверждён, точный старый draft сохранён, payload/IDs в доступной DOM/native истории отсутствуют, idle. Никакой новой journal-отправки. Основной backend PID 25704 стартовал 23:47:02 из основной папки. Пользователь сообщил, что UI всё ещё показывает старую ошибку.
- Исправлен UI перехода: obsolete local error очищается только при authoritative abandoned этой задачи, основной статус понятный; автоматическое переподключение после завершения подавлено до явного действия/нового выбора. Это исключает немедленную ошибку reconnect из-за сохранённого draft. «Проверить чаты для нового задания» вызывает прежний read-only connect без send grant. Journal/core/ProseMirror не менялись.
- Приёмка в изолированных данных: **27 backend + 18 React PASS, build PASS**; backend prepare→confirm→abandoned→poll, frontend отдельное согласие/Stop/отказ/обновление извне/restart/no-reconnect. Journal/lane SHA совпали с началом этого захода. Живой GUI-click-through **не проверен**: Computer Use tool отсутствует, WebView без debug CDP. Настоящие записи только прочитаны; на пользовательской попытке confirm не вызывался. Отчёт docs/reports/2026-11-14-unsent-ui-completion.md.
- Следующее действие владельца: переоткрыть только Bridge для новой сборки и проверить «Попытка завершена без отправки». Старый draft сохранить/убрать вручную только перед новой независимой задачей. Без сообщений/ARM/E2E/commit/push.

### Повторное сообщение composer_changed_before_click — старая запись, 2026-11-14
- Новая попытка не обнаружена: journal содержит те же 4 rows, последняя 4af1694b0eb544998b73bf6787898bad от 20:20:43 +05:00, lane task f7d6dc2a-6852-4ab7-9dce-705bfe0127ff. Это прежняя ошибка ДО фикса readPromptText (файл 20:38:09). Основной Bridge.lnk ведёт в основной repo/launch_react_r2.py; живой Python PID 42596 стартовал 23:40:21. Runtime-модуль из памяти не извлекался; новую отправку для проверки не запускали.
- Владелец открыл Bridge Test; повторный RO CDP exact match **616/616 chars** и UTF-8 SHA совпал. Visual innerText=642 chars; общий model-reader в INSERT/CLICK исключает его из проверки текста. got — диагностический массив срезов Prompt; второго формирователя got нет. Snapshot visual draft используется только как признак черновика. Journal/lane SHA не изменились.
- Добавлена регрессия с исходной 18-P разметкой/616 символами и искусственным innerText 2 LF→5 LF, включая отказ при реальном изменении текста. UI подписывает сохранённую uncertain-ошибку ID задачи, чтобы не принимать её за новый запуск. **36 Python + 17 React PASS, build PASS**. Отчёт: docs/reports/2026-11-14-cursor-composer-mismatch.md, RO результат work/cursor-composer-recheck/result.json. Без Send/insert/ARM/E2E/завершения uncertain/commit/push. Новый UI загрузится после обычного переоткрытия Bridge.

### Завершение доказанно неотправленной uncertain — офлайн, 2026-11-14
- Добавлен отдельный двухшаговый UI: «Проверить неотправленную попытку» → «Подтверждаю: завершить без отправки». Readonly preview не разрешает отправку. Свежие native pins/target, точный draft, DOM и индексированная локальная история Cursor должны подтвердить отказ до Send (`clicked=False`, `composer_changed_before_click`); неизвестность сохраняет блокировку. Нельзя завершать при живом owner/worker/grant или другой незавершённой journal-записи.
- Подтверждение привязано к preview/state/journal/pins/evidence, живёт 120 s и не переживает restart/Stop. Запись: durable finalizing_unsent + intent/tombstones → существующий manual_resolve(ABANDONED) с CAS/Stop → stopped и audit. Ошибка/Stop между stores оставляет блокировку; восстановление только после новой проверки и подтверждения. Старые task ID/attempt ID/command ID/payload SHA остаются запрещёнными; draft не изменяется. Технический контракт: docs/parts/11-auto-transfer-offline.md.
- Проверки: **170 backend PASS**, включая 24 новых closure-теста и регрессии journal/core/CDP/catalog/RPC; **86 React PASS**, build PASS, diff-check PASS. Проверено отдельное согласие, недостаточные доказательства, pin/состояние после preview, Stop, restart, сбои обеих записей и запрет повторов. UI проверен офлайн; реальное завершение не выполнялось.
- Пользовательская task f7d6dc2a-6852-4ab7-9dce-705bfe0127ff и journal 4af1694b0eb544998b73bf6787898bad **НЕ завершены**. SHA journal и runtime auto_transfer_cdp/state.json совпали с checkpoint work/unsent-close-checkpoint-5af386bf/protected.json. Остальной WIP сохранён. Без сообщений/ARM/E2E/commit/push.
- Следующий шаг владельца: после переоткрытия Bridge проверить preview старой попытки; применять завершение только по отдельному разрешению. Перед новой независимой задачей вручную сохранить/убрать старый Cursor draft и дать новое разрешение; повтор прежнего задания запрещён.

### Cursor composer_changed_before_click — доказанная причина / фикс, 2026-11-14
- Task f7d6dc2a-6852-4ab7-9dce-705bfe0127ff uncertain; journal operation 4af1694b0eb544998b73bf6787898bad inflight. В сохранённом expected два LF между абзацами, в got пять. Точный Bridge Test Prompt состоит из 18 P-блоков: их model text соединяется в исходные 616 символов, UTF-8 SHA совпадает. Причина — innerText и визуальные paragraph separators, не подмена задания.
- Исправлен только структурный readPromptText ProseMirror в существующем Cursor insert/click helper. Пустые строки/hard breaks/inline text сохраняются; unknown structure/opaque attachment fail closed. Строгое сравнение/host grant/pin/Stop/journal/retry guards сохранены. Ни Send, ни insert в настоящем Cursor при проверке не запускались.
- Новый read helper проверен на живом DOM: exact UTF-8 match=true. SHA исходного journal и auto-transfer state до/после совпали; старая uncertain/inflight сохранена. Детали: docs/reports/2026-11-14-cursor-composer-mismatch.md. WIP checkpoint work/cursor-composer-checkpoint-dabc4254/; посторонний WIP не изменён. Без commit/push. Новая успешная отправка не заявляется; работающему Bridge понадобится переоткрытие для нового Python-кода, без автоматического повтора старой попытки.
- Узкие регрессии composer click guard + Cursor DOM: **19 PASS**. Проверены реальные лишние абзацы/пробелы/изменение текста, hard breaks/inline text, plain-text fallback, неизвестный attachment, старые textarea/remount guards. Офлайн-клики выполнялись только в искусственном Node DOM.

### Cursor CDP восстановлен / штатные ярлыки — 2026-11-14
- Причина URLError доказана: главный Cursor PID 19284 работал без remote-debugging-port, :9226 не слушался, HTTP /json/version и /json/list давали WinError 10061; существующий helper подтвердил running_without_cdp. Принудительно не закрывался. После отдельного подтверждения владельца «Cursor полностью закрыл» helper tools/start_cursor_cdp_9226.py --start обнаружил отсутствие процессов и успешно запустил текущий LocalAppData Cursor с CDP :9226.
- Read-only обнаружен workbench target 610F7FBD2D4FD0580A44213335FF4403 и 12 локальных native Agent Chat IDs, включая Bridge repository audit f7f86e38-62dc-4c9a-b7d5-53bf56fe5df1. На момент проверки active_ids=[], snapshot cursor_main_chat_missing: активная Agent Chat панель не открыта, сохранённого Cursor pin в picker нет. Transport ready ≠ подтверждённый chat pin; нужен выбор/открытие конкретного Agent Chat владельцем. Никаких кликов панелей, ввода, Send/ARM/E2E.
- По дополнительной просьбе владельца исправлены 4 существующих пользовательских Cursor.lnk на действующий LocalAppData Cursor.exe: Desktop, два пункта user Start Menu, pinned TaskBar. Добавлен только --remote-debugging-port=9226, сохранены Target/WorkingDirectory/Icon/прочие аргументы, сделано повторное чтение .lnk. Обычные запускы по этим ссылкам теперь передают флаг; новый cold-start из исправленного ярлыка ещё не проверялся. Текущий процесс уже работает с CDP после helper.
- Backup/manifest: work/cursor-shortcuts-20261114-195659/. Общесистемная ссылка ProgramData на отдельный C:/Program Files/cursor/Cursor.exe не менялась; прямые запуски exe, сторонние команды и переустановка могут обходить/пересоздавать ярлыки. Не заявляется глобальная гарантия CDP при любом запуске. Пользовательские проекты, Bridge WIP, journals и permissions не менялись; без commit/push.

### Ускорение переключения GPT — 2026-11-14
- Узкий профиль доказал повторные page CDP и background emulation: 11–12 соединений / 22–24 emulation calls на переход. Scope внутри open_gpt теперь переиспользует один connection/lease для fresh checks → navigate → fresh validation, закрывает всё в finally/ExitStack. DOM и pin не кэшируются; таймауты/шаг ожидания не сокращались. React сразу показывает «Подключается…», не ставит get_state в очередь во время подключения и не переподключает готовый source-only чат.
- Уточнена старая блокировка «Помощь с фильтром GitHub»: скриншот владельца и live DOM доказали отсутствие Stop/busy и пустой composer. in_progress был lifecycle user-контейнера, не доказанная текущая генерация. Отдельный fresh navigation_idle допускает только read-only ВЫХОД из такого source; готовность destination/Send по неполному snapshot остаётся запрещена. Никаких user turns/journal/pending/uncertain не меняли.
- Живой RO Main→readiness→Main PASS в том же owned target. Сопоставимые времена: 16.285→10.170 s и 17.703→10.445 s. Проверка после нового экземпляра каталога: 6.856→3.685 s. Это не benchmark большого размера: network/cache/нагрузка влияют; мгновенность не заявляется. Около 9 s после navigate ещё уходит на загрузку/гидратацию/validation ChatGPT. Выбран Main; hidden legacy «проверка-2» остаётся скрытой.
- 147 backend / 84 React PASS, build PASS, journal/tasks/sessions SHA неизменны. Отчёт этапов и ограничения: docs/reports/2026-11-14-chat-switch-speed.md; исходные JSON — work/chat-speed-*.json. WIP checkpoint work/chat-speed-checkpoint-bd7e13f6/ (52 файла). Без сообщений/ARM/E2E/commit/push. После переоткрытия основного Bridge загрузится обновление.

### Устаревшая «проверка-2» скрыта из picker — 2026-11-14
- Происхождение подтверждено историей MAP «Dispatcher ACK при виртуализации DOM — 2026-10-21»: точный ID `6ad72e80-cc10-83ed-999b-49a373f0f210` связан с реальным ACK-тестом и прежней uncertain-операцией. Legacy sessions содержит то же имя/ID, created_at=2026-10-21. Пользователь подтвердил отсутствие чата в аккаунте; ранее RO-навигация установила redirect на главную. Причина серверного удаления/доступа не утверждается.
- В основном runtime auto_transfer_chats.json у существующей записи установлены только picker_hidden=true и объяснение. Запись, URL, legacy history, blocked digests, journal, pending/uncertain, open_receipts и выбранный чат сохранены; остальные runtime JSON/shared journal файлы совпали по SHA. Discovery из legacy/sidebar/open tabs не возвращает скрытый pin в picker; прямой stale open отвергается. Нет глобального blacklist конкретного ID.
- 43 catalog tests PASS, включая restart/rediscovery с сохранением uncertain и receipts. Backup: `work/stale-chat-checkpoint-ba36ac58/runtime_catalog_before.json`, результат `result.json`; исходный WIP checkpoint — 52 файла. В основном уже открытом процессе для загрузки нового picker-кода нужно обычное переоткрытие Bridge. Без сообщений/CDP-навигации/ARM/commit/push.

### TV_Bot → GPT Analysis — 🧪 prep совместимости, 2026-11-14
- Синтетический `btc_market_snapshot.v1` уже был побайтно совместим: fixture Bridge = `exports/btc_snapshot_synthetic.example.json` TV_Bot, SHA `cd32ad48978c045bb2509d19fa5fa86fc9ab9031eeb4a06d3ca323f6d42cd5c2`. Второй экспортёр не создавался.
- Bridge принимает `source=synthetic|tvbot_*`; snapshot_id `synthetic-|tvbot-` + SHA исходных байтов. Preview/отправка BTC требуют ≥1 `verified` бар; закрытие по часам без `final`/`sealed` → только `unconfirmed`, send запрещён. Изменение байтов выбранного файла после preview блокирует `request_analysis`.
- TV_Bot: адаптер `btc_snapshot_from_local.py` читает существующие `data/BTCUSDT_*.json`, отбрасывает turnover/сделки, не выдумывает final/sealed, пишет только через `btc_snapshot_export.export_snapshot`. Опция `lookback_bars` (по умолчанию 64) режет хвост под лимит Bridge ≤64 KiB. Живой `BTCUSDT_240.json` сейчас даёт verified=0 → **передача настоящего снимка в GPT не готова** до появления явной finality в источнике.
- Контрольный fixture: `tests/fixtures/gpt_analysis/btc_snapshot_tvbot_controlled.example.json` (явный sealed в тестовых входах). Проверки: Bridge analysis BTC/UI/`test_gpt_analysis` зелёные; TV_Bot exporter+adapter 16 PASS. Без Live Send/ARM/E2E/commit/push. Registry/paper/сборщики не трогались.
- Перед одним GPT-only анализом: источник с явным final/sealed (или отдельное решение владельца), RO pin/composer, явное разрешение на конкретный preview.


### Одна служебная GPT-вкладка — 2026-11-14
- Раньше новый /c/ без существующей вкладки вызывал новый Target.createTarget. Теперь отдельный service_tab receipt хранит ID, доказанно созданный Bridge, и browser session GUID. Выборы выполняют Page.navigate в одном target; cold-start использует background_target helper без второго create. Пользовательские/старые tabs не перенаправляются и не закрываются; picker показывает одну строку на native pin. Исторические open_receipts сохранены.
- Оба RPC выбора используют одинаковые busy/grant/pending/uncertain/legacy guards до навигации. Потерянный create/navigate не повторяется автоматически. После навигации обязательны URL/native pin/composer/завершённость. Ошибка редиректа /c/ → / отображается явно; следующая навигация допустима только из доказанно пустой главной owned-вкладки, не из неизвестной страницы или чужого сайта.
- Живой RO результат **PARTIAL**: один target `09313C9B91900B7AB6FF249F7CE8A859`, число page targets=1 на всех 5 шагах. Main и Dispatcher setup readiness PASS с точным URL/pin/composer. `проверка-2` (`6ad72e80-cc10-83ed-999b-49a373f0f210`) перенаправляется ChatGPT на главную; причина удаления/доступа сервером не доказана. Дополнительный «Помощь с фильтром GitHub» открывается по правильному URL, но snapshot содержит последний user turn `in_progress` (до него также cancelled); draft_chars=0, native Stop/aria-busy отсутствуют. Это не объявлено успешным подключением и не считается доказанной текущей генерацией. Защита незавершённого turn сохранена; возврат Main в расширенном прогоне заблокирован этим состоянием.
- Полное «все чаты доступны» **не подтверждено**. Последний успешный preference — readiness; служебная вкладка остаётся на «Помощь…» с запрещённым переходом, сообщения не отправлялись. Journal phases resolved=3, SHA tasks/sessions/shared journal/auto-transfer state неизменны. Первый cold-start RO foreground HWND не изменился; во втором прогоне HWND изменился во время длительного теста, причина не доказана. Фокус-активаций в коде нет; строгий финальный foreground invariant не объявляется PASS.
- Диагностика `work/single-tab-live/report.json`, до исправления редиректа `report-before-redirect-fix.json`; исходный runtime catalog `catalog-before.json`. WIP checkpoint `work/single-tab-checkpoint-dc0a26b8/` (49 файлов). Runtime изменён только picker metadata (service_tab + успешный выбор), Chrome-профиль штатно запущен. Без Send/ARM/commit/push. Другие режимы/проекты не менялись.
- Офлайн: **141 backend PASS** (catalog/CDP/DOM/core/UI backend/background), **83 React PASS**. Регрессии: Main→2→3→Main в одном ID, разные пользовательские tabs, перезапуск, cold-start helper без второго create, draft/foreign origin, missing/redirected chat, lost navigate без повтора, legacy pending/uncertain до навигации. Посторонний WIP совпал по SHA с checkpoint.

### Исправление фактического GPT-переключения — 2026-11-14
- Причина: source-only подключение возвращало gpt_ready один раз, но очередной get_auto_transfer_live_state терял target/pin (Cursor engine отсутствует). При remount React мог восстановить stale Main из старого соединения раньше сохранённого owner choice. Ошибка выбора также могла исчезать после polling.
- В повторной живой проверке доказан background-блокер: SyncCdp с Runtime.enable при создании на скрытом Main завершался `CDP loop failed to start`; тот же target с enable_runtime=False и существующим background_page отвечал за ~0.4 s. Catalog probe теперь берёт renderer-local lease до Runtime.evaluate, без bringToFront/Windows focus. Провал до исправления сохранён как report-*-before-background-fix.json.
- Выбранный ключ, открытый target и подтверждённый native pin теперь раздельны. Source-only наблюдение хранится в service и read-only перепроверяет точный target/URL/pin/composer. Сохранённый выбор имеет приоритет над stale подключением; explicit пустой/неоднозначный выбор не заменяется первым чатом. Ошибка сохраняется, preview/send блокируются, возврата на Main нет. При transient RO timeout загрузки перечитывается только тот же target, без второго create.
- Живая UI-проверка выполняется в настоящей production React/WebView2 с DesktopService(is_fixture=False) и настоящим Chrome :9222, в отдельном диагностическом окне с изолированной копией настроек и журнала. Основное открытое окно не закрывалось; пользовательские tasks/sessions/journal/catalog неизменны по SHA. Main → Dispatcher setup readiness → Main → другой чат, затем отдельный перезапуск диагностического окна восстановил другой pin. URL/composer/native pin подтверждены непосредственно по CDP. Это не проверка отправки и не перезапуск основного пользовательского окна.
- Артефакты: `work/chat-switch-live-ui-state/report-1.json`, `report-2.json`; WIP checkpoint `work/chat-switch-checkpoint-3367d806/` (49 файлов). Для загрузки нового Python/UI в основном окне требуется его обычное переоткрытие. Cursor :9226 недоступен; GPT source проверяется без Cursor, полноценная передача не объявляется проверенной. Без Send/ARM/commit/push.
- Финальные UI reports: PASS/PASS; все 5 чтений после выбора/рестарта имеют visibility=hidden и owner_runtime_unchanged=true. Offline: 126 тестов auto/CDP/DOM/UI backend, затем 73 catalog/CDP/background после последней узкой правки; React 83 PASS, production build PASS. Никаких модельных отправок; source-only выбор проверен отдельно от готовности GPT→Cursor→GPT.

### Автопередача: автоматический выбор и обнаружение — 2026-11-14
- Список обновляется без кнопки: после завершения предыдущего запроса, раз в 5 секунд (15 в скрытом UI); backend TTL/single-flight, неизменный каталог не перезаписывается. Объединяются сохранённые ссылки, открытые GPT targets и доступная боковая панель; несколько вкладок одного pin остаются явно различимыми.
- Выбор/восстановление сохранённого GPT автоматически открывает только тот же native pin, проверяет composer/загрузку/черновик, без Send/ARM. Если CDP закрыт, запускается только выделенный Bridge-профиль в background/windowless, с ограничением повторных запусков. Чужой профиль на :9222 не читается. Cursor не запускается автоматически.
- Cursor выбирается по доступному локальному native Agent Chat ID. Нет поддержки отсутствующих DOM-строк, cloud/Side Chat. При потере/смене target перепривязка возможна только к тому же pin и после новой read-only проверки. Здоровое соединение сохраняет baseline и неподтверждённый preview.
- Активная передача, сохранённое незавершённое состояние и shared pending/uncertain блокируют автоматическую перепривязку. Восстанавливается выбор, но не разрешение; старые сообщения/передачи не воспроизводятся. Stop, journal, single-grant и другие режимы сохранены.
- Настоящий read-only smoke: Chrome :9222 доступен, Main `6af2fef3-3c7c-83ed-80c8-b1e374a3d37f` имеет точный pin, пустой composer, streaming=false, 2 native turns. Cursor :9226 отклоняет соединение; его живое переключение не проверено. SHA runtime sessions/catalog/project_tasks/существующих sqlite-файлов до/после совпали. Ни одной отправки.
- WIP сохранён в `work/auto-discovery-checkpoint-0f050f63/`. Изменения без commit/push. Старые описания ручного обновления/подключения ниже — история предыдущего слоя; текущий контракт в part11.
- Проверки: каталог/CDP **63 PASS** (включая TTL, профиль, закрытие/reopen, restart, pending/uncertain и сохранение baseline); весь offline auto/DOM/atomic набор **126 PASS**; соседние host gate/background/DesktopService/GPT Analysis **147 PASS** с коротким `--basetemp=work/auto-discovery-regression`; React **81 PASS**, production build PASS. Первый запуск соседних тестов в длинном sandbox TEMP: 15 failed/132 passed, ошибки временных Git/artifact путей; тот же набор в коротком пути полностью зелёный. Полноценная визуальная приёмка окна и живое Cursor-переключение не заявляются.

Это актуальная очередь развития. Владелец управляет целями и принимает результаты; Bridge организует GPT/Cursor и проверки. Нижние разделы сохраняют техническую историю, но старые сценарии не заменяют эту очередь.

### Автопередача — ✅ выбор настоящих чатов / ⬜ live-пара, 2026-11-13
- **Последняя проверка отсутствующего Main:** пользователь указал `https://chatgpt.com/c/6af2fef3-3c7c-83ed-80c8-b1e374a3d37f`. В рабочем каталоге обычного Windows-ярлыка запись уже была сохранена под названием `Main`, owner_named=true. Она не отфильтрована. :9222 был закрыт вместе с приложением — ожидаемое состояние по уточнению владельца, не ошибка. При диагностике учитывать, что TEMP внутри sandbox Codex отличается от TEMP обычного ярлыка; фактический каталог проверен в `C:/Users/Home/AppData/Local/Temp/Bridge-React-R2-hello/state/auto_transfer_chats.json`.
- Найдены/исправлены два узких недочёта: (1) после перезапуска ссылки сохранялись, но dropdown choice не восстанавливался; теперь отдельные UI preferences хранят native pins и preferred target IDs, при смене CDP target после рестарта выбор восстанавливается по однозначному pin, без авто-open/connect/grant. При нескольких tabs без однозначного preferred target выбора первого нет. (2) Полностью загруженный Main содержал image-only user turn; прежний snapshot выдавал message_content_missing. Теперь только при доказанном native user ID и image attachment такой turn представлен text='' + non_text=true; неизвестный пустой markup по-прежнему блокируется, правила assistant/@Cursor не ослаблены.
- **Реальная RO-навигация PASS:** для проверки запущен только выделенный `.chrome-bridge` штатным background/windowless helper, без обычных профилей. Main найден в объединённом списке, подтверждён его native pin; второй уже сохранённый тестовый Dispatcher setup readiness открыт в фоне, затем выбор возвращён Main. Никаких сообщений/ответов агентам, grants/ARM/E2E. Foreground HWND до/после совпал. Sessions/project_tasks/shared journal(DB/WAL) SHA совпали. Указанные старые чаты использованы только для чтения/навигации, старые uncertain/payload не повторялись.
- **Проверки последней доводки: 90 backend PASS** (66 catalog/CDP/guard + 24 DOM), **79 React PASS**, build PASS. После нового экземпляра каталога сохранён выбор Main; UI remount/regressions восстанавливают поля без подключения/отправки. Запущенное окно Bridge в этой проверке не перезапускалось; для обновлённого UI/backend владелец открывает обычный ярлык. Runtime-catalog до добавления selection сохранён в `work/missing-chat-checkpoint-39d2fb0f/runtime_catalog_before.json`; исходный WIP 49 файлов с SHA manifest сохранён рядом. Commit/push не было.
- **Последний слой: выбор чатов внутри Bridge.** Настоящие чаты — обычный вход по умолчанию; `offline:gpt`/`offline:cursor` и учебный переключатель удалены из продуктовой сборки. `OfflineAutoTransferPanel`/driver/tests сохранены отдельно. GPT-список объединяет собственные сохранённые ссылки, read-only локальные названия sessions, открытые tabs и доступную DOM-боковую панель Chrome. Не весь аккаунт, никаких внутренних API. Неизвестный чат добавляется явным названием и безопасной HTTPS /c/ ссылкой; данные переживают перезапуск в отдельном `auto_transfer_chats.json`.
- Закрытая GPT-переписка открывается через browser CDP `Target.createTarget(background=true,focus=false)`, без активации окна; открытая переиспользуется с проверкой native pin. Несколько tabs одного pin выбираются отдельными строками. Lost create result имеет durable navigation receipt, без автоматического повторного create. Это не сброс send journal. Название не используется вместо ID.
- Cursor: перечисляются конкретные native Agent Chat из загруженных sidebar rows, отдельно по окнам. Явный owner-выбор вызывает один DOM click уникальной строки и подтверждает exact native chat pin существующим snapshot; никаких hotkeys/Alt+Tab/выбора модели. Черновик/генерация/неизвестный активный snapshot блокируют switch. Side Chat, cloud `bc-*` и отсутствующие в DOM беседы пока не выбираются. Сам список чатов и его обновление не переключают панели.
- Смена выбора скрывает неподтверждённый UI-preview; явное подключение заменяет только прежнее неподтверждённое соединение этого режима. Во время busy смена запрещена. Grant/pin/Stop/shared journal/pending/uncertain/digests и существующие задачи не сбрасываются. Медленное CDP discovery не держит общий service/Stop lock; поздний initial load не затирает только что добавленную ссылку.
- **Проверки: 165 backend PASS** (целевой набор 164 + отдельная новая lock-регрессия 1), **78 React PASS**, production build PASS. Сборка проверена: учебных надписей/`offline:gpt` нет, новый picker есть. Настоящее RO discovery нового каталога: 2 GPT-ссылки из сохранённой истории и 14 Cursor rows, 12 локальных поддерживаемых. Chrome :9222 во время этой проверки закрыт — сохранённые названия видны со статусом CDP unavailable. JSON sessions SHA неизменны. Чужие чаты не открывались/не переключались в живой сессии; background-open/native click проверены на CDP/DOM fixtures, не объявляются ручной Windows-приёмкой.
- **Следующий шаг:** переоткрыть основной Bridge для нового backend/UI, обновить список и выбрать нужные чаты. Нужны доступные CDP :9222/:9226. Выбор/открытие ничего не отправляет; один будущий live-тест только после отдельного явного разрешения. Send/ARM/E2E/commit/push не было. WIP: `work/chat-picker-checkpoint-7443817a/` (47 файлов).

#### История DOM/pin-доводки
- **Последняя доводка: смена GPT-чата / message_pin_mismatch.** Ожидался новый pin `6af2fef3-3c7c-83ed-80c8-b1e374a3d37f`, а старый глобальный `querySelector('main')` читал скрытый кеш readiness-чата `6ad9065a-8d94-83ed-82dd-f713b472d8df`. В Chrome одновременно оставались 3 main, только один видимый. Дополнительно видимый редактор внутри ответа ошибочно считался composer. Это доказанный DOM scope bug, не повод сбрасывать старые защиты.
- Snapshot теперь требует единственную видимую surface, её native conversation-selection-target == URL pin, отдельный composer по `data-map-composer-conversation`/активной surface. Редакторы внутри сообщений исключены; новый `data-markdown-copy-content` поддержан как тело ответа. Настоящий foreign message внутри выбранного чата по-прежнему блокируется; ошибка сообщает expected/actual ID. Initial bind сверяет pin с выбранным target URL и отвергает навигацию между выбором и подключением. Смена уже закреплённого pin не принимается автоматически: «Отключить чаты» → новый явный выбор. Project Loop pin остаётся независимым, не переносится в новое подключение автопередачи.
- Проверки последней доводки: **89 тестов PASS** (основной целевой набор 88, дополнительный initial-bind race 1), включая две cached GPT surfaces/переключение URL/редактор ответа/foreign message/явный backend reconnect без old pin и без отправок. RO нового GPT и Cursor PASS: 4/1 native turns, stable=true, draft_chars=0, streaming=false. Для нового pin обе session-проверки blocked=false; у readiness прежние 3 запрещённых digest в каждом файле сохранены, SHA sessions совпадает. Send/ARM/E2E и commit/push не выполнялись. WIP: `work/pin-checkpoint-8c3c1fb4/` (47 файлов).
- **Следующий шаг после этой доводки:** переоткрыть Bridge, явно выбрать новое CDP-подключение; затем можно запросить отдельное разрешение на ОДИН новый тест. Работоспособность реальной отправки не объявляется подтверждённой read-only проверкой. Журналы/pending/uncertain не очищались.
- **Текущий слой: DOM-совместимость исправлена.** Вынесен `auto_transfer_dom.py`: ровно один видимый editable GPT composer (старый ID и актуальный ProseMirror); роли `data-conversation-role`, native selection/search message IDs; повторные токены одного ID в search-атрибуте сводятся к одному, конфликт ID/разных сообщений отвергается. Header-текст не подмешивается в тело. Состояние `data-talvt-turn-state`/streaming учитывается. «Загрузка более ранних сообщений» не является сообщением или самостоятельным доказательством готовности; при наличии настоящих native turns это только флаг загрузки старого края истории, не новый tail/anchor.
- Cursor: структурно различается основной Agent Chat и Side Chat; два основных Prompt → fail-closed. Живой ID доказан согласованными `data-glass-agent-id` панели+shell и `data-sidebar-file-drop-editor-agent-id` редактора; tab ID проверяется дополнительно, если tabpanel является предком (портальные панели не обязаны им быть). Роли human/ai нормализованы. Без ID/при конфликте/смене выбранного чата — блокировка. Никакого выбора первого Prompt, текстового fingerprint вместо ID или переключения панелей.
- Распознаётся только пустой ProseMirror `<p><br class=ProseMirror-trailingBreak></p>`: его синтетический innerText newline не считается черновиком. Реальные пробелы/текст/другая структура не очищаются. Никаких DOM-записей.
- **Проверки: 83 backend PASS** (33 DOM/CDP, 50 старые offline/grant/Stop/pin/journal/background). Настоящий RO snapshot двух targets PASS: GPT pin `6ad9065a-8d94-83ed-82dd-f713b472d8df`, 4 native turns; Cursor pin `f7f86e38-62dc-4c9a-b7d5-53bf56fe5df1`, 1 assistant turn. ID уникальны, по два снимка стабильны, streaming=false, draft_chars=0. Реальные два Prompt одновременно не создавались — этот случай проверен fixtures.
- **История безопасности сохранена:** выбранный Dispatcher setup readiness имеет старые запрещённые digests (по 3 в двух sessions); текущие состояния RO — manually_checked / ok, это не разрешение новой отправки. Общая SQLite содержит только resolved (abandoned=2, ok=1). SHA sessions и существующих DB/WAL до/после чтения совпал. Журналы не открывались через write/reconcile API, блокировки не снимались. Старые payload не использованы. WIP checkpoint: `work/dom-checkpoint-d80fd352/` (45 файлов).
- **Следующий шаг:** переоткрыть только Bridge для загрузки нового Python-модуля; для одного будущего live-теста нужны новая явная проверка/разрешение владельца (предпочтительно отдельный тестовый GPT-чат). DOM-блокеров у текущих targets нет, но Send/ARM/E2E не запускались и не объявляются проверенными. Commit/push не было. Другие режимы/проекты не менялись.

#### История первого CDP-слоя
- **Первый CDP-слой:** существующие ChatGPT/Cursor CDP-отправщики подключены через отдельный pinned transport. React: «Настоящие чаты (CDP)» → поиск открытых targets → read-only наблюдение → preview НОВОГО завершённого `@Cursor` → одно owner-разрешение → Cursor → один отчёт GPT → конец. Старый учебный режим сохранён. Открытие режима и подключение ничего не отправляют.
- Native turn IDs, baseline anchor, два стабильных завершённых снимка, точный текст/pin/target в разрешении; неизвестный Cursor chat ID/DOM блокирует запуск. Общий SendJournal, legacy sessions, host-bound grant только CDP, Stop, deadline, restart/uncertain и запрет повторов сохранены. CLI/Project Loop не получают разрешение автопередачи. Модель и проект не выбираются. JS каждого действия перепроверяет pin атомарно; bringToFront/OS focus не используются.
- **WinError 5:** в старых журналах отказ atomic rename подтверждён; воспроизведён на отдельном Windows-файле с handle без FILE_SHARE_DELETE. Исходный процесс-держатель не установлен. Исправление только сохранения: уникальный sibling temp + fsync + до 8 ограниченных replace-retry при winerror 5/32/33, без удаления/сброса оригинала и без повторов модельных вызовов. Применено к ProjectLoopStore save/artifacts и state автопередачи. Формат/логика проектного цикла не менялись.
- **Проверки: 143 backend PASS**, включая новые CDP/DOM fixtures, Windows-handle reproduction, прежние single-grant/Stop/restart, DesktopService и GPT Analysis; **74 React PASS**, production build PASS. Настоящие адаптеры подключены в коде, но офлайн-прогоны подменяют transport; реальных сообщений, ARM, Live E2E, commit/push не было. Контрольная копия WIP: `work/auto-cdp-checkpoint-36762574/` (36 файлов); не затронутые слоем файлы проверены SHA.
- **Предыдущая оценка до DOM-проверки:** доступ к :9222/:9226 был ограничен средой; затем подключение проверено вне сетевого sandbox, и Cursor поднят helper по отдельному разрешению. Актуальный RO результат выше. Техника: `docs/parts/11-auto-transfer-offline.md`. Обычные Project Loop и GPT Analysis не переписывались.

#### История первого офлайн-слоя
- Цель уточнена: один точный адресованный промпт GPT → выбранный Cursor → отчёт обратно GPT → конец операции. Никакого выбора новых задач/проектов, следующего автоматического раунда или замены Project Loop / GPT Analysis / компактного вида.
- Найдены CDP-адаптеры ChatGPT/Cursor, фоновый CDP и legacy marker relay. Переиспользованы SendJournal и InstanceLock, без изменения их правил. Наблюдатель произвольных новых GPT turns не готов: Dispatcher reader требует ACK собственной отправки. Cursor CLI умеет модель/сессию, но это не выбор конкретного чата/именованного агента; @Sol не объявляется поддержанным.
- Добавлены `auto_transfer.py`, учебный driver, отдельные DesktopApi RPC и React-вход «Автопередача» в том же окне. Только два искусственных mailbox, запрет реальных адаптеров и pin в backend. Preview показывает тело/SHA и адреса; одно process-local согласие на одну пару ≤10 минут. Учебное разрешение не регистрирует live grant, ARM не включается.
- Строгий header `@Cursor` на отдельной первой строке; тело сохраняется точно. Только новые assistant turns после baseline/floor и два одинаковых завершённых снимка. Коррелированный завершённый отчёт Cursor, durable source ID/SHA, pending до доставки, Stop по operation ID, uncertain без повторов, отсутствие grant после рестарта. Ни обсуждение, ни отчёт с маркером не запускают следующее задание.
- WIP из 29 файлов сохранён в `work/auto-transfer-checkpoint-84aa107f/` с SHA manifest. GPT Analysis/адаптеры/host gate/компактная панель не изменены. В существующем backend добавлены только lazy offline service, RPC и teardown; исходные обработчики остальных режимов сохранены.
- Новые проверки: **36 backend PASS**, **70 React PASS**, production build PASS. Только искусственные сообщения, без CDP/CLI/Live Send/E2E/commit/push. Расширенная регрессия НЕ полностью зелёная: старые `test_task_consent` периодически падают на WinError 5 при atomic replace `project_tasks.json.tmp` → `project_tasks.json`; подтверждено журналами из `work/auto-regression-ee6df8ab/` и `work/auto-consent-e3cfca0f/`. Старое хранилище этим слоем не исправлялось. Отдельная найденная ошибка статуса Stop во время доставки исправлена и покрыта новым тестом.
- Осталось: вручную открыть «Автопередача» и проверить учебный экран. Настоящие чаты не подключены; следующий технический слой — read-only observer и доказуемый выбор GPT/Cursor chat с общими live host-grant/journal gates. Реальная передача и отсутствие перехвата фокуса в игре не проверены. Контракт — `docs/parts/11-auto-transfer-offline.md`.

### Компактный проектный режим — 🧪 offline, 2026-11-13
- Проверено по коду: ProjectLoopRunner уже передаёт GPT → Cursor → host-check → GPT, с single-grant и остановкой при расширении плана. Chrome использует фоновую CDP focus emulation без активации окна ОС, Cursor — CLI. Новая реализация обмена не добавлялась.
- «Компактно» в существующем React-окне: выбор проекта, цель, крупные GPT/Cursor, текущая фаза/задача, Stop. История и логи открываются отдельно; полный вид сохраняется. Preview, разрешение и расширенный план используют прежние обработчики. Переключение вида/перезапуск UI не запускают задачу и не выдают разрешение.
- Сохранены WIP (24 файла с SHA manifest в `work/compact-checkpoint-eb8ceba5/`), pin, single-grant, Stop, journal, uncertain. Защищённые файлы checkpoint не изменены; GPT Analysis, провайдеры, backend и торговые проекты этим слоем не менялись.
- Приёмка: 64 React PASS; 41 backend PASS (`test_task_consent`, `test_host_send_gate`, `test_cdp_background`), production build PASS. Только fake transports/offline; реальных GPT/Cursor-запросов, ARM, Live E2E, commit/push не было.
- Осталось: открыть обычный Bridge → «Компактно», проверить размеры/читабельность и кнопки. Поведение фокуса в настоящей игре и модельный цикл не проверены этим этапом; live требует отдельного разрешения. Техника — `docs/parts/10-compact-workflow.md`.

### GPT Analysis — 🧪 отдельный офлайн-каркас, 2026-11-13
- **Текущий слой: три блокера исправлены, только offline-приёмка.** WIP из 17 файлов сохранён в `work/analysis-blockers-checkpoint-cbebb065/` с SHA manifest. Общий `live_enabled` удалён; одно согласие теперь связано с operation ID, pin, snapshot ID/SHA и точными UTF-8 байтами preview. До согласия readiness сообщает `can_confirm`, не разрешение отправки. Никакого process ARM; реальных отправок этим этапом нет.
- Поддержан существующий `btc_market_snapshot.v1` только с `source=synthetic`, без запуска/изменения TV_Bot. Строгие TF/grid/cut UTC+unix/OHLCV/verified/unconfirmed/gaps/unknown fields и sidecar SHA. Проверенные и неподтверждённые свечи не смешиваются. Готовый искусственный экспорт скопирован побайтово в fixtures, SHA `cd32ad48978c045bb2509d19fa5fa86fc9ab9031eeb4a06d3ca323f6d42cd5c2`; exporter и источник читаются только RO.
- Общий парсер bare JSON / один fenced json применяется и перед shared journal confirmation, и перед archive. Чужой текст/несколько объектов/повреждение/неверные ID/SHA/лишние поля отклоняются. Stop/restart/idempotency/общие blocked-digests сохранены. Для временного Windows file-sharing в исследовательском state добавлен ограниченный повтор только atomic rename, без повторного provider call; постоянная ошибка сохраняет durable pending.
- Для точных байтов только GPT Analysis принудительно использует TXT без CR/LF-нормализации и с тем же operation UUID в инструкции/имени. Обычный проектный режим сохраняет прежние настройки упаковщика. Параметр упаковки не даёт разрешения отправки: host-grant по-прежнему обязателен.
- Приёмка текущего слоя: **144 backend PASS**, включая BTC/ответы/ошибки atomic rename, Stop/restart/host gate/обычный DesktopService и старый attachment ACK; **53 React PASS**, TypeScript/Vite build PASS. SHA контрольной копии WIP (17 файлов), exporter+его synthetic JSON+sidecar (3 файла) и действующих пользовательских journals/catalog/tasks (3 файла) проверены, неизменны. Временный WinError при записи state воспроизведён и закрыт bounded retry только локального rename; повторов провайдера нет. **GO к запросу разрешения на один GPT-only тест** с synthetic BTC. Перед отправкой — RO-preflight настоящего Chrome/pin/composer/journals и явное согласие на показанный preview. Реальный E2E/ARM/сообщения/commit/push не выполнялись; HEAD `7bcb316`.
#### История предыдущих offline-слоёв (до устранения трёх блокеров)
- **Второй слой: React + отдельное разрешение подготовлены, live закрыт.** Вход «Анализ GPT» → Windows JSON chooser → исходный SHA-256, hash/точный текст запроса и выбранный UUID pin → одно host-подтверждение → исследовательский архив. Оригинальный JSON только читается; всё ещё только synthetic-схема, TV_Bot не подключён. Предыдущий WIP сохранён в `work/analysis-ui-checkpoint-8a6e9fa1/` с SHA manifest; не сбрасывался и не коммитился.
- Добавлены `AnalysisAuthorization` и host-регистрация только из `DesktopService.request_analysis`; тот же `bound_submit`/`LiveSendGuardProvider`, точный payload/pin/snapshot/operation, один send, срок и revoke. Execute/Cursor запрещены. Реальные adapter/attach/phase gates не принимают offline-grant. GPT-only RO readiness повторно использует CDP/exact-pin/auth/draft проверки, не проверяет Cursor; проектные требования не ослаблены.
- Shared `SessionStore.chrome_begin/finish` сериализует анализ с проектной задачей; own pending допустим только в активной внутренней проверке exact host-операции. Чужое изменившееся состояние не перезаписывается. Stop/ошибки/restart сохраняют pending/uncertain и не восстанавливают разрешение. Архив UI отдельно в `state/gpt_analysis/`; самостоятельный `gpt_analysis_offline/` сохранён. Одно подтверждение request_id не создаёт повторный вызов.
- В production `BridgeAnalysis.live_enabled=False`, нет UI/RPC/CLI/env-включения: даже при готовом Chrome backend откажет до регистрации grant/создания провайдера. Fake transport доступен только явной инъекцией конкретного offline-класса в тестах и явно подписан в UI. Реальных отправок, ARM и E2E не выполняли; окно/живой CDP не проверялись. До одного live-теста нужны отдельное разрешение владельца, RO-проверка настоящего UI/чата и scoped допуск одного synthetic-preview.
- Приёмка второго слоя: 84 backend PASS (`analysis_ui_backend` + исходный `gpt_analysis` + `desktop_service` + `host_send_gate`); после усиления expiry/phase gate повторно 25 профильных PASS. React 52 PASS, TypeScript/Vite build PASS. Проверены отказ/смена pin/изменение source и импортированных байтов/idempotency/Stop/ошибка/перезапуск/pending/чужая uncertain/expired grant/потеря backend-связи. Только offline unit/компонентные проверки, без настоящего окна/модельного E2E. HEAD остаётся `7bcb316`, commit/push не делались.
- Запрос владельца: GPT-only исследование подготовленных снимков, без обязательного Cursor. Первый этап ограничен искусственным JSON; настоящий TV_Bot не читается и не подключается. На старте Git чистый, HEAD `7bcb316`; существующих незакоммиченных изменений не было. Этот этап — без commit/push.
- Добавлен `GptAnalysisOffline` отдельно от DesktopService/ProjectLoopRunner/React: preview исходного файла → явное одноразовое **офлайн**-разрешение → один встроенный искусственный ответ → отдельный research-result. SHA-256 точных байтов/текста, operation/snapshot ID и pin связаны; изменения содержимого/выбора и просроченный token блокируются. Реальный провайдер отвергается и при создании, и при вызове; существующий host_send_gate не изменён.
- Изолированный атомарный analysis-state, lifetime lock, pending перед тестовым вызовом. Ошибка/Stop после начала → uncertainty без повтора. Restart не восстанавливает разрешение, pending/uncertain остаются блокирующими. Существующие sessions можно передать только для RO-проверки; никакого chrome_checked/снятия blocked. Тот же snapshot ID/SHA повторно не используется. Research-result сохраняет ID/SHA/pin и проверяется по хешу при чтении.
- Технический контракт: [part09](docs/parts/09-gpt-analysis-offline.md). Проверено: 32 PASS в `tests/test_gpt_analysis.py` + 5 PASS targeted отрицательных `test_host_send_gate.py` (direct/forged/large-without-grant/Cursor-without-grant/direct-phase). Только искусственные данные/провайдер, без Live Send, ARM и модельного E2E. Продуктовый GPT-only readiness пока не определяется: стандартный проектный режим по-прежнему требует Cursor.
- История первого слоя выше сохранена; его авторизация/readiness/UI подготовлены вторым слоем. Реальный допуск остаётся закрытым до отдельного решения владельца. Экспорт/схема/очистка настоящего TV_Bot остаются вне этого этапа.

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

</details>
