# Автопередача

Актуальная архитектура на 2026-11-24: единственный источник команд — расширение Chrome и Native Messaging. Старый polling, Anchor, ServerFloor и Network Listener удалены. Git хранит откат, это не второй маршрут. GitHub Issues не подключён. Текст ниже — история прежней CDP-пары; текущее состояние берётся из MAP.md, этапы — из plan.md.

# Автопередача: одна пара сообщений, CDP и учебный режим

План этапов — [plan.md](../../plan.md), фактическое состояние — MAP.md.
Это дополнительный транспорт, не Project Loop. Описания прежнего возврата GPT ниже
не отменяют новое решение владельца: локальный отчёт в отдельном окне автопередатчика.

## Актуальная доставка ответа (17 ноября 2026)

### Monotonic-метрики подключения и scoped reuse

`connection_trace` оборачивает один вызов auto_connect, ничего не пишет на диск.
`measured_lock` отдельно учитывает ожидание service/catalog locks. `stage` подавляет
двойной учёт вложенных этапов с одинаковым именем. Время CDP endpoint construction,
DOM и observation может быть вложенным: суммировать все поля нельзя. dom_wait
включает существующий polling после навигации; таймауты не уменьшались.
Свежий snapshot readiness передаётся observe только в том же Python-вызове;
между poll/authorize/execute DOM не кэшируется. Перед выполнением остаются все
существующие свежие проверки. При rebind того же pin old boundary доказывается
по новым DOM IDs; preview/grant/pregrant не переносятся. Неподтверждённый порядок
или другой pin не позволяют новую инициализацию границы при восстановлении.
Метрики доступны get_connection_timing и в copy_auto_transfer_diagnostics. READY
подтверждается отдельным diagnostic RPC по актуальному trace; общий React RPC
для мини-окна использует два requestAnimationFrame и точный pin/target match.
Это измеряет доставку/отрисовку интерфейса, а не разрешает действие. В фоне rAF
может задержаться; отсутствие ACK остаётся null. Визуальную корректность метрика
не доказывает. Тесты: test_connection_speed.py, connectionTiming.test.ts и target
regression AutoTransferLivePanel.test.tsx. Реальные до/после ещё не замерены.

В обоих production engine автопередачи завершённый ответ сохраняется целиком в
`return_text` и history, с `gpt_return_status=local_only`. Возвратная GPT-нога не
создаётся; прежний insert остаётся только для legacy/offline регрессий.
До обращения к Windows сохраняются complete и статусы attempted. Только текущий
переход завершения вызывает `result_delivery.deliver_result`; ни constructor,
ни восстановление, ни чтение истории, ни poll его не вызывают. При crash между
записью и доставкой автоматического повтора нет, доступно ручное копирование.
Helper использует существующий clipboard helper с точным read-back и отдельный
скрытый PowerShell NotifyIcon (без пользовательского окна/активации/Send).
Clipboard/notification ошибки независимы; notification submitted означает приём
вызова Windows, фактический показ зависит от системных настроек уведомлений.
OS-вызов выполняется вне engine lock; разрешение уже снято, ответ сохранён.
React показывает «Ответ агента», явное предупреждение о замене буфера, ручное
копирование точного ответа и отдельные статусы доставки, в том числе после restart
без GPT target. Старые journal, pin, baseline и другие режимы не мигрируются.
Тесты: test_result_delivery.py + production ACP/CDP tests с подменой OS-границ;
React проверяет раскрытие, отсутствие автокопирования при mount и независимые ошибки.

## Явная граница новых заданий (baseline)

### Этап 1: отдельное представление, без второго управляющего контура

`TransferWindowHost` создаётся launcher-ом в том же процессе. Оба native окна
получают один DesktopApi. Повторное открытие сериализовано lock; закрытие мини
отменяется и заменяется hide. Poll-thread создаётся один раз при явном open,
продолжается при hide/minimize, вызывает прежний get_auto_transfer_live_state.
Мини-React опрашивает лишь get_transfer_window_state (deepcopy кэша), не CDP и
не observer. Большое окно с mini_window_available не монтирует LivePanel.
Открытие/закрытие/сворачивание не дают согласие и не вызывают Stop. Согласие на
конкретный preview идёт через прежний start_* RPC; UI защищает повторный клик
после успешного RPC, а серверные guards остаются окончательной проверкой.
Текст отчёта и ответ копируются существующим clipboard UI helper. Открытие
после completion запрещено отсутствием такого пути: только пользовательский
open RPC вызывает show/restore; focus=False/on_top=False при создании.
Навигационная защита WebView2 применяется к обоим окнам. Закрытие главного окна
закрывает и скрытое мини-окно; обычный shutdown владельца backend не менялся.
Интеграция не мигрирует рабочие файлы, journal, pin, baseline или доставку.
Проверки: test_transfer_window.py, TransferMini.test.tsx, App.test.tsx.

Первое безопасное подключение пары само записывает границу текущей истории.
Это не grant на Send и не ARM. Кнопка «Установить baseline — только новые задания»
остаётся ручным обновлением границы, если автоматическая запись невозможна
или владелец хочет заново пропустить уже видимые задания.

initialize_auto_transfer_baseline сверяет выбранные GPT/Cursor pins, legacy guard,
journal, состояние engine/worker/grant, отсутствие draft/генерации. Два свежих
GPT read должны совпасть; последняя строка — завершённый ответ assistant.
Pending/uncertain/blocked/paused_restart/finalizing_unsent не сбрасываются и не
дают инициализировать baseline. Завершённый revoked auth не используется повторно.

Атомарно сохраняются observation_baselines receipt (pins, targets, anchor ID,
время, skipped native IDs и SHA текущих @Cursor bodies), append-only audit и union
seen/baseline_ignored_payloads. Сырые тексты в receipt не пишутся. Текущие команды
уже считаются историей и не становятся preview — в том числе существующий тест №2.
Игнорируемый baseline payload не может быть повторно подготовлен с новым message ID.
Used payloads/abandoned IDs/history/journal не удаляются.

После успешной записи наблюдение получает эту границу и показывает «Готов к новым
заданиям». Новое @Cursor после неё по-прежнему требует прежний single-pair grant.
Если сохранённый anchor временно исчез из загруженного DOM, уже сохранённые ID не
повторяются. Неизвестный ID может стать preview, но Send остаётся запрещён, пока
граница снова не видна в том же снимке. Неоднозначность показывается текстом, без
переноса границы и без отправки. Ручное обновление baseline по-прежнему пропускает
всё, что сейчас загружено.
GPT pin не стирается только из-за потери observation anchor.

Перезапуск и повторное подключение того же GPT pin восстанавливают последний receipt
и не записывают новую границу поверх задания, пришедшего после неё. Смена Cursor pin
эту границу не сбрасывает. Другой GPT pin получает свою первую границу. Разрешение
Send после перезапуска не восстанавливается.
Stop и сбой записи не публикуют новый ready; записи pending/uncertain остаются
блокировкой. Работа идёт с загруженным DOM выбранного чата, не всей историей аккаунта.

## Выбранная native Cursor-панель

Внутри Cursor роли ai у tool-карточек не считаются ответами диалога:
`data-message-kind=tool` + native `data-tool-call-id` — отдельная activity metadata.
Они могут наследовать общий work-group message ID и не включаются в rows.
Не-completed/неизвестный статус сохраняет busy, отсутствие tool ID блокирует
snapshot. Уникальность обычных human/assistant native IDs не ослабляется.

Для explicit Cursor pin snapshot_js('cursor',pin) берёт ровно одну main shell
с этим data-glass-agent-id, включая data-keep-alive-hidden. Совпадение ID
проверяется до чтения. Скрытая shell читается как surface=cached и не становится
видимым чатом. Ввод и Send в cached shell запрещены: существующий insert вызывает
focus редактора. Без pin по-прежнему читается только одна видимая панель;
отсутствующий или повторенный pin не заменяется другим чатом. choose_cursor
сначала проверяет уже открытую выбранную панель read-only.

## Cursor ACP рядом с CDP

ACP source readiness изолирована в `cli_dispatcher/acp_readiness.py`. Backend выбирает
её до создания/observe CDP-пары. Catalog refresh принимает include_cursor=False;
legacy/direct connect RPC в ACP также не выбирают Cursor Agent Chat. GPT проверяется
production CdpEndpoint по точному target URL/native pin в известном Bridge-профиле.
Journal читается SQLite mode=ro, baseline/seen/used/abandoned остаются неизменными.
Read-only источник публикует ID нового строгого завершённого @Cursor без grant.
Кнопка «Скопировать диагностику подключения» в том же разделе вызывает
`copy_auto_transfer_diagnostics`. Она читает сохранённые JSON, journal в режиме
SQLite `mode=ro` и список вкладок CDP. DOM страницы не читается, baseline и journal
не записываются, модель и отправка не запускаются. В текст не попадают payload,
переписка и секреты. Итог один: READY или BLOCKED, плюс одно действие.
Подключённая ACP-пара (`acp_pair.py`) использует существующий pair engine:
точный preview (source native ID/payload SHA/GPT pin/destination acp:bridge), одно
согласие на 10 минут, одна скрытая текстовая ACP-операция и один возврат отчёта GPT.
Отдельный AcpPairAuthorization регистрируется только backend start_acp_pair_live;
общие CLI/Project Loop/grant не разрешаются. Journal сохраняет обе попытки, source ID
и использованный payload фиксируются до действия; перезапуск/uncertain не продолжаются.
GPT return проверяется существующим CdpEndpoint и exact host-bound grant. Stop остаётся
доступен во время операции; смена транспорта/чата при активной/незавершённой паре запрещена.
Текстовый ACP-smoke отдельный, его успех не является разрешением парной передачи.

`observation_order.py` использует сохранённый anchor или точный post-boundary witness
(native ID, SHA текста, GPT pin, anchor ID и receipt ID). Witness из другой/старой
границы, изменённый/незавершённый turn не подтверждают порядок. Сам ещё не выполненный
witness-command остаётся кандидатом, а reconnect не записывает его в seen до consent.
Исчезновение anchor без witness не делает неизвестный ID новым. При ordering_unproven
ничего не готовится/отправляется; read-only polling может восстановиться, когда снова
появится доказательство порядка. Автоматически граница не переносится. В режиме ACP
её ставит отдельная кнопка `initialize_acp_gpt_baseline`: два одинаковых чтения
выбранного GPT, последнее сообщение — завершённый assistant, без Cursor CDP.
Текущие ID и тела уже написанных @Cursor помечаются прочитанными. Проверка
принимает границу только если после anchor нет нового задания. CDP-инициализация
пары из ACP по-прежнему запрещена. Legacy seen/ignored/used/abandoned сохраняются.
Регрессии: tests/test_acp_pair.py, test_acp_readiness.py, ACP/CDP/catalog/core/closure,
test_host_send_gate.py и AutoTransferLivePanel. Только offline, не live-приёмка.

ACP — отдельный транспорт Cursor, не замена GPT CDP. Выбор хранится как `cdp` или `acp`.
По умолчанию остаётся CDP. ACP запускается прямым процессом без окна терминала и не
переключает видимый чат. `session/new`, `session/load` и `session/cancel` есть.
Успешный `session/load` у mock не считается доказанным восстановлением настоящего CLI:
`acp_resume_verified` остаётся false, а потерянная сессия не заменяется новой сама.
Запросы на команды, правки файлов, вопросы и план отклоняются. Живая парная кнопка
при выборе ACP не вооружается. Отдельная подготовка `prepare_acp_live_test` показывает
один новый operation ID и фиксированный текст без запуска процесса. `start_acp_live_test`
принимает только `consent=true` и этот же ID, пишет его в общий journal, создаёт
скрытую `session/new` и отправляет текст один раз. Успех — только protocol binding:
тот же session ID, request ID `session/prompt`, `stopReason=end_turn`, решения
только `reject-once`/`cancelled` и ни одного tool event. Текстовый UUID сохраняется
как свидетельство, но сам по себе не делает ответ успешным и не требуется, если
протокол доказан. Неоднозначный ответ остаётся uncertain; повтор запрещён.
`stopReason` и решения пишутся в попытку. Отправленную uncertain-операцию закрывает
только `prepare/confirm_acp_delivered_closure`: fingerprint, заметка «запрос доставлен
CLI, ответ не подтверждён протоколом», `manual_resolve(abandoned)`. Ответ и payload
не удаляются, повтор не разрешается. Без consent journal не меняется.
Отмена подготовки до запуска ID не расходует. Настоящий CLI в проверках не вызывается.
Journal, Stop, single-grant, baseline и uncertain прежнего CDP-пути не меняются.

PinnedCdp передаёт тот же pin во все snapshot guards и composer helpers;
read/busy/draft и INSERT/CLICK/Send lookup относятся к одной выбранной shell.
Глобальный adapter вне этого маршрута не меняется. GPT и Cursor подтверждаются
раздельно: cursor error не стирает уже подтверждённый GPT pin, но парная готовность
остаётся false до полного успеха. Неоднозначная панель не разрешает отправку.

## GPT: identity и содержимое сообщения

После URL/активного conversation scope/composer и проверки foreign message pin
snapshot помечает `identity_verified=true`. Ошибки содержимого возвращают этот pin
отдельно от reason и по возможности native messageId/role. `PinnedCdp` различает
`auto_transfer_pin_unverified` и `auto_transfer_content_unverified`; второй отказ
тоже запрещает выполнение вложенного действия. Один лишь identity_verified не
разрешает Send: необходимы ok, читаемые native rows, pin, grant и остальные guards.

Header/DIL units ищутся в пределах ровно одной роли и native ID wrapper. Известные
img/video/audio/file attachment допускаются для обеих ролей с пустым text и
non_text=true; заголовок/имя вложения не превращается в текст команды. Пустой явный
текстовый контейнер тоже не является заданием. Неизвестная отсутствующая разметка,
неоднозначный/отсутствующий ID, foreign pin и незавершённость остаются fail-closed.
Наблюдатель рассматривает только complete assistant rows без non_text и с явным
первым заголовком @Cursor. Baseline/двойная стабильная проверка/owner grant сохранены.

## Завершение GPT-возврата с потерянным ACK (`c0b81727…`)

Тот же `UnsentClosure` / `prepare_auto_transfer_unsent` + отдельный `consent=True`.
Это не «отправки не было»: journal-нога GPT `inflight/uncertain` после `paste_and_send`,
Cursor-нога `resolved/ok`. Закрытие пишет `abandoned` + `return_text`, не `not_attempted`,
не повторяет Send/CLI и не меняет успешную Cursor-запись. Кнопка UI:
«Закрыть незавершённую попытку». Применяется только к проверенным ID из
`GPT_RETURN_ACK_CASE`. Живое закрытие — только после отдельного подтверждения владельца.

## Завершение доказанно неотправленной Cursor-попытки

`auto_transfer_close.UnsentClosure` реализует два RPC-шага: readonly prepare и
отдельный finish с одноразовым process-local preview ID и `consent is True`.
Preview истекает через 120 s и привязан к SHA состояния, fingerprint journal-записи,
выбранным native pins/target и свежим доказательствам. После перезапуска нужен новый
preview и новое подтверждение. Разрешение отправки/ARM не создаётся.

Принимается только журнал отказа `composer_changed_before_click`, `clicked=False`,
однозначно связанный через command ID/raw source/payload SHA с uncertain task и
его owner_consent/consume. Живой owner PID или другая незавершённая journal-попытка
блокируют завершение. Выбранные GPT/Cursor pins должны совпадать с journal.

Production verifier читает ровно выбранную native Cursor shell/Prompt через CDP,
не выбирает первое поле среди нескольких чатов. Точный model text должен совпадать
с payload UTF-8. История дополнительно читается из локальной Cursor SQLite в
read-only транзакции по индексированным composerData/bubbleId ключам этого pin;
неизвестная/не загруженная история, busy, совпадение payload/IDs → отказ.
Закрытый/несмонтированный чат должен быть открыт владельцем; панели не переключаются.
Это проверка доступных DOM и локальной истории, не серверное подтверждение Cursor.

Finish повторно читает доказательства, состояние и pins. Перед journal-записью
атомарно сохраняет `finalizing_unsent`, intent и tombstones исходного command ID,
task ID, journal attempt ID и payload SHA. Затем вызывает существующий
`SendJournal.manual_resolve(ABANDONED)` с CAS fingerprint и Stop-check внутри
SQLite-транзакции. Fingerprint исключает только updated_at, который штатное
crash-reconcile обновляет для уже-uncertain rows. Исходные payload/error остаются.

Последний шаг сохраняет stopped/closure_outcome=abandoned и audit event с intent,
ссылкой на journal-note и подтверждениями владельца. Сбой/Stop между двумя stores
оставляет finalizing_unsent: ни Stop, ни перезапуск не превращают его в ready.
Восстановление требует свежей проверки и отдельного подтверждения; уже abandoned
journal признаётся только с тем же intent/note и повторно не завершается.
Повтор старых ID/текста запрещён после перезапуска. Черновик не трогается.
Новая независимая задача требует нового разрешения и пустого Cursor Prompt.

## Автоматическое обнаружение и переключение (текущий контракт, 2026-11-14)

### Одна служебная GPT-вкладка

Производительность open_gpt: один operation-scoped page CDP/background_page lease
для source guard, navigate и последовательных fresh probes. ExitStack обязательно
снимает lease/закрывает соединение при успехе и ошибке. Сами DOM/pin/composer/rows
всегда читаются заново; кэширования готовности и auto-repeat navigate/send нет.
navigation_idle — только fresh guard выхода из source при отсутствии живых Stop/
busy и черновика. Старый lifecycle user turn сам по себе не доказывает генерацию;
это не ослабляет требование завершённого snapshot для destination/разрешения Send.

Актуальное open_gpt не принимает пользовательский target из dropdown во владение.
Каталог хранит service_tab: target_id из собственного Target.createTarget ответа
(либо background_target штатного cold-start helper), browser WebSocket GUID и
navigation receipt. При совпадающем browser session используется только этот ID.
Если вкладка достоверно отсутствует, создаётся одна новая; unknown create blocks
повтор. Старые open_receipts сохраняются; старые/пользовательские tabs не удаляются.

Выбор другого native pin выполняет ровно один Page.navigate в owned target,
под background_page lease. До навигации проверяются профиль, journal/busy/legacy
guards DesktopService и отсутствие черновика/незавершённого ответа. Legacy picker
RPC делегирует тому же guarded пути. Никаких Target.activateTarget/bringToFront.
После Page.navigate проверяются точный URL, native pin, composer и streaming.
Acknowledged навигация отличается от lost response: при lost повтор navigate
не делается, допускается только RO подтверждение фактического target.

Redirect /c/ID → / считается ошибкой, не успешным соединением. Для следующего
явного выбора можно покинуть только доказанную пустую, полностью загруженную
главную страницу в том же owned target. Поле ввода должно быть единственным и
пустым, Stop отсутствовать; неизвестная страница/другой origin блокируются.
В списке одна строка на native conversation ID; пользовательские tabs — только
источник названий/ссылок, а не кандидаты для перенаправления.

Уточнение состояния source-only: selected_gpt_key — намерение UI, opened_gpt_target_id —
реальный открытый target, confirmed_gpt_pin — последний подтверждённый native pin.
DesktopService сохраняет эту привязку между polling вызовами даже без Cursor engine;
RO snapshot повторно проверяет URL/native pin/composer именно этого target. Ошибка
сбрасывает подтверждение и блокирует preview/send, но не выбирает Main и не очищает
журнал. У парного engine ошибка наблюдателя также инвалидирует подтверждение;
неподтверждённый preview перепроверяется перед показом готовности.
При первом восстановлении React предпочитает catalog.selection старому connection;
пустой сохранённый выбор означает отсутствие выбора, а не fallback на Main.
При transient timeout загрузки повторяется только RO probe того же target до deadline,
ни Target.createTarget, ни отправка не повторяются. Сохранение preference происходит
после доказанного native pin, а grant после рестарта отсутствует.

Catalog probe подключается с enable_runtime=False и использует существующий
background_page до Runtime.evaluate. Runtime.enable внутри конструктора может
зависнуть на скрытом renderer, ещё до получения lease. Focus emulation локальна
renderer и не активирует native окно/вкладку; finally снимает lease. Это относится
только к RO-проверке picker, не меняет протоколы отправки других режимов.

React опрашивает каталог последовательно: 5 секунд после ответа, 15 в скрытом UI;
состояние наблюдателя — раз в 1.5 секунды. На backend refresh_auto имеет TTL и single-flight,
catalog не записывается при неизменной metadata. Stop не ждёт блокировки каталога.
Ни polling, ни выбор чата не вызывают authorize/start/deliver.

Выбор dropdown / восстановление preference вызывает auto_connect_auto_transfer_chats.
Чаты можно выбрать независимо: один GPT открывается и проверяется без Cursor;
обоих endpoints достаточно только для read-only baseline-наблюдения новых сообщений.
Перед перепривязкой проверяются durable state и общий journal. Active/grant,
pending/uncertain/paused_restart/blocked запрещают автоматическую смену. Здоровая
пара с теми же exact targets сохраняет baseline и unapproved preview; другая пара
отбрасывает только прежнее неподтверждённое соединение. Новый grant всё ещё нужен.

Каталог проверяет владение :9222 выделенным Bridge-профилем до чтения targets/sidebar;
проверка кэшируется только на browser WebSocket GUID. При закрытом CDP выбранный GPT
запускает существующий start_bridge_chrome(background=True,windowless=True), не чаще
раза в 30 секунд. Основной Chrome не читается/не активируется. Авторизация не обходится.
Native pin, уникальный composer, отсутствие черновика/streaming подтверждаются после
открытия. Видимый login показывает needs_login, незавершённый DOM — loading.
Потерянный результат create сохраняет receipt: повторного create нет.

Закрытый target может быть открыт заново только по тому же сохранённому native pin;
несколько замен требуют точного выбора. Cursor выбирается по native ID доступной
боковой панели; автоматически не запускается. Cloud/Side Chat и отсутствующие строки
не поддержаны. Исчезнувший Cursor показывается недоступным, при возвращении того же
native pin восстанавливается read-only подключение. Сообщения за время отключения
не воспроизводятся: reconnect задаёт свежий baseline. После complete/Stop нет
самостоятельного запуска следующей передачи.

Ниже сохранены детали предыдущих ручных этапов; их кнопки обновления/подключения
заменены текущим автоматическим сценарным входом.

## Найденные существующие механизмы

- `bridge/engine.py`: marker relay, dedup и SendJournal. Чередует стороны;
  его bootstrap/продолжение не подходят для наблюдения только новых адресованных заданий.
- `bridge/send_journal`: durable pending/inflight/uncertain, tombstones и crash recovery.
  Переиспользован без изменения. Учебный журнал изолирован от настоящего.
- `desktop_lock.InstanceLock`: защита каталога от конкурентных экземпляров.
- CDP ChatGPT/Cursor уже есть, OS focus/mouse/keys не нужны по их контракту.
  `background_page` использует renderer-local focus emulation, не активацию окна ОС.
- Dispatcher reader привязывает ответ к ACK собственного outbound. Он не является
  наблюдателем произвольных новых сообщений главного GPT-чата.
- Cursor CLI поддерживает `--model`, `--list-models`, `--resume`; это выбор модели/сессии,
  не маршрутизация в именованного агента `Sol`. Cursor CDP привязан к Electron target;
  корректность выбора конкретного чата ещё надо доказать отдельно.

## Контракт офлайн-слоя

`OfflineMailbox` — только два искусственных адреса `offline:gpt`, `offline:cursor`.
Никаких реальных провайдеров, CDP, CLI, clipboard, файлов проекта или ARM.
`OfflineAutoTransfer` принимает только точный тип этих mailboxes, без provider factory.
Production host-send gate не меняется; учебное согласие не регистрирует live grant.

Первая строка сообщения: строго `@Cursor`, затем LF/CRLF и непустое тело.
Передаётся именно тело, без strip/перефразирования/добавленных инструкций.
Обычная переписка, упоминания в середине текста и quoted/fenced маркеры не маршрутизируются.
Неизвестный адресат и несколько адресатов блокируют операцию; `@Sol` не поддержан.

Preview связывает точный текст/SHA, оба pin и operation UUID. Одно согласие —
одна пара, максимум 10 минут. После возврата отчёта grant уничтожается; новая задача
требует нового preview и согласия. Глобального разрешения нет.

При разрешении запоминается baseline всех старых ID (включая незавершённые) и seq floor.
Требуются assistant, complete=true и два одинаковых снимка. Несколько новых команд,
смена pin или несовпадение текста с preview — блокировка без угадывания.
Отчёт Cursor должен ссылаться на уникальный dispatch и быть завершённым/стабильным.
Никаких автоматических следующих команд или интерпретации отчёта как задания.

Сначала сохраняется потребление source ID/SHA, затем pending в SendJournal,
потом одна попытка доставки. При исключении остаётся uncertain. Stop отзывает grant;
неясная доставка не становится безопасной от Stop. После перезапуска grant отсутствует,
незавершённая операция остаётся paused_restart/uncertain, без продолжения/повтора.
Повреждение state не очищает данные. Старые journal rows не переписываются.

## React и backend

`OfflineAutoTransferPanel` и учебный driver удалены 2026-11-24: продукт их не показывал.
Показывает выбранные искусственные чаты, preview, получателя, этап, Stop и журнал.
`DesktopApi` → отдельные RPC → `AutoTransferDemo` → конечный автомат.
Чтение state не запускает передачу. Demo worker после учебного согласия создаёт
искусственное новое сообщение и искусственный отчёт; он не выполняет код задания.
Закрытие панели не выдаёт согласий; Stop и закрытие backend отзывают разрешение.
Данные: отдельный `data_dir/auto_transfer_offline/`; настоящий journal не меняется.

## CDP-путь (реализован, проверка только офлайн)

`auto_transfer_cdp.py` использует настоящие `DispatcherChatGPTAdapter` и
`CursorCdpAdapter` для отправок. Отдельный read-only snapshot читает native turn IDs,
роль, точный текст, pin, streaming и draft; два одинаковых завершённых снимка.
Выбор только из уже открытых targets :9222/:9226. Ничего не открывается/активируется.
Cursor shell обязан однозначно выдавать собственный native chat ID; один заголовок окна
не считается pin. DOM-контракт теперь проверен на fixtures и RO на живых GPT/Cursor.
Отсутствующие/неоднозначные native IDs блокируют связь, без эвристического fallback.

Окно сразу открывает `AutoTransferLivePanel`.
Выбрать сохранённые GPT/Cursor чаты → «Открыть и подключить выбранные чаты».
Baseline исключает все старые turns; при потере anchor работа блокируется.
Новое завершённое `@Cursor` подготавливает точный preview. До явного owner-согласия
нет grant и submit. Изменённый чат/черновик/текст/потерянный pin отвергают preview.
Связь можно отключить без изменения чатов, затем явно выбрать её заново.

`AutoTransferAuthorization` привязан к операции, тексту, обоим native chat pins и
target IDs. Host регистрирует его только в `DesktopService.start_auto_transfer_live`.
В существующий host gate добавлен изолированный тип: CLI/Project Loop не разрешены,
каждый leg расходуется один раз, Stop/deadline/выход из контекста отзывают доступ.
Учебный grant не становится настоящим. Обычные Task/Analysis-разрешения не менялись.

У старого CDP отправщика каждая JS-операция обёрнута проверкой pin в той же evaluate;
принудительный bringToFront запрещён. Используется только renderer focus emulation.
После Cursor-submit нужен точный новый user ACK, затем единственный ответ после него;
streaming/нестабильность/чужая реплика не считаются готовым отчётом. Return GPT сверяет,
что исходный чат не продолжился независимо. Отправляется точный отчёт, без новой задачи.

SendJournal общий с другими bridge engines; legacy sessions обоих каталогов читаются
перед подключением, согласием и отправкой. Собственная попытка pending пишется до вызова
адаптера. Неясный ACK/exception — uncertain, без повтора и автоматического снятия.
После рестарта grant отсутствует. Первый успешный return завершает операцию.
Backend занят только на время разрешённой пары; общий Stop маршрутизируется в её operation.

## До настоящей приёмки

Нужно поднять отдельные CDP-профили и выполнить read-only preflight их реального DOM:
авторизованный GPT /c/, exact Cursor native chat ID, draft/streaming/journal.
Оба текущих targets прошли RO-проверку DOM, но это не проверка Send. Затем отдельно
согласовать ОДИН новый тест; старый readiness-чат с uncertain-историей не использовать
без новой явной проверки и разрешения. Выбор модели автоматически
не делается; CLI не подменяет выбранный чат редактора.

## Совместимость разметки

`auto_transfer_dom.py`: GPT composer выбирается среди видимых editable старых ID и
ProseMirror textbox; при двух полях отказ. Новая разметка содержит скрытые H4
`data-conversation-role`: тело и ID берутся из единственного контейнера этой роли,
не из текста H4. Native `data-chatgpt-search-message-ids` (повтор одного ID в списке
допустим), selection/dil/message IDs должны согласовываться; fallback-turn-N не ID.
`data-talvt-turn-state=complete` и Stop/streaming учитываются до готовности.
Загрузка старой истории не превращается в фиктивное сообщение; без native turns
placeholder не даёт успешный snapshot. Настоящий tail/anchor определяется только ID.

Cursor main — `.agent-panel-conversation-shell`, Side Chat исключён структурно.
У нового основного Agent Chat native `data-glass-agent-id` панели/shell обязан
совпадать с editor `data-sidebar-file-drop-editor-agent-id`. Портальные tabpanels
могут быть отдельно; при ancestor tab его ID также должен совпадать. Два основных
Prompt, отсутствие/конфликт ID — отказ; human/ai → user/assistant. Панели не меняются.
Пустой p+ProseMirror-trailingBreak распознаётся как editor artifact; никакого trim
реальных черновиков или записи в поле. Роли и IDs собираются только внутри main shell.

При переходе между GPT-чатами Chrome сохраняет hidden main/composer старых разговоров.
Snapshot выбирает только единственную видимую main и проверяет её native
conversation-selection-target против URL; composer имеет свой conversation owner.
Message editors внутри transcript исключены из composer-кандидатов. Скрытые страницы
не подмешиваются в rows; чужой pin ВНУТРИ активной страницы остаётся ошибкой, с
expectedPin/actualPin в диагностике. Initial endpoint bind также проверяет selected
target URL против snapshot pin, чтобы навигация во время подключения не выдала
разрешение на другой чат. Повторное подключение после явного disconnect создаёт
новые endpoint/baseline/preview; прежний Project Loop pin не служит default pin транспорта.

## Каталог и выбор конкретного чата

`auto_transfer_chats.AutoChatCatalog` хранит только pin/title/canonical URL и receipt
открытия в отдельном `data_dir/auto_transfer_chats.json`. Источники: собственные ссылки,
read-only названия Chrome GPT из sessions, открытые CDP tabs и существующий DOM sidebar
discovery. Это не полная история аккаунта и не внутренний ChatGPT API. Повреждённый
каталог не сбрасывается. Собственное имя владельца не заменяется оконным заголовком.

Принимается только HTTPS /c/ID на chatgpt.com или chat.openai.com; запрещены credentials,
порт, query/fragment, control characters, share/API/file/посторонние hosts. В UI название,
pin и доступность; две вкладки одного pin имеют разные selectable target IDs.

Закрытый сохранённый GPT-чат открывается `Target.createTarget(background=true,focus=false)`
через browser CDP существующего Bridge Chrome. Нет activateTarget/bringToFront/нового
видимого окна/горячих клавиш. Уже открытый target переиспользуется только при однозначности
и точном native pin. До create пишется own open receipt; lost result переживает рестарт,
автоматического повторного create нет. Следующее явное действие может проверить уже
появившийся target. Это отдельная navigation receipt, не очистка send journal.

Cursor native sidebar rows (`data-sidebar-file-drop-agent-id`) перечисляются по окнам;
primary chat identity подтверждается существующим snapshot. По явному owner selection
выполняется один DOM click конкретной уникальной sidebar row, затем RO ожидание exact
chat ID; Prompt/модель по смыслу не выбираются. Черновик/генерация/неизвестный активный
snapshot блокируют переключение. Cloud `bc-*`, Side Chat и отсутствующие в DOM строки
не поддержаны; нельзя выдавать окно Cursor Agents за выбранную беседу.

`select_auto_transfer_chats` недоступен при busy/preview другого режима. Закрывается
только прежнее неподтверждённое соединение автопередачи; свежий endpoint/baseline имеет
новые pins, с дополнительным expected_cursor_pin после выбора. Journal, pending,
uncertain, blocked digests и существующие задачи не очищаются. Выбор в dropdown сначала
меняет только UI-подготовку; старый preview скрыт/не подтверждается. После явного
подключения backend создаёт новую подготовку. После рестарта список ссылок остаётся,
но grant и выполнение автоматически не восстанавливаются.

В каталоге отдельно сохранена `selection`: native GPT/Cursor pins, preferred target IDs
и название Cursor. Это только UI preference; dropdown восстанавливается без автоматического
open/click/connect/submit. Если target ID поменялся при рестарте, допустима единственная
строка того же native pin; несколько tabs без совпадения preferred ID требуют явного выбора.
Старые каталоги version=1 читаются без сброса; поле добавляется при очередной записи.
Отсутствующий Cursor CDP показывает сохранённый выбор как недоступный, не как готовый.

Image-only user turns: только внутри доказанного role=user unit с native search message ID
и реальным img attachment допустим `text=''`, `non_text=true`. ID остаётся в baseline/ACK
истории. Он не становится командой, не совпадает с ACK непустого payload и не ослабляет
проверки assistant. Неизвестный пустой контейнер без attachment остаётся ошибкой.

## WinError 5 при сохранении

В старых журналах зафиксирован отказ rename temp → project_tasks.json. Тот же WinError
воспроизведён на одноразовом файле, открытом Windows handle без FILE_SHARE_DELETE.
Процесс-владелец исходного мешающего handle не установлен (антивирус не объявляется причиной).
`atomic_state.write_state` использует уникальный sibling temp, fsync и до 8 попыток
только replace при winerror 5/32/33 (~0.84 s суммарной паузы). Другие I/O ошибки сразу
поднимаются. При постоянной ошибке исходный файл и диагностический temp сохраняются.
ProjectLoopStore save/artifact и состояние автопередачи используют helper; никаких
повторов модельного вызова, удаления/сброса пользовательских данных или смены формата.

## Offline-проверки

Регрессия №5 (2026-11-15): cancelled исторический GPT user не означает streaming,
но cancelled assistant/Stop/busy сохраняют блокировку. Маркер @Cursor внутри ответа
после вступления не извлекается и не исполняется; observation_note объясняет отказ
без preview/grant. Cursor data-keep-alive-hidden исключается независимо от CSS/rect
в snapshot, catalog, composer и closure evidence. Подробности и реальный RO результат:
docs/reports/2026-11-15-handoff-five-diagnosis.md. Старые задания не переигрываются.

- `python -m pytest -q tests/test_auto_transfer.py tests/test_auto_transfer_ui_backend.py`
- `python -m pytest -q tests/test_auto_transfer_cdp.py tests/test_atomic_state.py`
- `python -m pytest -q tests/test_auto_transfer_dom.py` — реальные read-only JS в synthetic DOM, включая две cached GPT pages.
- `python -m pytest -q tests/test_auto_transfer_chats.py` — сохранение ссылок, вкладки/фон, некорректные URL, unknown create, Cursor native rows, restart.
- `cd desktop_ui; npm test -- --reporter=dot`
- `cd desktop_ui; npm run build`

Тесты не доказывают работу настоящего чата или отсутствие перехвата фокуса в игре.

## К2.3а — предварительный допуск (офлайн-контракт, 2026-11-16)

`DesktopApi.authorize_next_cursor_task(gpt_pin, project, files, actions, seconds, consent)`
использует существующий `AcpPairAuthorization`, lock/history движка ACP, журнал
pending/uncertain и Stop. Отдельного хранилища, провайдера или общего ARM нет.
Требуется явное `consent=True`, уже подключённый точный GPT pin/target и выбранная
зарегистрированная disposable-копия с отличным от неё source_origin.

Допуск закрепляет `cursor-cli-auto`, абсолютную копию, явный список относительных
файлов внутри существующего allowlist, действия `read/create/edit/delete`, срок
1–600 секунд и `max_tasks=1`. Каталоги, wildcard, traversal, Windows aliases,
symlink/junction и shell запрещены. GPT не может расширить эти поля.
Это проверка контракта, а не файловая изоляция процесса Cursor: одна cwd ничего
не гарантирует. До привязки и обеспечения области запуска выполнение запрещено.

Текущие видимые ID и хеши адресованных заданий исключаются при выдаче без сброса
baseline. `check_next_cursor_task` сверяет сообщение со свежим чтением источника.
Проверка соответствия не расходует допуск и всегда возвращает `can_execute=False`.
Она принимает только завершённое текстовое assistant-сообщение с native ID и pin,
начинающееся с `@Cursor`, затем единственный закрытый JSON:

```json
{"version":1,"operations":[{"action":"edit","path":"src/a.txt","content":"new"}]}
```

Для `read/delete` допустимы только `action/path`, для `create/edit` ещё `content`.
Неизвестные поля, повтор JSON keys/путей, Markdown, свободные инструкции, старые
ID/payload и несовпадение с владельческой областью отклоняются. Текстовые обещания
модели соблюдать границы не являются доказательством соответствия.

Допуск process-local: restart сохраняет аудит выдачи, но не разрешение. Stop и
смена выбранного проекта отзывают его; смена pin/target/области или истечение срока
делают его неактивным без возможности оживить обратным переключением. Повторная
выдача активного допуска не продлевает срок. Ошибка записи не публикует разрешение;
отзыв выполняется до записи аудита. Старые journal/uncertain не переписываются.

Существующий exact-preview/grant работает по-прежнему; предварительный допуск
не подходит для его start/host-submit. При активном предварительном допуске сначала
нужно отменить его, чтобы отдельно подтвердить обычный preview.

На момент К2.3а привязка/расход не реализовывались; продолжение описано ниже.
React UI и возврат результата в К2.3а не менялись.
Регрессии: `tests/test_acp_preauthorization.py` плюс существующие ACP и Project Loop.

## К2.3б — привязка и расход, запуск заблокирован (2026-11-16)

Наблюдатель после двух одинаковых завершённых снимков использует тот же
`AcpPairAuthorization`, без второго согласия. Неподходящая команда помечается
прочитанной по доказанному префиксу порядка; допуск остаётся ждать подходящую.
Несколько кандидатов, смена pin, срок, legacy/journal блокировки не обходятся.

`bind_next_cursor_task` под lock существующего движка повторно читает native turn,
проверяет допуск, затем одной atomic-state записью сохраняет полный текст/ID/область,
`preauthorization_consumed`, seen ID и использованный SHA. Только после успешной
записи создаётся точный process-local grant и регистрируется существующий host gate.
Повторная привязка, гонка двух обработчиков, ошибка сохранения и restart не дают
второго разрешения. После restart работает прежний paused-restart/journal guard.
Обычная переписка после закреплённой команды не переписывает задание.

В production `CursorCliProvider.execute` добавлен финальный launch gate непосредственно
перед `Popen`. Он сериализует ACP claim через lock, запрещает второй execute одного
допуска и повторно проверяет актуальность разрешения. Callback journal-start теперь
вызывается у границы процесса, а не перед поиском CLI/host gate. Ошибка до этой
границы — blocked/not-attempted; потеря результата после возможного старта — uncertain.
TypeError внутри delivery больше не приводит к повторному вызову адаптера: совместимость
со старым mailbox определяется по сигнатуре до обращения к нему.

**Незакрытый блокер:** текущий production agent-p путь не передаёт CLI enforceable
policy списка файлов/действий. На Windows он не включает sandbox; `--auto-review`
выбирает допустимость инструментов классификатором, а не точным владельческим
списком. Это также подтверждено описанием флага в установленном официальном runtime
2026.11.13-eacade1. Новый механизм sandbox/исполнитель/глобальные настройки не добавлялись.
Поэтому связанный ограниченный допуск получает `scope_enforcement_unavailable`
до `Popen`, а его уже сохранённый расход остаётся окончательным. Нельзя объявлять
К2.3б или живой запуск готовыми по успешным тестам этого отказа.

Для нового пути worker останавливается после Cursor-leg, не вызывает GPT return.
Это граница этапа, не реализация локального завершения К2.3в. Старый exact-preview
путь сохраняется. Тесты `test_acp_prebound_launch.py` используют настоящий execute,
provider и gate, подменяя внешние Popen/CDP. Успешный одиночный fake-Popen и запрет
повторного execute проверены для существующего exact-preview допуска; scoped-путь
проверен именно на честный отказ, без подмены отсутствующей файловой изоляции.

## Завершение известной ACP double-consume попытки — подготовлено, не применено

Используется существующий `UnsentClosure`, не отдельный recovery store.
`prepare_acp_unsent(attempt_id)` проверяет только audited case 7269d9f8…,
связанный task df92b653…, native message, SHA, source/recipient и точную ошибку;
признаки dispatch/CLI launch или другая uncertain оставляют блокировку.
Никаких CDP/CLI вызовов для этого доказанного отказа до Popen нет.

`finish_acp_unsent(attempt_id, preview_id, consent=True)` требует отдельного
подтверждения владельца и свежего preview (120 секунд), заново проверяет fingerprints.
Reuse существующего intent: сначала finalizing_unsent с seen/used/tombstones,
затем manual_resolve(abandoned) с CAS, затем stopped и аудит. Исходные данные
журнала сохраняются. Ошибка между записями не разрешает отправку; после restart
нужны новые preview/consent для завершения того же intent. Другие операции не меняются.
Обычное CDP-завершение и его требования к composer/history остаются прежними.

### Отказ согласия в диагностике

Facade `DesktopApi.start_acp_pair_live` после существующего вызова сохраняет только
диагностическую копию исходного ответа: preview ID, ok и code/message ошибки.
Ни guard, ни grant, ни журнал не меняются этим сбором; записи состояний нет.
`copy_auto_transfer_diagnostics` показывает эти поля без сокращения текста и сверяет
owner_consent по ID с engine history, не с последней строкой send journal.
Если RPC отказал, итог отчёта содержит именно этот код/текст/ID, даже если readiness
тоже BLOCKED. Существующее скрытие секретов при экспорте остаётся в силе.
Данные живут в памяти backend до следующего start RPC или restart; прошлые
несохранённые отказы восстановить этим изменением нельзя. Polling их не стирает.

### Временный сбой чтения существующего ACP watch

Повторная проверка того же GPT pin/target при существующем watch возвращается
к обычному source/observer poll, не создаёт новую границу. UnreadableTurn с тем же
доказанным pin оставляет watch и seen/observation_arms/baseline_ignored_payloads,
сбрасывая только settle-сигнатуру. После корректного чтения нужны два стабильных
снимка команды по прежней границе. Другой pin/target, недоказуемый порядок и Stop
не обходятся; Send, черновик и journal не затрагиваются. Новое первое подключение
или отдельная явная инициализация наблюдения сохраняют прежнее поведение.
Регрессия: tests/test_acp_observer_recovery.py.

### Раздельное завершение Cursor и GPT draft

После вставки адаптер читает строковый `draft` из свежего page state, сохраняет
точные переносы и проверяет `href`/`conversationId`. Объект состояния не передаётся
URL-парсеру; нестроковый draft отклоняется, произвольный dict не преобразуется в текст.
Cursor считается успешно завершённым после принятия завершённого ответа, отдельно
от результата вставки в GPT. Итог `draft_inserted` требует подтверждения черновика.
Потерянное подтверждение после начала draft-only вставки: локальный ответ сохранён,
engine complete с `gpt_return_status=unconfirmed`, journal `resolved/draft_unconfirmed`
вместо `ok`. Это terminal tombstone, переживающий перезапуск: старая вставка не
повторяется. Реальные Send-uncertain и их блокировки не меняются.
При новом согласии сбрасываются только причины/времена текущего результата;
диагностика journal не наследует причину другой операции. UI показывает отдельные
итоги, длительность и копирование локального отчёта без RPC отправки. Для старых
операций без времени отображается «не сохранена». Старые journal, pin и baseline
не мигрируются и не изменяются. Регрессии: test_auto_transfer_gpt_draft.py,
test_auto_transfer_diagnostics.py, AutoTransferLivePanel.test.tsx.

### Восстановление локального ответа без GPT target

ACP source readiness читает сохранённый `return_text` и явный перечень полей
результата до любых ранних выходов проверки подключения. Эти поля не содержат
grant, pin или baseline и не включают готовность к выполнению. `result_restored`
помечает старый локальный ответ; React показывает карточку и копирование отдельно
от ошибок подключения. Для исторического complete с сохранённым текстом без
cursor_status отображается успех Cursor; исходный gpt_return_status сохраняется.
Длительность восстанавливается лишь при наличии обоих времён, иначе неизвестна.
Это чтение, без миграции journal или state. Регрессии: test_acp_readiness.py
(повторное создание DesktopService, потерянный target, отсутствие выбора,
подключённый GPT, сохранённый блокер) и React remount с копированием маркера.
