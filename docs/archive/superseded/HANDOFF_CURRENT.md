> **Неактуально.** Это ноябрьский исторический снимок. Передача работы — [DEV_HANDOFF.md](../../../DEV_HANDOFF.md). Фактическое состояние — [MAP.md](../../../MAP.md). План — [plan.md](../../../plan.md).

## Продуктовый UI проектов — 2026-11-02

Main root/branch прежние. Normal R3: user_projects_only, без выбранного hello; demos/history отдельно readonly. Catalog register больше не сбрасывает selection. New task editor чистый + begin_task, тексты сохраняются drafts перед switch/preview, project/draft/preview binding проверяется backend. Рабочие копии originals не меняют; Git WIP не копируется (warning), root/local instruction files учитываются отдельно. Нет first24 scope; bounded context/instruction priority, plan narrows actual files.
Архив/restore проектов/tasks persistence; только task record delete, project delete отложен. Folder picker+path, friendly name/profile, штатный title/frame, компактный UI, details/logs отдельно. Human plan purpose/result/risks/TZ instruction; results short. Static checks честные, legacy noop не используется/не затирается. Cursor IDE history не восстановлена — новая сессия/task, внутри task resume сохранён.
Backend135 regression,13 additional catalog/context (перекрытие),34 targeted login/consent/workflow (перекрытие); React33/build. Real WebView DOM smoke fake models/new fixtures, no sends/ARM, original bytes preserved + restart tested; финальный evidence в MAP. Не считать Live E2E/мышью/скриншотом. Несохранённые keystrokes после аварии не обещать; drafts сохранённые проверены. show_login только явная кнопка и verified profile, startup всё ещё background. Stop/journal/pin/uncertain не снимались. Старый hello не повторять. Без push/merge.
Дальше пользовательский визуальный review после обычного restart. Канон MAP; part08; docs/reports/2026-11-02-user-project-workflow.md.

## Main identity + Chrome background — 2026-11-02

Старый экземпляр снова открывался: PID8600 sandbox, main/old имели общий AUMID. Main ID теперь Yan.DS.BridgeMain, header «Bridge · основной». Desktop Bridge.lnk property обновлена и прочитана обратно, .lnk backup сохранён work/shortcut-main-identity-1793610471536302300. Старый процесс не закрывали, старую папку/ярлыки не удаляли.
Startup/reconnect теперь сворачивает только verified .chrome-bridge; при ошибке не connected. Real RO reconnect before/after minimized, GPT auth/draft0/replies5, no sends/ARM. Evidence work/chrome-reconnect-background-20261102/result.json. Visible→minimized доказано offline, живой Chrome уже был minimized. 30 offline +6 launcher (пересекаются),25 React/build. Native WebView DOM smoke fake transport PASS: work/launch-consent-ui-7bb7038d/result.json, main header/consent/Stop/blocker. Не live и не физическая мышь.
Screenshot-задача пользователя про YouTube Translator ошибочно назначена hello. Не отправлять и не запускать old hello. Нужна disposable-копия C:/Dev/DS/YouTube_Translator через актуальный UI. Без push/merge. Канон MAP.

## UI разрешения — 2026-11-02

Причина старого экрана доказана: открытый Bridge PID15696 из старой sandbox, тогда как Desktop Bridge.lnk правильный. Launcher раньше подхватывал любое одноимённое окно. Теперь проверяет PID/точный launcher path и знает новый title. Старую копию не изменяли/не закрывали.
Preview в main: «Разрешить и запустить» → существующее task-scoped request_plan; процессный ARM не включается, Cursor ждёт отдельного одобрения плана. No extra send-confirm. Real WebView2 DOM smoke с fake transport PASS, production service/guards, sends0, Stop revoke, additional blocker visible/disabled. Evidence work/launch-consent-ui-c605d843/result.json. 40 backend +5 launcher (пересекаются),25 React/build passed. Физические клики/скриншот/live не заявлять.
Пользователю: закрыть старое окно Bridge, открыть Desktop Bridge, preview → «Разрешить и запустить». Старые hello/uncertain не повторять. No push/merge. Report docs/reports/2026-11-02-ui-live-permission.md; очередь MAP.

## Текущий слой — consent и cold start (без новых live sends)

Канон очереди MAP. Штатный R2: read-only Chrome bootstrap при GUI startup, task-scoped GPT planning consent, отдельное одобрение плана перед Cursor; process ARM=false. Новый код проверен offline, НЕ Live E2E. Не выдавать прежний TXT PASS за приёмку нового workflow. Выбранная R3-копия сохраняется при рестарте; старый выполненный hello заблокирован.
Реальный cold bootstrap: :9222 down → отдельный .chrome-bridge → точный авторизованный pin, composer0, minimized, foreground755 samples / один HWND. Warm postflight5 ответов, no sends/ARM. `work/cold-start-final-readonly-20261101/result.json` содержит также последующий screenshot timeout; это НЕ ошибка GPT connection. Postflight рядом. Снимок собственной minimized data-страницы timeout20s; Windows/game capture не делали. Не обещать Cursor CLI native desktop screenshot: IDE Browser и self-hosted computer-use — другие возможности.
Отчёт: docs/reports/2026-11-01-task-consent-cold-start.md. Техника: part07. Старые uncertain и single-shot hello НЕ повторять. Без push/merge. UI вручную на экране в этом слое не проверен, React тесты отдельно.

## Background TXT UI E2E — актуальный PASS

Один новый owner-approved synthetic disposable цикл действительно завершён через production React/WebView DOM-кнопки: task b8f0fdf4-8904-4811-81d6-71c7c3629a90 complete; обе TXT READY/ACK ok; настоящий Cursor Auto1 создал только txt_ui_result.txt; host exit0/TXT_UI_CHECK_OK; GPT complete; UI показал завершение. Native Chrome весь тест minimized, bounds не менялись, foreground HWND не менялся, запрещённых activation calls0. Сам тестовый WebView minimized/focus=false. ARM=false finally, old hello/main history/sessions/seeds unchanged. Evidence work/txt-ui-background-e2e-20261101/result.json. **НЕ ПЕРЕЗАПУСКАТЬ single-shot или hello**.
Убран backend native-visible gate/bringToFront/restore. Новый scoped reentrant background_page использует CDP focus emulation для renderer, без Windows/tab activation; readiness/send/ACK/reply обёрнуты, cleanup finally/Stop. Новые pin-вкладки background=true. UI только поясняющая строка; никаких новых кнопок/архитектуры. 125 offline+40 connection (перекрываются),18 React/build passed; no push/merge. Существующее старое основное окно не перезапускали, чтобы не красть фокус: новый код при обычном restart Bridge. Launcher по-прежнему DISARMED. Подробности docs/reports/2026-11-01-background-ui-e2e.md; очередь MAP.

## TXT readiness — предыдущий снимок после f64efd3

Реально доказано: у текущего ProseMirror нет id/testid; probe теперь находит unique semantic textbox. React очистил input.files, но v3 TXT был загружен: actual composer card READY=true/cardCount1/inputHits[] в work/txt-single-card-proof-20261101.json. Две stale карточки теперь fail-closed (ранний риск ложного PASS закрыт). Readiness требует настоящую карточку, точное имя, нет progress/error, 2 settled reads; текст/история не PASS.
Только собственные синтетические карточки v2/v3 убраны из draft, файлы и журналы сохранены/SHA journals unchanged. По текущему новому разрешению v4 UI прошёл start→preview→confirm, затем FAIL activation hidden **до upload/Send**, task28cda3cf-8136-40c8-84f8-ac2968ad306c, Cursor0, ARMfalse. После никакой повторной отправки. Полного E2E нет; следующий блокер активация Chrome. Техника docs/reports/2026-11-01-txt-readiness-cdp.md; очередь MAP.

## TXT UI acceptance — 2026-11-01 (предыдущий снимок)

Ян явно разрешил новый v3: task4a8ae6a5-e483-4bed-86c4-bf02166c8b12 UNCERTAIN **upload_ready**, не доказанно visibility. Меню/chooser/set_file пройдены, insert/Send/Cursor=0; ARM=false, история/hello/sessions неизменны. После uncertain нет повторов. RO probe показал composer_scope_missing; добавлен modern ComposerLayoutRoot-* root по контракту send adapter и regression без form. Исправление только offline, полного PASS нет. Evidence work/txt-ui-e2e-20261101-v3. Старые 3s ошибки без phase не приписывать visibility как установленный факт.

Продолжение: guarded menu-only WebView smoke PASS, 3s timeout не воспроизведён. Добавлена точная фаза ошибки TXT (last_phase), 32 offline +13 targeted checks (перекрывающиеся наборы) passed. Новый v3 live процесс отклонил auto-review до старта: нужен новый прямой owner consent после старого UNCERTAIN. v3 не запускался, старые журналы не снимались. Не запускать live по повтору прежнего промпта без разрешения. MAP — канон.

После 39d300c: устранена доказанная причина неотрисованного меню в minimized/hidden Chrome (restore текущего CDP window + visible/stable viewport); выбор upload item точный, без substring fallback. Upload-ready теперь требует settled chip в composer, а не просто input.files, проверяет имя/размер/progress. Menu-only smoke из настоящего WebView прошёл; реальный GPT upload этими правками ещё не подтверждён.
Реальные React DOM-кнопки start→preview→confirm отработали с real providers. Первый task dec06be2… FAIL до Send (hidden); финальный 689c1587-114b-4a2d-98ba-b1b80d7a45e6 UNCERTAIN: Runtime.evaluate visibility read timeout 3.02s, 0 executor/нет файла. После uncertain остановка, ARM=false, никаких повторов. Старый hello/история/sessions сохранены. UI helper — настоящий WebView/React, не OS mouse, screenshot не получен.
Одноразовые scripts `work/txt_ui_e2e_once_20261101*.py` НЕ перезапускать. Новый uncertain в work/txt-ui-e2e-20261101-v2/sandbox/state. Канон очереди MAP, детали docs/reports/2026-11-01-txt-ui-e2e.md.
Финальные проверки: 120 offline passed / 2 CDP-fixture deselected; отдельно 2 CDP local-HTML chooser checks passed ранее. React/архитектура без правок.

## TXT review — 2026-11-01 (предыдущий снимок)

Main root тот же. TXT integration `a5fade3` уже была выполнена Auto; дополнительно закрыты permissive substring ACK и Stop/pin guards chooser. Production runner/provider проверены с offline transport, pending journal пишется до upload; uncertain блокирует следующий prompt.
Новый task 242ec5d4-ba0c-4b4a-8c71-7fe2f1d03256 — FAIL до upload/insert/Send (меню файлов), executor=0. Прежний Page.bringToFront восстановлен после неудачного изменения при ревью; исправленный вариант live НЕ повторялся. ARM=false, старый hello сохранён. Не запускать single-shot script повторно.
Основной Bridge.lnk реально запустил main root, финальный startup seq106/PID23792; SHA истории задач неизменён. После дополнительной проверки и одобрения второго прямого запроса удалён только старый .lnk; обе резервные копии и все папки сохранены. На Desktop один Bridge.lnk.
Проверки: широкая серия 210 passed + 1 устаревший test_preview_drift_rejected[check] (менял fallback вместо per-project binding); тест исправлен, повторная серия 36 passed. Ранее отдельно 2 новых TXT runner tests passed; 18 React tests/build passed. Native GUI click не проверен. Подробности: docs/reports/2026-11-01-txt-integration-audit.md; очередь только MAP.

## Основная версия после консолидации — 2026-11-01

Канон: C:/Dev/DS/ChatGPT_Cursor_Bridge, branch codex/bridge-react-r1. Desktop Bridge.lnk, Python3.12 pythonw + launch_react_r2.py, DISARMED. Кодовая база 4d9f9fb; только docs о консолидации добавлены локально, без push/merge.
Backup: C:/Dev/DS/_backups/ChatGPT_Cursor_Bridge/consolidation-20261101-034028; Git all refs bundle, WIP, root/R2, настройки/логи/профили/ярлыки/hello проверены. Старые worktree и ярлыки не удалены. Прежний R2 worktree detached 4d9f9fb.
Runtime оставлен по прежним путям (TEMP/Bridge-React-R2-hello и ~/.cli_chat_dispatcher), не чистить TEMP. Сохранённый hello complete НЕ перезапускать. Backend DISARMED/Stop/история проверены из main; 15 React tests/build passed. Chrome :9222 с перенесённым профилем авторизован. Native Stop click не заявлять проверенным, UI tools отсутствуют. См. MAP.

## R2 usability — 2026-11-01

Актуальные изменения: persistent drafts, короткая история, безопасное удаление записей, копирование отчёта/всех логов; устранён искусственный 5s wait CDP close (offline 5.014s → 0.0003s).
49 Python service/R2 + 12 React passed/build passed; предыдущие CDP/export 41 Python + 10 React passed. Новых live циклов/ARM не было. Backend hello PASS остаётся; ordinary working projects всё ещё не подключены, sandbox scope сохранён. UI tools недоступны: screenshot/native clipboard/визуальную скорость не выдавать за проверенные. См. MAP.

## Live hello result — 2026-11-01: PASS (production backend)

Task 2f7a5894-f5a0-4651-a418-da9cea6f0af1: GPT execute → real Cursor Auto (1 round) → exact hello_dispatcher.txt → host check exit0/HELLO_DISPATCHER_CHECK_OK → GPT complete. Scope valid. Hard600s/2rounds. Runtime result: work/r2-live-20261031-235927-4de5dfb9/result.json under C:/Dev/DS/ChatGPT_Cursor_Bridge.
Owner explicitly authorized this single cycle. ARM reset; safe R2 relaunched. No further cycle/send authorized automatically; do not repeat old uncertain or rerun now-complete hello sandbox. This was backend E2E, not native UI-click acceptance; UI tools absent. See MAP for canon.

## Final RO preflight — 2026-10-31

Пустой реальный composer подтверждён через :9222; exact test /c/, auth, 5 ответов. Новый общий draft gate закрывает false GO в backend/CLI. 78 Python + 8 React passed, build passed; только fake providers в регрессиях.
Infra GO; Live Send остаётся DISARMED. Общий E2E NO-GO до native UI smoke обновлённого R2: UI tools сейчас недоступны, старый процесс не перечитал Python/сборку. Пользователю переоткрыть R2; далее проверка connected/DISARMED/Stop без Send. Не повторять uncertain, не ARM и не запускать цикл автоматически. Код см. MAP.

## R2 safety closure — 2026-10-31

Актуальная копия: `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/bridge-react-r2-fix`, branch `codex/bridge-react-r1`. См. MAP и part05.
70 Python + 7 React passed, build passed. Safe real launcher DISARMED; backend/factory/provider gates + legacy digest guards. No product Live Send, no push/merge.
Native WebView открыт, real/DISARMED + hello подтверждены AX. Только prepare нажата; user Escape остановил UI до наблюдения preview/disabled confirm. Не объявлять этот кусок native приёмки закрытым.
:9222 connection refused в elevated Windows probe доступной среды; нужен тестовый CDP и read-only preview smoke, затем новое явное разрешение на E2E.
Cursor Auto один run timeout 600s, координатор завершил правки. Старые uncertain не менялись.

## Диагностика insert timeout — 2026-10-29

- Task 341aa899: причина исторической задержки 2s **не доказана**. Доказан и исправлен дефект _submit: внутренний TimeoutError ошибочно маркировался внешними 3s; baseline воспроизведён offline за 0.0s с сообщением про 1s.
- Добавлены opt-in DEBUG timing-метки без текста/JS/URL. Отмена ожидания не откатывает уже начатый JS; поздний ответ после outer timeout не считается успехом. Send budgets/ACK/insert_js/uncertain не изменялись.
- 95 offline passed / 1 skipped. Read-only: noop 31ms; state 125ms; существующий op SHA совпал с task, submitted=false, черновик есть; uncertain fingerprint неизменён. Точный reader innerText дал 1970 символов вместо 1921 — отдельный кандидат на проблему сериализации переносов, НЕ доказанная причина тайм-аута.
- Отчёт: [docs/reports/2026-10-29-cdp-insert-timeout.md](../../reports/2026-10-29-cdp-insert-timeout.md). Ни Send/insert, ни повторов payload, ни нового live-цикла не было. Auto дал частичную правку до timeout; координатор завершил ревью/проверки.

---

## Полная live-приёмка hello — UNCERTAIN, 2026-10-29

- Новый запуск через реальный UI «Проектная задача», просмотр контекста и ручное подтверждение владельца. Task `341aa899-19f1-49d3-9930-e0f3051b4afd`; одноразовый проект `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/disposable-live-projects/hello_20261029_89e4bb13`.
- Остановлен на первом Chrome coordinator turn: `phase=insert`, `CDP result lost (budget=2.00s); refuse retry (CDP call timed out after 3.00s)`. Отправка/получение GPT НЕ подтверждены. Контекст всего 1921 символ: прежняя гипотеза про единственную причину в большом 70k пакете этим не подтверждается.
- Фактически: state=needs_user; executor_count=0; host checks не запускались; hello_dispatcher.txt отсутствует; отчёт результата GPT не передан, подтверждения complete нет.
- Новый uncertain сохранён. Исходная операция 79fa370d и её payload не повторялись; новый цикл после ошибки не запускался. Код Dispatcher и чужой WIP не менялись.
- Диагностика: `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/disposable-live-projects/acceptance_result_20261029_341aa899-19f1-49d3-9930-e0f3051b4afd.json`.
- Один текущий блокер: отсутствие подтверждённого ответа CDP на вставку даже маленького сообщения. Следующий шаг — узкая offline-диагностика insert/CDP timeout; не объявлять причину доказанной и не просто повышать timeout без проверки. Любой новый live-цикл требует нового согласия; uncertain автоматически не снимать.

---

## Read-only подключение — этап закрыт, 2026-10-29

После ручного нажатия пользователя результат проверен через настоящий UI Dispatcher (не mock):
- На вкладке «Чат»: «Выбранный Chrome-чат проверен. Сообщения при подключении не отправлялись», «Проверено 21:57:53. Можно отправлять» и «Сейчас: Подключено — можно отправлять».
- В «Настройки → Техническое → ChatGPT: технические действия» виден полный Conversation ID `0000c001-0000-4000-8000-00000000c001`, совпадающий с выбранным Dispatcher setup readiness. Панель показывает шаг 4/4.
- Вместе с ранее увиденными списком из 3 разговоров, явным выбором тестового чата и доступной кнопкой в небольшом окне read-only сценарий принят. Исправление кода `85d7b00` уже в origin/ai/cli-chat-dispatcher.
- В этом завершении не было Send/insert/новой попытки uncertain/изменений кода. Старые 56 offline + 51 native GUI тестов не повторялись без изменений.
- Закрыт только этап подключения. Полный живой GPT→Cursor Auto→checks→GPT цикл НЕ подтверждён и требует отдельного согласия; старые uncertain/digests по-прежнему не повторять.

---

## Приёмка подключения и исправление — 2026-10-29

- Причина преждевременного отказа установлена по коду и UI: metadata URL вкладки уже мог содержать /c/, пока Runtime page state ещё был about:blank. restore сразу вызывал connect и пропускал наружу AdapterAmbiguity; повторно ожидал только RuntimeError с текстом про composer. ID созданного target терялся.
- Исправлено: ограниченное read-only ожидание загрузки, точный created target id, проверка живого conversation ID и composer; about:blank никогда не ready, чужой ID/login/потеря target останавливают подключение. Ошибка CDP lookup не разрешает fallback.
- Отключён обход списка по сохранённой локальной истории. До подключения поле сообщения и дублирующая подсказка скрыты, сохраняется введённый текст; список и основная кнопка помещаются в 960×620. Полные ошибки сохранены для диагностики, основной текст ограничен.
- Cursor Auto run 20261029-163209-bce9502d завершился timeout 600s; частичный diff проверен и доведён координатором. Результаты: 56 offline passed; 51 native GUI passed на private desktop с fake providers и изолированным clipboard. Это НЕ live provider цикл.
- Реальный UI новой версии: обычная «Подключиться» показала список из 3 разговоров вместо восстановления сохранённого чата; выбран Dispatcher setup readiness (0000c001-0000-4000-8000-00000000c001). Список и «Подключить выбранный чат» видимы в обычном небольшом окне. Последнюю кнопку нажал пользователь; до наблюдения результата Computer Use остановлен физическим Escape. Финальный live статус/ID на экране НЕ подтверждены.
- Send/insert не выполнялись, старые uncertain/digests не снимались и не повторялись; личные разговоры не открывались. Чужие model_prefs.py и _tmp_run_ux_tests.ps1 сохранены.
- Пользователь явно разрешил коммит и push только в ai/cli-chat-dispatcher; merge запрещён. Следующее действие: посмотреть итоговый статус read-only подключения, не нажимая Send. Полный GPT→Cursor→GPT цикл по-прежнему не подтверждён.

---

# Handoff — CLI Chat Dispatcher, 2026-10-28

Это переносимый снимок. План — [plan.md](../../../plan.md). Фактическое состояние — [MAP.md](../../../MAP.md). Передача работы — [DEV_HANDOFF.md](../../../DEV_HANDOFF.md). Сначала README, plan и MAP; техника — [docs/TZ.md](../../TZ.md). Не использовать этот файл как текущую передачу.

Активная папка/ярлык/ветка — в MAP. Цель: `project_loop` (GPT Chrome координирует → Cursor Auto правит → мост возвращает context/tests/diff). **Stage0 закрыт:** ACK floor 0.35s проверен offline; docs/TZ/parts заведены; engine/UI цикла ещё не реализованы. Следующий этап — stage1 по MAP.

`model_prefs.py` — чужой незакоммиченный WIP, исключать из коммита. `_tmp_run_ux_tests.ps1` не трогать. Не удалять sessions.json/журнал uncertain. Старый спорный текст не повторять. Live Send / push/merge — только по явной просьбе.

Полный снимок всех проектов: [HANDOFF_2026-10-28.md](C:/Dev/DS/ChatGPT_Cursor_Bridge/HANDOFF_2026-10-28.md). Cursor читает локально; GPT в Chrome нужно прикрепить файл/вставить текст.

Stage1 core реализован и проверен:36 offline tests. API prepare_project → ProjectLoopRunner.run(approved=True); ProjectLoopStore отдельный, .read_artifact reports. Все preexisting dirty read-only, default согласие False, executor ошибки не считаются успехом, provider deadline ограничен watchdog. Следующий слой — UI stage2 по MAP. Реальные Chrome sends не запускались.

## Актуализация 2026-10-29: реализация project_loop

Stage0 `170fafd`; core `00e2809`. Stage2 UI закончен координатором после таймаута Cursor Auto. Все49 native GUI tests проходят на private desktop с fake clipboard/provider/temp HOME. В том числе полный fake cycle, один consent, cancel/late preview, stop, восстановление restart без отправки, изоляция обычного черновика, выбор/повторный показ сценария и legacy.

Новый контроллер `cli_dispatcher/project_ui.py` подключён к app/ux; scope и testcmd — в Параметрах проверки. Context + provider/core API — в docstrings. Фактические отчёты сохраняются в project_tasks.json + artifacts рядом с sessions, полное содержимое не хранится в публичном status JSON.

ВАЖНО: пользователь общается в Chrome во время разработки. Никаких real Send/CDP/desktop capture без отдельного разрешения. Следующий шаг — только явно согласованная живая приёмка на отдельном разговоре. Не повторять старые uncertain. Чужой model_prefs.py и helper по-прежнему исключены из коммитов. Нормальный GUI пока не перезапускали — ярлык нужно открыть штатно снова.

Safe GUI tests: `python tools/run_dispatcher_native_tests.py tests/test_project_loop_ui.py tests/test_cli_dispatcher_ux_native.py`. Буфер обмена изолирован тестовой подменой, desktop не переключается. Никаких данных пользователя/моделей реальных провайдеров в этих проверках.

Итоговая регрессия:86 offline passed / 5 opt-in skipped;49 native GUI passed на private desktop. Прямой официальный Cursor Node runtime найден и авторизован (status), команды edit передаются без CMD expansion; host tests без видимой консоли. Старый source-text тест подсказки заменён поведенческим guard-тестом. Живой Send не выполнялся.

## Живая приёмка 2026-10-29 — остановлена, НЕ пройдена

- Пользователь подтвердил отдельный прогон в `Dispatcher setup readiness` и ручную проверку прежней операции. `chrome_checked` сохранил запрет исходного digest.
- Preflight выявил ASCII-only классификацию: UTF-8 русские MAP/ТЗ/HANDOFF исключались как binary. Исправлено `36198e9`: Cursor Auto + ревью координатора; 32 целевых offline теста прошли. WIP model_prefs.py/helper неизменны.
- Новая попытка task `79fa370d-13ce-43de-8312-7b08faefc66e`: phase=insert, CDP evaluate timeout/drop при budget=2.00s. `needs_user`/`uncertain`, executor_count=0, host checks не запускались. Не считать живой цикл работоспособным.
- Повторной вставки/отправки не было. Последующее read-only подключение тоже не удалось: `CDP loop failed to start`; доставка/черновик не подтверждены. Новую uncertain-блокировку не снимать автоматически.
- Следующее: пользователь проверяет, появился ли текст/черновик задачи в выбранном тестовом чате; затем диагностика CDP/insert без повторения старого payload. Не трогать обычные чаты.
- Runtime-отчёт: `C:/Dev/DS/ChatGPT_Cursor_Bridge/work/dispatcher-live-acceptance/result.json`. Полный автоматический прогон UI при этой попытке не проверялся: использован существующий ProjectLoopRunner напрямую.
