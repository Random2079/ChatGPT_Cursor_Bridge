# MAP — фактическое состояние ChatGPT_Cursor_Bridge

Обновлено: **2026-12-30**.

### MULTICHAT.07.2 — штатный запуск изолированной сборки и DOM двух вкладок (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `b42819ec2d0082b24e161548cf1ff522c928c403`, origin `ee8df6d9`. Push запрещён. Production PID 17552, native host 10324, `%LOCALAPPDATA%\Bridge`, HKCU Native Messaging, установленное расширение и профиль Chrome не менялись.
- 🛑 Сквозной A+B через настоящий worker, content script и `return_dom` не запускался. Штатный запуск не подключает отдельный каталог Bridge к временному Chrome: единственный ключ `com.bridge.experimental_handoff` ведёт в Production `config.json` без `gpt_channel_registry`. Worker включает isolated только по ответу host. `ChannelLease.acquire()` поколение не публикует; isolated `hello` на временном каталоге без ручного `publish_bridge_generation` → `generation_missing`. `--check` установленной сборки `verified`.
- 🧪 На временном каталоге host без флага отвечает `channel_registry=single`, с флагом `isolated`. Ручные шаги стенда 07.1 (флаг, держатель поколения, явный путь host) штатным запуском не являются. Send и квитанции DOM не проверялись.
- ⚠️ Чтобы продолжить, нужна отдельная регистрация Native Messaging или смена рабочего каталога/кода. Код продукта не менялся. Следующий этап не начинать.

### MULTICHAT.07.1 — сквозная изолированная проверка многоканальности (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `317f7cd2594b74124cc5306d8bd70585e4728ee7`, origin `ee8df6d9`. Push запрещён. Production, рабочие очереди, установленное расширение и пользовательский браузер не трогались.
- ✅ Собранный стенд `work/multichat-071/`: `worker.js` в VM → настоящий `native_host.py` → `DesktopService` → планировщик → тестовые исполнители → возврат в исходный документ. B завершился раньше A. Текст и PNG A/B не пересеклись, чужой chunk отказан. Черновик A (`held_draft`) и закрытие A не сняли доставку B. После перезапуска worker старый lease отказан, ожидающие результаты вернулись после нового `hello`. STOP A закрыл приём A, B продолжился; после возобновления исполнилась только новая команда A. Глобальный STOP остановил исполнение обеих. Потеря квитанции A → `uncertain`, повторного offer нет. Headless Chrome 159 на локальных страницах подтвердил разные tab/document. Существующие worker+host стенды 5 passed — вспомогательно, не вместо сквозного прогона.
- 🧪 Имитировалось: вкладки/documentId VM; composer через `return_fail(insert_draft_present)`; модели не стартовали. Живой ChatGPT DOM и замороженные вкладки не проверялись.
- ⚠️ К живой приёмке ещё нужны флаг isolated в Production, обновление/Reload расширения владельцем и отдельно разрешённый живой прогон. Глобальный STOP не закрывает приём: после повторного включения могут исполниться команды периода остановки (контракт 05.4). Следующий этап не начинать.

### MULTICHAT.06.2-D — переименование и отключение чатов в мини-пульте (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `f9fc0e64a9ad6e0cd0dcb3018c93d590976fff60`, origin `ee8df6d9`. Push запрещён. Production, установленное расширение и `desktop_ui/dist` не менялись.
- ✅ На странице «Чаты» у каждой беседы компактное меню: переименовать и отключить с подтверждением. Имя пишется в реестр, переживает перезапуск и не меняет `binding_id`, pin, историю и адрес доставки. Отключение убирает канал из живого списка, сохраняет историю, оставляет ожидающий результат на том же `binding_id` и не трогает соседний канал. Повторный `connect_channel` возвращает тот же `binding_id` и имя. Переключатели и оба STOP на месте. Без флага пульт одноканальный.
- 🧪 Сначала `tests/test_gpt_channel_mini_chats.py` падал на отсутствии `rename_gpt_channel`; UI не находил «Меню aaaaaaaa». После подключения: mini chats + view + registry + connect + 06.2-C + hello + generation restart + return — 68 passed; hello/window/return — 41 passed. TransferMini 67 passed, полный UI 202 passed, `tsc` чисто. Documentation Gate ok. Изолированная headless-сборка `work/multichat-062d-visual/mini-dist`. Скриншоты: `06.2d-mini-chats-list.png`, `06.2d-mini-chats-menu.png`, `06.2d-mini-chats-renamed.png`, `06.2d-mini-chats-disconnect-confirm.png`, `06.2d-mini-home-after-disconnect.png`, `06.2d-mini-home-single.png`. `desktop_ui/dist` hash mini `9C24388A…` / index `20A1C7BC…` без изменений. Живых отправок не было. Фокус и пользовательский браузер не трогались.
- ⚠️ Следующий этап не начинать.

### MULTICHAT.06.2-C — автоматизация выбранного чата в мини-пульте (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `3ab9134dac4ba4ade553231e8d18a41abf1a9e67`, origin `ee8df6d9`. Push запрещён. Production, установленное расширение и `desktop_ui/dist` не менялись.
- ✅ В isolated-режиме переключатели автоотправки и автовозврата читают и пишут prefs выбранного канала. Переключение показывает настройки этой беседы; изменение A не трогает B. `STOP чата` останавливает только выбранный канал; `STOP всех` остаётся аварийным. После STOP явное «Возобновить» не включает авторежимы и не исполняет команды периода остановки. Без флага пульт одноканальный, с прежним одним STOP. Переименование и отключение не делались.
- 🧪 Сначала `tests/test_gpt_channel_mini_automation.py` падал на отсутствии `disarm_channel_gpt_return` / `resume_gpt_channel`; UI isolated вызывал процессный `stop_automatic_send` и не находил `STOP чата`. После подключения: mini automation + view + 05.4 — 15 passed; вместе с hello/connect/window — 54 passed. TransferMini 66 passed, полный UI 201 passed, `tsc` чисто. Изолированная сборка `work/multichat-062c-visual/mini-dist`. Скриншоты: `06.2c-mini-home-isolated.png`, `06.2c-mini-home-switched.png`, `06.2c-mini-home-channel-stopped.png`, `06.2c-mini-home-single.png`. На 450×560 оба переключателя, STOP чата и STOP всех видны без прокрутки. Живых отправок не было.
- ⚠️ Следующий этап не начинать.

### BRIDGE.RETURN.FIX.01-DEPLOY — пакет расширения с исправлением 56f92843 (30 декабря)

- 📍 Установленный unpacked-пакет `work/bimg2b/extension_test` обновлён штатно: staging `work/return-fix-01-staging/extension_test`, `update_extension.ps1`. Изменились `build-info.json`, `popup.js`, `return_dom.js`, `worker.js`. `manifest.json` 0.2.6, ID `ldcimgpdmdkkcdbgjhpenbedlblegieb`, разрешения те же. `--check` → `verified`. Backup: `work/return-fix-01-staging/backup-installed-20261230-140605` и `backups/20261230-140613`.
- ✅ Production PID **17552** и native host **15232** не перезапускались. `gpt_channel_registry` в config нет — одноканальный режим. CAPTURE.FIX.01 (`witness_recovered`) на месте. Очереди не трогались. Chrome не перезагружался: активация только после Reload расширения владельцем.
- ⚠️ Живых отправок не было. Push нет. Следующий этап не начинать.

### BRIDGE.RETURN.FIX.01 — автовозврат изображений после PNG→WebP (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `56f92843d67625b6373b790b06d190c895a49be1`, origin `ee8df6d9`. Push запрещён. Production PID не перезапускался. Установленное расширение, `desktop_ui/dist` и рабочие очереди не менялись.
- ✅ Причина №798: после вставки текста первая карточка стала `.webp` (`matched: 0`), вторая ещё обрабатывалась; preflight сразу закрывал `preflight_attachment_ownership_unconfirmed` до commit и Send. Теперь карточка принадлежит попытке по уникальному stem `bridge-<token>-<n>-<name>` с допуском PNG/JPEG→WebP. Совпадения числа карточек недостаточно. Пока уникальное имя не видно, ожидание ограничено `attachmentReadyMs`. Чужая карточка, черновик, STOP, смена беседы и повторный Send сохранены. Если имя так и не подтверждено — отказ без автоповтора.
- 🧪 Сначала изолированный стенд `test_return_attachment_conversion.cjs` воспроизвёл `preflight_attachment_ownership_unconfirmed` на сценарии №798. После правки: two_png, live_798, delayed_second, processing_timeout, convert_during_wait, count_only, foreign, STOP, chat change, repeat Send — PASS. `test_extension_return.cjs` PASS, multichat return PASS, chooser 4/4, build 3/3. pytest ownership/region/attachments/protocol/channel return/worker return/gpt_return/chunks — 121 passed; integration+policy — 27 passed. Живых отправок не было.
- ⚠️ Для активации нужна пересборка и перезагрузка расширения владельцем. Следующий этап не начинать.

### MULTICHAT.06.2-B — список чатов и переключатель мини-пульта (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `54f1f71567b306e11c8aa12a346d3aeb2af86e30`, origin `ee8df6d9`. Push запрещён. Production, установленное расширение и `desktop_ui/dist` не менялись.
- ✅ В isolated-режиме мини-пульт показывает компактный переключатель текущей беседы и список каналов из реестра: подключение, выполнение, автоотправка, автовозврат. Выбранная беседа выделена. Переключение меняет отображение, соседние каналы и настройки сохраняются. Без флага интерфейс одноканальный. Кнопок «Подключить чат» и повторной «Чаты» на списке нет. Переименование, отключение и STOP канала не делались.
- 🧪 Сначала `tests/test_gpt_channel_view.py` падал на отсутствии `gpt_channels_view`; UI-тест isolated не находил переключатель. После подключения view-тесты 4 passed, смежные channel/hello/connect/automation/window 50 passed, TransferMini 63 passed, полный UI 198 passed, `tsc` чисто. Изолированная сборка `work/multichat-062b-visual/mini-dist`. Скриншоты: `06.2b-mini-home-isolated.png`, `06.2b-mini-chats-isolated.png`, `06.2b-mini-home-switched.png`, `06.2b-mini-home-single.png`. Живых отправок не было.
- ⚠️ На высоте 450×560 isolated home прокручивается до «Автовозврат». Production флага isolated не получает. Следующий этап не начинать.

### MULTICHAT.06.2-A1 — восстановление канала после STOP (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `cf07c8da56dccb6e86977e65dbe8fc1270e55461`, origin `ee8df6d9`. Push запрещён. Production, установленное расширение, UI и мини-пульт не менялись.
- ✅ Падение `test_channel_can_rearm_after_stop` — устаревший тест 05.4, возобновление канала не сломано. STOP A даёт `channel_stopped` на новый candidate и `return_disarmed` на возврат A. B продолжает приём, исполнение и возврат. После явного arm A новая команда принимается один раз; candidate периода остановки в inbox не пишется и сам не запускается.
- 🧪 Изолированный стенд DesktopService + native host подтвердил цепочку. После правки теста `tests/test_gpt_channel_automation.py` вместе с worker receive — 10 passed. Код приёма и STOP не менялся.
- ⚠️ Мини-пульт не начинался. Production флага isolated не получает.

### MULTICHAT.06.2-A — подключение беседы через расширение Chrome (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `8dbf5c2bb1663860e8d53db25b43f54b5f620116`, origin `ee8df6d9`. Push запрещён. Учтено `b79ff362` CAPTURE.FIX.01. Мини-пульт, Production, установленное расширение и пользовательский профиль Chrome не менялись.
- ✅ В `gpt_channel_registry: "isolated"` popup «Подключить этот чат» подтверждает pin текущей вкладки, регистрирует канал через `connect_channel` и подключает беседу без отзыва прежних. Повтор того же pin сохраняет `binding_id`. Popup показывает состояние текущей беседы. Отключение снимает только текущий канал и не удаляет историю. Нет pin, две вкладки одной беседы или нет поколения Bridge — отказ. Произвольный `hello` канал не создаёт. Без флага путь одноканальный.
- 🧪 Сначала `test_multichat_popup.cjs` падал на `channel_missing` для новой беседы; native `connect_channel` ещё не было. После подключения сценарии connect/reconnect/status/disconnect/identity и single-channel PASS. `tests/test_gpt_channel_connect.py` вместе с hello и lifecycle — 28 passed. Worker через настоящий native host подключил C рядом с A/B и отключил только C. Смежные JS PASS, включая CAPTURE.FIX.01 и одноканальный STOP. Живых отправок не было. `test_channel_can_rearm_after_stop` по-прежнему ждёт запись candidate после STOP, а 06.1-B закрывает приём остановленного канала — к 06.2-A не относится.
- ⚠️ Мини-пульт не менялся. Production флага isolated не получает. Следующий этап не начинать.

### MULTICHAT.06.1-C — автовозврат с независимых наблюдений расширения (30 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `1a3a2fac23baae13ca98a077bf13a9b3166f50ff`, origin `ee8df6d9`. Push запрещён. Учтено `b79ff362` CAPTURE.FIX.01. Popup, Production, установленное расширение и пользовательский браузер не менялись. ACP.FIX.01 не трогался.
- ✅ Isolated worker берёт источник возврата из канала вкладки-отправителя. Текст и вложения не уходят до сверки документа, lease, `binding_id` и scope; повторная сверка после native-ответа. Подписка и `return_tick` разделены по каналам. STOP и снятый автовозврат A не открывают доставку A и не закрывают B. Потеря квитанции оставляет `uncertain` без повторного Send. Без флага путь одноканальный.
- 🧪 Сначала `test_multichat_return.cjs` падал на `return_source_changed`: isolated poll читал пустую общую сессию. После подключения сценарии A/B, перекрёстная доставка, SPA, restart и потеря подтверждения PASS. `tests/test_gpt_channel_worker_return.py` вместе с 05.1–05.3 и 06.1-B — 30 passed. Worker через настоящий native host и очередь возврата: A `uncertain`, B `sent`. Смежные JS PASS, включая CAPTURE.FIX.01. Живых отправок не было.
- ⚠️ Интерфейс не начинался. Production флага isolated не получает. Следующий этап не начинать.

### BRIDGE.CAPTURE.FIX.01 — защита от возврата отклонённых команд

- №787/788 воспроизведены офлайн. В одном документе после session_missing повторный hello восстанавливал доказательства стриминга уже переданных кандидатов. message_id_missing зафиксирован позднее.
- Worker резервирует пару беседа/реплика в storage.session до проверок передачи, фильтрует использованные ID при hello. Tracker допускает восстановление только на последней реплике, сохраняет TTL и отделяет наблюдаемую генерацию от истории. При холодном старте история остаётся baseline.
- Исправлен шаблон сборки с сохранением tab_id. 15 самостоятельных Node-наборов и 10 pytest прошли, включая изолированный worker receive. Production не менялся. Для активации потребуется пересборка и перезагрузка расширения. При проверке установленный пакет отличался по build-info.json, core.js и worker.js. Живая приёмка не проводилась.

### MULTICHAT.06.1-B — приём команд с независимых наблюдений worker (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `7859400e3426bb4f12335b48809c0af74354a4a1`, origin `ee8df6d9`. Push запрещён. Автовозврат, popup, Production, установленное расширение и пользовательский браузер не менялись.
- ✅ Isolated candidate worker несёт lease, `binding_id`, эпоху, документ и `tab_id` своего канала. Native host пишет inbox по реестру. STOP канала закрывает приём только этого канала. Снятая автопередача не мешает записи проверенного candidate и не открывает автоотправку. Witness хранится по каналу.
- 🧪 Сначала `tests/test_gpt_channel_worker_receive.py` — 2 failed / 1 passed (`channel_stopped` ещё не резал приём; ранние события уходили в archive). После правки вместе с receive и lifecycle 06.1 — 27 passed. Worker через настоящий native host: одновременные A/B, одинаковый текст, повтор реплики, отключение A, restart, SPA во время генерации. Смежные JS PASS. Исполнители не запускались.
- ⚠️ Автовозврат и интерфейс не начинались. Production флага isolated не получает. Следующий этап не начинать.

### MULTICHAT.06.1 — регистрация документов и жизненный цикл наблюдения (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `d9b74bb1abdab97bf809f987827694826e53c0e6`, origin `ee8df6d9`. Push на этом этапе запрещён. Popup, мини-пульт, Production, установленное расширение и рабочие данные не менялись.
- ✅ В `gpt_channel_registry: "isolated"` worker хранит независимые наблюдения. Hello, подтверждение документа, `tabId`/`documentId` и lease идут по каналу. Подключение B не отзывает A. Reload, SPA, закрытие, повторное открытие и дубль вкладки обрабатываются отдельно. После перезапуска worker восстанавливает `watchPins` и заново делает hello; старый lease не считается разрешением. Две вкладки одного pin и неоднозначная идентичность не получают автопередачу. Без флага остаётся один `watch`/`selected`.
- ✅ Native host отвечает на read-only `channel_registry`, изолированный `stop` отпускает только свой документ, `observe_document` снимает владельца при SPA-уходе без захвата соседа.
- 🧪 Сначала `tests/test_gpt_channel_extension_lifecycle.py` — 5 failed / 2 passed; `test_multichat_worker.cjs` падал на `selection_missing`. После подключения native 7 passed, worker 9 сценариев PASS. Смежные JS расширения PASS. Вместе с hello, receive, origins и ownership — 56 passed. Headless Chrome 159, временный профиль: две вкладки, reload, SPA, дубль, close/reopen. ChatGPT и установленное расширение не использовались. Полная регрессия не повторялась.
- ⚠️ Многоканальная доставка результатов и интерфейс не начинались. Production флага isolated не получает. Следующий технический шаг не начинать.

### MULTICHAT.05.4 — независимые разрешения автоматизации и STOP канала (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `31085e3b1b07bdf13e309da86991817e222f7630`, origin `ee8df6d9`. Push на этом этапе запрещён. Расширение, UI, Production и рабочие данные не менялись.
- ✅ В `gpt_channel_registry: "isolated"` автопередача и автовозврат хранятся на канале. Arm/disarm/once A не меняет B. Индивидуальный STOP снимает разрешения канала и его очередь, не останавливая lane общего агента и не отменяя задачу B. Глобальный STOP гасит все каналы. Ожидающие результаты сохраняются, автоповтор исполнения запрещён. После перезапуска восстанавливаются prefs канала, не lease документа и не once. Без флага остаются процессные разрешения.
- ✅ Подтверждён риск 04.3: `_load` мог принять два alias с одной ACP-сессией, `_may_start` сериализовал только `repo_key`. Локально сессия тоже взаимно исключается. Архитектура очередей не менялась.
- 🧪 `tests/test_gpt_channel_automation.py` — 7 passed. Вместе с dispatch, return 05.1–05.3 и одноканальным протоколом/чанками — 118 passed. Полная регрессия не повторялась.
- ⚠️ Production флага isolated не получает. Этап 06 не начинать.

### MULTICHAT.05.3 — изоляция исходящих вложений двух каналов (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `fde98835013ddd37038b19de05298862a846fbe9`, origin `ee8df6d9`. Push на этом этапе запрещён. Расширение, UI, Production и рабочие данные не менялись.
- ✅ Направление существующего механизма: исходящие файлы исполнителя возвращаются в исходный чат чанками `return_chunk`. Входящий захват не создавался. В `gpt_channel_registry: "isolated"` оффер и чанки держатся на канале, результате, документе и grant 05.2. Чужой канал не получает метаданные, путь или байты. Повтор своего фрагмента допустим. Отзыв документа, смена документа, перезапуск и отказ чтения закрывают только исходную передачу. Без флага остаётся одноканальный путь.
- 🧪 `tests/test_gpt_channel_return_attachments.py` — 8 passed на синтетических PNG. Вместе с одноканальными чанками и протоколом 05.2 — 30 passed. Полная регрессия не повторялась.
- ⚠️ Production флага isolated не получает. Следующий этап не начинать.

### MULTICHAT.05.2 — независимая подготовка и подтверждение доставки двух каналов (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `597c443dbcc443bb76d2b4b859ef58f4ca534fd5`, origin `ee8df6d9`. Push на этом этапе запрещён. Вложения, расширение, UI, Production и рабочие данные не менялись.
- ✅ В режиме `gpt_channel_registry: "isolated"` предложение хранится по каналу и попытке. Опрос A не вытесняет предложение B и не выдаёт чужой текст. `prepare` / `commit` / `ack` сверяют канал, результат, `grant` и документ. Оба канала могут держать `sending`. Потеря квитанции после возможного Send даёт `uncertain` без автоповтора; `uncertain` A не мешает доставке B. Отзыв документа и устаревший grant не отправляют старую попытку. Без флага остаётся одно процессное `self.offer`.
- 🧪 Сначала `tests/test_gpt_channel_return_protocol.py` — 3 failed / 4 passed. После подключения тот же файл — 7 passed. Вместе с 05.1, одноканальным протоколом, чанками и notify — 107 passed. Полная регрессия не повторялась.
- ⚠️ Production флага isolated не получает. Расширение и UI не переключались. Следующий этап не начинать.

### MULTICHAT.05.1 — адресная очередь автовозврата результатов (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `be7db19dc0ac16c8deda418b13a84ec1e8913ae0`, origin `ee8df6d9`. Push на этом этапе запрещён. Протокол подтверждения, вложения, расширение, UI, Production и рабочие данные не менялись.
- ✅ В режиме `gpt_channel_registry: "isolated"` результат сохраняется с исходными `gpt_binding` и `binding_epoch`. Опрос канала сверяет владельца в реестре. Опрос A не выдаёт, не архивирует и не меняет ожидающий результат B. Закрытая вкладка, истёкший lease и недоступный документ оставляют результат. Неизвестное происхождение и отозванная привязка автоматически не выдаются. После перезапуска результат восстанавливается по исходной привязке. Без флага остаётся одноканальный путь.
- 🧪 Сначала `tests/test_gpt_channel_return.py` — 9 failed / 1 passed. После подключения тот же файл — 10 passed. Вместе с dispatch, return protocol и native channel — 109 passed. Полная регрессия не повторялась. Documentation Gate перед коммитом ok.
- ⚠️ Тесты 04.3 не проверяют запрет одной рабочей ACP-сессии под разными alias; это отмечено без расширения этапа. Production флага isolated не получает. Следующий этап не начинать.

### MULTICHAT.04.3 — независимая передача входящих заданий двух чатов (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, коммит `cb700735ea65ebda7e8afd7ce7d6ab4a91c705c0`, origin `ee8df6d9`. Push на этом этапе запрещён. Автовозврат, расширение, UI, Production и рабочие данные не менялись.
- ✅ В режиме `gpt_channel_registry: "isolated"` DesktopService отдаёт `captured`-команды обоих каналов в общий планировщик. Происхождение сверяется реестром по pin, `binding_id`, эпохе, документу, вкладке и `lease_hash`. Любой чат может адресовать любого агента. Очередь, исполнение и результат хранят исходные `gpt_binding` и `binding_epoch`. Разные репозитории идут параллельно; один агент и общий репозиторий сериализуются. `uncertain` одного канала не блокирует другой. Управляющая команда сохраняет исходный канал. Без флага остаётся одноканальный путь.
- 🧪 `tests/test_gpt_channel_dispatch.py` — 10 passed. Вместе с receive, hello, реестром, inbox gate/behavior, return integration, native channel и transfer source — 171 passed. Documentation Gate ok.
- ⚠️ Автовозврат ещё одноканальный. Production флага isolated не получает. Следующий этап не начинать.

### GIT.05-FINAL — локальная фиксация оставшегося проверенного WIP (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, локальный HEAD документации `64e711179bf80573b5055dd2a53533589f41cd85`, origin `34028fd`, ahead 27. Push в этом этапе запрещён. Production и рабочие данные не менялись. Полная регрессия не повторялась.
- ✅ Локально зафиксированы оставшиеся проверенные слои: `b3b04f41a78d2d67cdb1ebc25da607a806d4f2a9` — управление агентами, перенос сессий, Codex completion и TransferMini; `ed17cab4bd1e49243273573a72684a7a4f1782a3` — расширение и входящие команды; `9017a9ab505e74bd00181bc85dd8377e0a635308` — MULTICHAT до 04.2; `64e711179bf80573b5055dd2a53533589f41cd85` — оставшаяся документация, `.gitignore` диагностических артефактов, обезличенные pin в тестах и публикуемые отчёты `docs/archive/reports-2026-12/`.
- 🧪 Профильные проверки изолированных снимков: C4 pytest 109 passed, tsc, TransferMini/ProjectContext 72 passed; C5 JS witness/extension PASS и pytest 251 passed; C6 pytest 104 passed и channel lifecycle PASS. Снимок без `.git` и без `desktop_ui/node_modules` давал ложные отказы handoff/jsdom; после git init и junction проверки прошли.
- ⚠️ Живые диагностические оригиналы остаются на диске и в `.gitignore`. `DEFAULT_PIN_HINT` в `desktop_r2.py` не заменялся. История до GIT.05 по-прежнему содержит прежние conversation ID; её не переписывали.
- ⏭️ Push не выполнялся. MULTICHAT.04.3 и M5 не начинать.

### GIT.05-C3 — хранилище ACP и счётчики сжатий (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, предыдущий коммит `7480ea7c3fb6abdd8b6d8d68f2afd4083a33dbc9`. Push в этом этапе запрещён. Production и рабочие данные не менялись.
- ✅ Снимок C2 не содержал модулей, которые уже вызывает зафиксированный `desktop_service.py`: `cursor_acp_store`, `handoff_recovery`, обновлённый `context_lifecycle`, `AcpCursorClient.assign_model`, `acp_assistant_error` и `authorize_internal`. C3 закрывает эти пропуски без переписывания истории.
- ✅ Локальное чтение ACP store копирует `store.db` / WAL / SHM и открывает копию `mode=ro`. Счётчик — обнаруженные `<conversation_summary>`. `reliability`: `confirmed` / `observed` / `partial` / `unavailable`. Нет baseline и нет store → `unknown`, не ноль. Ask и Agent измеряют ту же сессию, в которой идёт prompt.
- 🧪 Профильные тесты store, baseline, счётчиков, FIX1-фикстур ACP, handoff и переноса сессии; TypeScript и UI «Контекст». Полная регрессия не повторялась.
- ⏭️ Следующий локальный этап — отдельно. MULTICHAT.04, команды `transfer_agent` и правки расширения в этот коммит не входят.

### GIT.05-FIX1 — фикстуры ACP после `_task_compactions` (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20. Commit/push запрещены. Прикладная логика, Production и рабочие данные не менялись. Шесть staged-архивных файлов, WIP и stash сохранены.
- ✅ В `tests/test_acp_model_assign.py` и `tests/test_cursor_acp_development.py` хосты вызывают штатные `_task_compactions` / `_context_compacted_record` на изолированных пустых store. Живые `~\.cursor\acp-sessions` не читаются. Нет baseline и нет store → `total`/`during_task` неизвестны, не ноль; причина `store_missing` или `invalid_session_id`.
- 🧪 Оба файла: 20 passed. CONTEXT.02 смежные (`test_context_metrics`, `test_acp_context_baseline`, `test_compaction_counters`, `test_cursor_acp_store`): 53 passed. Два нестабильных теста DIAG2 по 3 раза: все PASS. Полная регрессия не запускалась. Documentation Gate ok.
- ⏭️ Полная регрессия GIT.05 — отдельным заданием.

### GIT.04 — исходники и тесты к безопасной фиксации (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20. Commit/push в этом этапе запрещены. Production, подключения, настройки, очереди и браузер не менялись.
- ✅ В Python/JS/UI-тестах живые pin и session заменены синтетическими с сохранением формата и пар old/new. Домашние пути в MAP обезличены до `~\` и `%USERPROFILE%`.
- ⚠️ Рабочая логика не менялась: `DEFAULT_PIN_HINT` в `desktop_r2.py` — запасной pin R2, Production берёт pin из config; `auto_transfer_close.py` сверяет pin двух аудированных uncertain-закрытий. Слепая замена изменит поведение.
- ⚠️ Все 20 неопубликованных коммитов содержат реальные conversation ID; session ID есть в MAP; домашние пути — в 16 коммитах. Push этой истории небезопасен. Историю не переписывали.
- 🧪 Профильная регрессия изменённых тестов: pytest 355 passed / 41 skipped; JS chrome_handoff PASS; TransferMini 61 passed. `git diff --check` чистый. Documentation Gate ok.

### GIT.03 — подготовка документации к фиксации (29 декабря)

- 📍 Ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20. Commit/push в этом этапе запрещены. Прикладной код, тесты, Production и рабочие данные не менялись.
- ✅ В публикуемых документах живые ID пользовательских бесед и ACP-сессий заменены устойчивыми синтетическими. Связи примеров сохранены: M_1 `0000c003…`, readiness `0000c001…`, Main `0000c002…`, Bridge Test `0000c011…`, ACP BridgeCursor `00001001…`.
- ✅ Ссылки с MAP, DEV_HANDOFF и part14 на локальные диагностические оригиналы GIT.02 ведут в [docs/archive/README.md](docs/archive/README.md). Сами оригиналы остаются на диске и в `.gitignore`.
- ⚠️ Перед локальной фиксацией ещё нельзя класть в коммит тесты и прикладные файлы с живыми pin/session: этот этап их не менял.

### MULTICHAT.04.2 — независимый приём команд двух каналов (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Диспетчеризация, планировщик, автовозврат, расширение и UI не менялись. Production PID 17896 не перезапускался. MULTICHAT.04.3 не начинался.
- ✅ **Изолированный приём.** При `gpt_channel_registry: "isolated"` `NativeStore.receive` и native host проверяют владельца документа в реестре. Команды A и B пишутся независимо, глобальная строка `source` не заменяется и разрешение не выдаёт. Происхождение фиксируется по проверенной привязке: pin, `binding_id`, `binding_epoch`, `response_id`, документ, вкладка, `lease_hash`. Секрет lease в envelope не пишется. Повторная проверка владельца до и после записи отказывает устаревшему разрешению.
- 🧪 **Межпроцессный опыт.** Временный каталог `bridge-r42-recv-1520`. Владелец поколения PID 2412. Hello A/B: host PID 8788 и 10104. Приём A PID 20560 event 1, B PID 19652 event 2. Одновременно PID 7812 и 8524 записали `concA`/`concB`. Одинаковый `same-id` принят в обеих беседах. Повтор `respA` → `duplicate_response_id`. Подмена lease/tab/binding → `lease_stale` / `tab_mismatch` / `binding_mismatch`. Строка `source` с lease A не приняла команду B. `list_agents` сохранил `binding_id` своего канала. Uncertain A блокирует новую задачу A и не блокирует B. После остановки поколения старый lease B → `owner_missing`. Команды остаются `recorded_offline`, исполнителям не передавались.
- 🧪 **Проверки.** `tests/test_gpt_channel_receive.py` сначала 15 failed / 2 passed. После подключения вместе с hello, реестром, поколением, inbox gate, native host и прототипом MULTICHAT.02 — 279 passed.
- ⚠️ Production без флага isolated. Живой приём, диспетчер и автовозврат одноканальные. Расширение `tab_id` в candidate не шлёт. Защита общих исполнителей на этом этапе не менялась: команды в очередь Bridge не ставились.
- ⏭️ MULTICHAT.04.3 не начинать. M5 не начинать.

### MULTICHAT.04.1-R4 — изолированный `hello` через реестр каналов (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Расширение, UI, приём заданий, автовозврат и планировщик не менялись. Production PID 17896 не перезапускался. MULTICHAT.04.2 не начинался.
- ✅ **Изолированный режим.** `hello` в native host подтверждает документ через реестр только при явном `gpt_channel_registry: "isolated"`. Произвольный `hello` канал не создаёт. Проверяются pin, `binding_id`, эпоха, документ, вкладка, lease и живое поколение. Одноканальный режим без флага по-прежнему пишет SQLite `source`.
- 🧪 **Межпроцессный опыт.** Временный каталог `bridge-r4-hello-18548`. Владелец поколения PID 3516, токен `a0b101a9…`. Hello A: host PID 10296 завершился, канал `c3ff5997…` остался `connected`. Hello B: host PID 8276, оба канала `connected`. Повтор A PID 16916 не снял B. Неизвестный pin → `channel_missing`. Эпоха 99 → `epoch_stale`. Второй документ → `document_owner_busy`. После остановки владельца старые lease A и B → `owner_missing`. Без поколения host PID 3924 → `generation_missing`. Guard, удерживаемый другим процессом, даёт отказ за ограниченное время, без бесконечного ожидания.
- 🧪 **Проверки.** `tests/test_gpt_channel_hello.py` сначала 11 failed / 1 passed. После подключения вместе с реестром, поколением, `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py`, `test_inbox_read_behavior.py`, native host и прототипом MULTICHAT.02 — 262 passed.
- ⚠️ Production `config.json` флага isolated не содержит. Живой приём заданий и автовозврат по-прежнему одноканальные. Расширение `tab_id` в `hello` не шлёт — изолированный путь требует вкладку только в тестовом окружении. В `%LOCALAPPDATA%\Bridge` нет `gpt-channels.json` и поколения. `config.json` `0a97790d…`, `native-channel.json` `1ed82c52…`.
- ⏭️ MULTICHAT.04.2 не начинать. M5 не начинать.

### MULTICHAT.04.1-R3 — атомарность смены поколения внутри `acquire` (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Native host, расширение, UI, планировщик, очереди и настройки не менялись. Production PID 17896 не перезапускался. MULTICHAT.04.2 и интеграция `hello` не начинались.
- ❌ **Гипотеза подтверждена до исправления.** R2 останавливал B после завершения `acquire()`, когда leftover уже снят. Окно внутри `acquire`: после захвата блокировки ОС и до удаления файла поколения. A PID 2384 опубликовал `752bea1c…` и аварийно оставил файл. B PID 16172 держал блокировку, файл поколения A ещё лежал. Читатель PID 20272: live = токен A, `verify` и `renew` → `authorized`. Два одинаковых чтения токена при удерживаемой блокировке не доказали, что токен принадлежит B.
- ✅ **Исправление.** Модель TTL + поколение не менялась. Барьер `native-channel.generation.guard`: `ChannelLease.acquire()`, чтение, публикация и снятие токена берут его до наблюдения или смены поколения. Порядок: guard, затем блокировка каталога, затем снятие leftover. Читатель не видит промежуток «lock B + токен A». Отказ удаления leftover по-прежнему снимает блокировку и даёт `generation_invalidate_failed`.
- 🧪 **После исправления.** A PID 15512, токен `298cce8a…`. B PID 8084 остановлен внутри `acquire`: leased true, leftover A на месте. Читатель PID 16188 не завершил чтение, пока B держал guard. После продолжения B: live `None`, файл поколения снят, `verify`/`renew` → `owner_missing`. Ошибка unlink: `acquire` → `generation_invalidate_failed`, leased false, live `None`, файл leftover остался, `verify` → `owner_missing`. Регрессия вместе с реестром, `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` и прототипом MULTICHAT.02 — 200 passed.
- ⚠️ Живой Production поколение не публикует. На диске `ChannelLease.acquire()` теперь берёт guard и снимает leftover. В `%LOCALAPPDATA%\Bridge` нет `native-channel.generation`, `native-channel.generation.guard` и `gpt-channels.json`. `config.json` `0a97790d…`, `native-channel.json` `1ed82c52…`. Реестр к `hello` не подключён.
- ⏭️ Следующий этап не начинать без нового задания. Интеграцию `hello` не делать. M5 не начинать.

### MULTICHAT.04.1-R2 — устойчивость поколения при аварийном перезапуске (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Native host, расширение, UI, планировщик, очереди и настройки не менялись. Production не перезапускался. MULTICHAT.04.2 не начинался.
- ❌ **Гипотеза подтверждена до исправления.** После аварии A файл поколения остался. B PID 14716 захватил `ChannelLease` и не публиковал. Читатель PID 4268: live = токен A `310b9908…`, `verify` и `renew` → `authorized`. Смена владельца между чтением токена и проверкой блокировки тоже вернула токен A.
- ✅ **Исправление.** `ChannelLease.acquire()` снимает leftover-токен. `read_live_bridge_generation()` требует удерживаемую блокировку и два одинаковых чтения токена. После исправления: B PID 16688 в паузе — generation file отсутствует, live `None`; читатель PID 8268 — `owner_missing`. Ошибка публикации оставляет live `None`. После публикации `531b0b74…` confirm/renew проходят, старый lease отвергается, `binding_id` сохраняется.
- 🧪 **Проверки.** Новые `tests/test_gpt_channel_generation_restart.py` сначала дали 3 failed / 1 passed на старом чтении. После исправления вместе с реестром, `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` и прототипом MULTICHAT.02 — 197 passed.
- ⚠️ Живой Production ещё не публикует поколение и не перезапускался. На диске `ChannelLease.acquire()` теперь снимает leftover `native-channel.generation`, если файл появится. Сейчас в `%LOCALAPPDATA%\Bridge` generation и `gpt-channels.json` нет. `config.json` `0a97790d…`, `native-channel.json` `1ed82c52…`. Реестр к `hello` не подключён.
- ⏭️ Следующий этап не начинать без нового задания. Интеграцию `hello` не делать. M5 не начинать.

### MULTICHAT.04.1-R1 — владение документом: TTL и поколение Bridge (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Native host, расширение, UI, планировщик, живой приём и автовозврат не менялись. Production не открывался на запись. MULTICHAT.04.2 не начинался.
- ✅ **Диагноз `ChannelLease`.** Готового идентификатора поколения не было. Lock-файл после смерти владельца остаётся `b'0'`, но `channel_owner()` даёт `leased: false`. Наличие файла блокировки живое поколение не доказывает. Архитектура совместима: токен публикуется рядом с блокировкой, читатель требует оба признака. Новый IPC и новый постоянный процесс не вводились.
- ✅ **Модель.** `confirm_document` больше не штампует PID. Разрешение связано с каналом, эпохой, документом, вкладкой, TTL и живым поколением. Выход одноразового процесса подтверждения разрешение сохраняет. Рестарт поколения старый lease отвергает. TTL по умолчанию 300 с; продление только после подтверждённого владения. Потеря временного владения не удаляет `binding_id`, pin, эпоху и историю канала.
- 🧪 **Проверки.** Реестр и владение: 41 passed. Вместе с `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` и прототипом MULTICHAT.02 — 193 passed. Межпроцессный опыт: родитель PID 9756 держал поколение `6472ec56…`; confirm PID 6668 завершился; verify PID 20916 — `VERIFY_OK`; канал остался `connected`. После kill holder PID 5388 leftover `native-channel.lock`=`b'0'` и leftover generation `57de0260…`, но `read_live_bridge_generation` → `None`. Рестарт поколения `62e8a58f…` отверг старый lease `owner_missing`, `binding_id` сохранился.
- ⚠️ Живой Production `ChannelLease.acquire()` поколение ещё не публикует. В `%LOCALAPPDATA%\Bridge` нет `native-channel.generation` и `gpt-channels.json`. `config.json` SHA-256 `0a97790d…`, `native-channel.json` `1ed82c52…`. Реестр к `hello` не подключён. Рабочий Bridge одноканальный.
- ⏭️ Следующий этап не начинать без нового задания. Интеграцию `hello` не делать в этом шаге. M5 не начинать.

### MULTICHAT.04.1 — hello и PID владельца: интеграция остановлена (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Native host, реестр, расширение, Production settings и UI не менялись. MULTICHAT.04.2 не начинался.
- ❌ **Риск 03.3 подтверждён.** `hello` идёт через `sendNativeMessage`. Одноразовый реальный `native_host.py` после hello завершается, SQLite `source` lease сохраняет. `confirm_document` в коротком процессе после выхода даёт `verify_owner` → `owner_missing`. Долгий host с открытым stdin держит PID, но живой hello так не работает.
- ⏸ **Интеграция не сделана.** Подключать текущий PID-штамп к hello нельзя: появятся два источника истины. Варианты — [docs/parts/22-multichat-04.1.md](docs/parts/22-multichat-04.1.md). Нужно решение владельца.
- 🧪 **Эксперимент.** Изолированный subprocess native host на временных данных; живые PID Bridge 17896 и host 11672 только наблюдались. Production `config.json` SHA-256 без изменения `0a97790d…`.
- ⏭️ Не начинать 04.2 и не выбирать модель владения без владельца. M5 не начинать.

### MULTICHAT.03.3 — владение документами каналов (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Production, рабочие настройки, привязки, расширение и UI этим этапом не менялись. Реестр к живому приёму не подключался. MULTICHAT.04 не начинался.
- ✅ **Процессы.** Native host и Bridge уже читают lease из общего SQLite, не из памяти друг друга. Изолированный реестр хранит на диске хеш lease и идентичность процесса-владельца; секрет выдаётся только при подтверждении. Второй читатель не сбрасывает живого владельца. После выхода процесса-владельца документ снимается, старый lease отвергается.
- ✅ **Правила.** Один владелец на канал. Второй документ не перехватывает. Reload не поднимает `binding_epoch`. SPA A→B снимает A и не назначает B. Запоздалый release старого документа не трогает нового. Эпоха 0 не авторизует.
- 🧪 **Проверки.** `tests/test_gpt_channel_ownership.py` вместе с реестром 03.1–03.2 — 34 passed. Регрессия `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` и прототипа MULTICHAT.02 вместе — 174 passed.
- ⚠️ Живой `source.id=1` по-прежнему одноканальный. Production `queue.json` изменил живой процесс Bridge в 14:30:59, до правок 03.3; `config.json`, `native-channel.json` и `agents.json` сохранили прежние SHA-256.
- ⏭️ MULTICHAT.04 не начинать без нового задания. M5 не начинать.

### MULTICHAT.03.2 — совместимость реестра с одноканальной конфигурацией (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Production, рабочие БД, настройки, очереди, registry агентов, привязки, расширение и UI не менялись. Миграция шла только на временных данных. MULTICHAT.03.3 не начинался.
- ✅ **Хранение.** Подтверждены и закрыты потеря обновления при двух экземплярах реестра и перезапись при повторном открытии без блокировки. Операции берут lock, перечитывают диск; прерванный `write_state` оставляет прежний файл. Неизвестная версия — `store_version_unsupported`.
- ✅ **Миграция.** Явная `migrate_legacy_single_channel` переносит подтверждённые `binding_id`, pin и эпоху в первый канал. Повтор не плодит дубли. Второй зарегистрированный канал сохраняется. Неполная/повреждённая конфигурация и конфликт идентификаторов отвергаются. Исходные `config.json` и `native-channel.json` не переписываются. Запуск Bridge миграцию не вызывает.
- 🧪 **Проверки.** `tests/test_gpt_channels.py` — 21 passed. Вместе с `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` — 146 passed. Production `queue.json` / `config.json` / `native-channel.json` / `agents.json` после тестов с тем же SHA-256; `gpt-channels.json` в Production не появился.
- ⚠️ Реестр не подключён к живому приёму и автовозврату. Рабочий Bridge остаётся одноканальным.
- ⏭️ MULTICHAT.03.3 не начинать без нового задания. M5 не начинать.

### MULTICHAT.03.1 — постоянный реестр каналов (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push запрещены. Production, рабочие БД, настройки, очереди, registry агентов, привязки, расширение и UI не менялись. MULTICHAT.03.2 не начинался.
- ✅ **Слой хранения.** [cli_dispatcher/gpt_channels.py](cli_dispatcher/gpt_channels.py): `binding_id` — id канала, у канала свои pin и `binding_epoch`. Документ и lease отделены от постоянной принадлежности беседе. Есть регистрация, чтение, список, отключение без удаления истории, версия формата 1.
- ✅ **Совместимость.** `read_legacy_single_channel` только читает действующий одноканальный `config.json`. Реальная миграция не выполнялась. Расхождение legacy и реестра даёт `channel_ambiguous`.
- 🧪 **Проверки.** `tests/test_gpt_channels.py` — 11 passed. Профильные одноканальные `test_native_channel.py`, `test_gpt_return_protocol.py`, `test_inbox_read_gate.py` вместе с новым набором — 136 passed.
- ⚠️ Реестр не подключён к живому приёму и автовозврату. Рабочий Bridge остаётся одноканальным.
- ⏭️ MULTICHAT.03.2 не начинать без нового задания. M5 не начинать.

### MULTICHAT.02 — изолированная проверка нескольких чатов (29 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push этим этапом запрещены. Production, установленное расширение, рабочий `dist`, пользовательский Chrome, inbox, очередь возврата и привязки не менялись. MULTICHAT.03 не начинался.
- ✅ **Направление владельца зафиксировано.** Один Bridge, одно расширение, несколько одновременно подключённых бесед. Агенты общие. Адрес возврата неизменен. Подключение нового чата не отключает предыдущие. Доставка в другую беседу запрещена. Подробности и контракт — [docs/parts/18-multichat-02.md](docs/parts/18-multichat-02.md).
- ✅ **Идентичность.** Сохраняются `pin`, `binding_id` как будущий `channel_id`, `binding_epoch` внутри канала, `tabId`/`documentId`/`lease` как временное владение документом, `response_id` в паре с pin. `ChannelLease` остаётся блокировкой каталога транспорта. Аккаунт по URL не читается; при неопознанном pin — отказ.
- 🧪 **Синтетика.** `pytest` по `experiments/multichat_02/`: 27 passed. Прототип держит два канала, не отдаёт результат A каналу B, переживает reload/SPA/restore на своих временных данных.
- 🧪 **Текущая схема на временных данных.** Подтверждены единственная строка `source`, отказ чужого pin, смена единственной привязки при `rebind`, архив чужого готового возврата при опросе (`binding_mismatch` / `epoch_stale`), один `self.offer`, `screen_return` восстановления относительно текущей привязки, глобальный `journal.find_blocking_operation()`.
- 🧪 **Браузер.** Изолированный headless Google Chrome 159, временный профиль, локальные страницы, тестовое расширение: разные `tabId`/`documentId` у двух вкладок; reload меняет `documentId`; SPA A→B сохраняет `documentId` и меняет pin; повторное открытие даёт новые tab/document. Живой ChatGPT не открывался. Заморозка вкладки не воспроизводилась.
- ⚠️ **Не подтверждено.** Глобальная уникальность UUID ChatGPT между аккаунтами; поведение настоящей замороженной вкладки chatgpt.com; сквозная многоканальная доставка. Рабочая архитектура остаётся одноканальной.
- ⏭️ MULTICHAT.03 не начинать без отдельного решения владельца. M5 не начинать.

### M9.13.27 — актуальная сборка расширения и проверка активации CONTEXT.02/03 (28 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push не выполнялись. Bridge PID **4344** (старт 16:15:53) и Chrome не перезапускались; расширение не перезагружалось; живых отправок не было.
- ✅ **Завершённое задание `4d2c7ba3` (входящая №707) проверено по сохранённой диагностике.** `status=answered`, `delivery=sent`, сессия `00001011` — та же, что в baseline. `compactions`: `total=0`, `during_task=0`, `reason=format_unverified`, `reliability=observed`, `store_summaries=0`, `store_rows=5097`, `archive_segments=null`, `last_at=null`, `total_state/during_state=known`. `acp_diagnostics.usage`: `updates=0`, `numeric=0`, `used=0`, `size=0`, `baseline_session=00001011`, `baseline_available=true`, `new_session=false`. Это **прямое подтверждение** исправления CONTEXT.02: baseline для `mode: ask` без явной сессии взят по фактической сессии, дельта посчитана, а не `unknown`.
- ⚠️ **`usage_update` не приходил вовсе.** `updates=0` при `update_count=9785` прочих апдейтов означает, что установленный CursorCLI не передаёт заполненность контекстного окна. Процент не вычисляется и не показывается — как и требовалось, честно недоступен.
- ✅ **Новых блокирующих записей нет.** №707 перешла в `events_archive` со `state=sent`; активная очередь: `captured=0`, `pending=1` (текущее задание №708), `uncertain=0`, `blockers=[]`. №684 остаётся `abandoned` с `manual_resolution: owner_closed_without_retry`, повторного исполнения нет. Исходящие `uncertain` не изменились: 42, новейшая 28.12 13:34:58 — до перезапуска.
- ✅ **Причина прошлого ISSUE устранена.** Установленная unpacked-копия — `work/bimg2b/extension_test` (путь задан в `tools/build_extension.py`). До обновления: `worker.js` SHA-256 `119e2217…`, `build-info.json` от 22.12, `build_check.state=source_changed`. После обновления: `worker.js` `7e1555f5…`, `build_check.state=**match**`, `warning=''` — расширение само подтвердило соответствие ожидаемой сборке.
- ✅ **Сборка выполнена штатным механизмом.** `tools/build_extension.py` (assemble + verify) в отдельный staging `work/m91325-staging/extension_test`; затем `tools/update_extension.ps1` с `-WhatIf` (план: ровно 2 файла) и применением. Изменились только `worker.js` и `build-info.json`; `core.js`, `content.js`, `return_dom.js`, `return_model.js`, `return_attachment_chooser.js`, `capture_trace.js`, `manifest.json`, `popup.*`, `capture_find.js`, `capture_markers.js` побайтно те же.
- ✅ **Идентичность и разрешения не изменились.** `manifest.json` совпадает с прежним по всем полям: `version 0.2.6`, `name «Bridge — test capture (B-IMG.2b)»`, `permissions` (8: activeTab, scripting, webNavigation, storage, alarms, nativeMessaging, debugger, downloads), `optional_host_permissions`, `background.service_worker`. Ключа `key` нет — ID остаётся производным от пути (`ldcimgpdmdkkcdbgjhpenbedlblegieb`). Native messaging host `com.bridge.experimental_handoff` и `allowed_origins` не трогались. `build` fingerprint `54f8357a…` не изменился, потому что считается из `core.js`/`return_dom.js`/`content.js`; изменился `source_files.worker.js` (`ad8634ea…` → `618486cd…`).
- ✅ **Новая диагностика в собранном worker.** `blockedNote` и `result.blockers` присутствуют в `work/bimg2b/extension_test/worker.js` (`7e1555f5…`).
- ✅ **Резервные копии.** Полная копия прежней установленной сборки: `work/m91325-staging/backup-installed-20261228-162521` (13 файлов, `worker.js` `119e2217…`). Штатная копия изменённых файлов: `work/m91325-staging/backups/20261228-162542` (2 файла). Откат: `tools/update_extension.ps1 -Rollback -BackupRoot work\m91325-staging\backups`.
- 🧪 **Проверки.** `python tools/build_extension.py --check` → `verified` (установленное совпадает с ожидаемой сборкой). `tests/test_m05_switch_rehearsal.py` — 5 passed (штатный упаковщик). Секретов и посторонних файлов в пакете нет (13 файлов, строгий скан по ключам/токенам/паролям — 0 совпадений). Исходники расширения не менялись ради сборки.
- ⚠️ **Активация в Chrome не подтверждена.** Файлы на диске обновлены, но загруженный в Chrome service worker перезагрузится только после «Reload» на `chrome://extensions`. До этого момента работает прежний `worker.js`. Перезапуск Bridge для расширения не нужен.
- ⏭️ Владельцу: одно действие — кнопка «Обновить» (Reload) у расширения `ldcimgpdmdkkcdbgjhpenbedlblegieb` в `chrome://extensions`, затем обновить вкладку ChatGPT. M5 не начинать.

### M9.13.26 — чрезмерная блокировка входящих команд и диагностика (28 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push не выполнялись. Production PID **7840** не перезапускался и не останавливался; его код старше правок. Рабочий `desktop_ui/dist` не менялся. Registry, очереди, привязки, история, старые uncertain и архивы не изменялись; сессии и модели не запускались.
- ✅ **Причина подтверждена на реальной записи.** `events_archive` №684: `state=abandoned`, `result=uncertain`, `reason=execution_outcome_unconfirmed`, `target=Helpdesk`, `owner_pid=1168` (умерший Production), `bridge_received_at_ms` 26.12, `recovered_at_ms` — 28.12 12:42 после рестарта. `NativeStore.receive` (`native_store.py`, блок `pending_or_uncertain`) отказывал любой новой записи того же pin и привязки, включая `bridge: list_agents`; отказ выглядел как один код без номера и причины. №703 прошёл только после ручного закрытия.
- ✅ **Первопричина блокировки, а не потери данных.** Запись была `uncertain`, а не `pending`: восстановление (`inbox_recovery.recover_pending` + `multi_agent._recover_claims`) корректно превратило брошенное исполнение в `uncertain` с `execution_outcome_unconfirmed`, но снять её может только владелец. Поэтому она лежала с 26.12 без terminal result и «заблокировала» приём только после того, как Bridge снова начал принимать команды. Отдельного дефекта восстановления не выявлено: `process_identity_state` не считает чужой/умерший PID живым, а `_recover_claims` не переигрывает задачу.
- ✅ **Исправлено — разрешённые чтения.** В общей грамматике `command_format.py` появились `READ_ONLY_ACTIONS` и `read_only_command(text)`: сообщение принимается как чтение, только если оно целиком состоит из одной управляющей строки `bridge: list_agents | list_projects | list_models | list_sessions | catalog | models | sessions` с точной арностью. Задачи, `target:`, `model:`/`mode:`/`session:`, `transfer_agent`, `rollback_agent`, `create_agent`, `update_agent`, `select_agent`, `create`/`select`, неизвестные и неоднозначные формы, лишние строки — не чтения и блокируются как раньше.
- ✅ **Гарантии сохранены.** Дедупликация `response_id` по `events`+`events_archive` идёт до проверки блокировки, поэтому исходная команда не может быть принята повторно. Проверяются pin, документ, lease, `binding_id`, `binding_epoch` (strict), происхождение, STOP и эпоха — без изменений. Чужая привязка или чужой pin по-прежнему не блокируют этот чат. Ручное закрытие `close_uncertain` не менялось и не переигрывает задачу.
- ⚠️ **Независимость проектов не включена.** Разные alias, `session_id` и id сообщений не доказывают независимость: у нескольких агентов один репозиторий, а `repo_key`-мьютекс живёт внутри очереди, не в приёмнике. Автоматически разрешать задачи другим проектам при открытой uncertain-записи — архитектурное решение, поэтому оставлена консервативная блокировка. Это вынесено владельцу отдельным пунктом, а не сделано самовольно.
- ✅ **Диагностика.** `IncomingBlocked` несёт `blockers`: `id`, `target`, `at_ms`, `age_ms`, `reason`, `state` — без текста задания, секретов и чужих привязок; отдаются все записи, от старых к новым. Native host передаёт их в ответе (`blockers`), расширение (`worker.js`) добавляет к статусу «№684 для Helpdesk — неподтверждённый результат выполнения. Откройте историю и проверьте запись. Автоматический повтор не выполняется» и число записей, если их несколько. `inbox_view` отдаёт `blockers` в снимок, мини-пульт показывает до трёх понятных строк вместо «не выполнена (pending_or_uncertain)». Прежний `last_issue` остаётся для прочих причин.
- 🧪 **Тесты.** Новые `tests/test_inbox_read_gate.py` (36) и `tests/test_inbox_read_behavior.py` (3, реальный stdio native-host как подпроцесс). Покрыто: старый uncertain Helpdesk + `list_agents`; все разрешённые чтения; повтор исходного задания; конфликтующая задача тому же исполнителю; неизвестный/неоднозначный адресат; несколько uncertain; другая привязка и эпоха; недостоверная идентичность источника; повтор сообщения; конкурентный приём; перезапуск; ручное закрытие без повтора; приоритет STOP; некорректный синтаксис; отсутствие секретов в диагностике. Смежная регрессия: 91 passed (extension handoff, gpt return integration, inbox owner close, transition recovery, architecture B). BRIDGE.CONTEXT.02: 53 passed, регрессии нет. UI: `tsc --noEmit` чисто, vitest 79 passed, временная сборка вне `dist` (`mini-DCp0LkfB.js` 82392 байта).
- ⏭️ Для активации нужны: обновление расширения Chrome (новый `worker.js`), пересборка `desktop_ui` и штатный перезапуск Production. Порядок совместим с M9.13.25/BRIDGE.CONTEXT.02. M5 не начинать.

### M9.13.25 — достоверность счётчика контекста CursorCLI ACP (28 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP сохранён, stash 3. Commit/push не выполнялись. Production PID **7840** (старт 28.12 12:21:33) не перезапускался и не останавливался; его код старше правок 14:10–14:15. Рабочий `desktop_ui/dist` не менялся. Registry, очереди, привязки, история и базы CursorCLI не изменялись; сессии и модели не запускались.
- ✅ **Причина 1 подтверждена.** В Ask без явного `session` начальное измерение бралось до определения сохранённой ACP-сессии (`_compaction_snapshot(getattr(task,'acp_session',''))` → пустой id), а prompt шёл в `task.chat_id`. Отсюда `during_task: unknown` у всех Ask-заданий.
- ✅ **Причина 2 подтверждена на фактических базах.** `read_compacted_context` ставил `reliability="confirmed"` при нуле распознанных сводок: `00001012` (8596 строк) и `00001011` (3531 строка) давали `count 0 / confirmed`, то есть «нет сжатий» было неотличимо от «формат не распознан».
- ✅ **Причина 3 подтверждена.** `last_at` подставлялся из mtime `store.db` при нулевом счётчике; у `00001012` это дата последней записи в базу, а не сжатия.
- ✅ **Исправлено — единое разрешение сессии.** `_acp_session_target(task, standalone)` вызывается один раз до измерения и определяет `session_id`, `new_session`, `read_only` одинаково для Ask без session, Agent, явного session и новой сессии. Начальное измерение идёт по этому id; при `new_session` или пустом id baseline помечается `baseline_missing` и не превращается в ноль. Конечное измерение сверяется с начальным: несовпадение даёт `session_changed` и `during_task: unknown`, а не отрицательную разницу. Transfer/rollback не менялись — смена сессии просто перестаёт вычитаться.
- ✅ **Исправлено — достоверность.** `count` теперь означает «обнаружено сохранённых сводок»; `reliability` — `confirmed` (сверено с архивом), `observed` (источник прочитан, но сверки нет), `partial` (источники расходятся), `unavailable`. `reason` называет причину: `format_unverified`, `archive_missing`, `archive_mismatch`, `store_unavailable`, `store_missing`, `baseline_missing`, `session_changed`, `run_interrupted`. Ноль обнаруженных записей остаётся полезным числом и печатается как `0`, но с оговоркой, что это не доказательство отсутствия внутренних сжатий. Дополнительно сохраняются `store_rows` и `store_summaries` для будущей диагностики формата.
- ✅ **Исправлено — дата.** Mtime SQLite и mtime сегмента больше не используются. Дата берётся только из `- Timestamp:` последнего архивного сегмента; при нуле сжатий времени нет вовсе.
- ✅ **Заголовок результата.** К прежним двум строкам добавлена третья, только при наличии оговорки: `context_compactions`, `compactions_during_task`, `compactions_note`. Позиция после `---` сохранена, квитанция установленного расширения не ломается; у Codex и других исполнителей полей нет. Старые сохранённые payload'ы не переписываются.
- ✅ **Интерфейс.** ProjectContext больше не считает запись без даты «Неизвестно»: показывается обнаруженное число, отдельно — «Последнее сжатие: Неизвестно», достоверность и причина. Порогов, тревожных цветов и рекомендаций не добавлялось.
- ✅ **Пассивная диагностика.** `usage_update` уже обрабатывался, но только для `used/size`. Теперь в `acp_diagnostics.usage` пишутся счётчики уведомлений, наличие полей `used`/`size`, число достоверных числовых значений, id начальной сессии, факт её доступности, `new_session` и причина счётчиков. Текстов, кадров и содержимого файлов нет; отдельных логов и процессов не создаётся.
- 🧪 **Тесты.** Новые `tests/test_context_metrics.py` (19) и `tests/test_acp_context_baseline.py` (9): 0→0, 9→10, несколько сжатий, отсутствие baseline, смена сессии, недоступная база, неподдерживаемый формат, расхождение базы и архива, отсутствие даты, повторное чтение без двойного счёта, сохранение накопленного счётчика, совместимость старых результатов, отсутствие чувствительных данных. Обновлены ожидания в `test_cursor_acp_store.py`, `test_compaction_counters.py`, `test_context_lifecycle.py`, `test_intelligent_handoff.py` — там, где старый ноль/`confirmed`/mtime был зафиксирован как правильный. Профильная и смежная регрессия: 207 passed. UI: `tsc --noEmit` чисто, vitest 79 passed.
- 🧪 **Фактическая проверка.** Реальные базы: `00001012` — 0 / observed / format_unverified / без даты; `00001013` — 10 / confirmed / архив 10 / дата `2026-12-21T…`; `00001011` — 0 / observed / без даты; `00001001` — 16 / confirmed / архив 16. Изолированный прогон DesktopApi на временной базе дал те же поля в UI-строке. Временная сборка UI вне `desktop_ui/dist`: `mini-8z_VhNLi.js` 81540 байт.
- ⚠️ **Что остаётся недоступным.** Установленный CursorCLI не присылает `usage_update` с заполненностью контекстного окна в проверенных заданиях, поэтому процент заполнения не показывается и не вычисляется. Реальное появление `usage_update` на живом задании этим этапом не подтверждено — тесты используют синтетические события, и это не доказательство работы установленного CLI.
- ⏭️ Для активации нужны пересборка `desktop_ui` и штатный перезапуск Production: исправлен Python-код и UI-исходники, рабочий `dist` не тронут. M5 и BRIDGE.CONTEXT.03 не начинать.

### M9.13.24 — автовозврат: UTF-8 кадр, очередь и ручное закрытие (27 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20. Commit/push этим этапом запрещены. Production PID **15668** (старт 13:00:08) не перезапускался. Установленное расширение и профиль Chrome не менялись. Живые отправки в ChatGPT не выполнялись.
- ✅ **Первопричина M9.13.23.** Кадр возврата собирался через `json.dumps` с ASCII-экранированием, поэтому кириллица раздувала JSON. `MAX_FRAME` остаётся **128000** байт. SKILLS.S1 `1f63d7da-00e7-455b-8561-9150f9cf57b1`: текст 36779 символов, payload 56770 байт UTF-8, старый кадр **135696**, новый UTF-8 кадр **57512**. SKILLS.S2 `0a0dbb17-f27a-4846-ab38-5cd3bbcc719c`: старый кадр **34713**, новый **14217**. `_poll` брал первую готовую запись привязки и при `return_payload_too_large` оставлял её `pending` без устойчивой причины, поэтому S2 не выдавался.
- ✅ **Очередь.** Штатный файл `owner-manual-returns.json` дополнен точными `item_id`/`task_id`/`digest` S1 и S2. Резервная копия: `%LOCALAPPDATA%\Bridge\state\gpt_return\backup-m91324-20261227T142315` (не в Git). При работающем Production `queue.json` напрямую не правился: записи применятся при следующем старте **до** публикации relay. На момент отчёта обе записи ещё `pending`, без `sending`. Тексты результатов совпадают с копией. 38 `uncertain` и остальные статусы не сбрасывались. После backup живой процесс только дописывал probes S1 (`return_payload_too_large` / `poll_started`).
- ⚠️ **Повторная доставка.** После UTF-8 оба кадра уже входят в 128000. Поэтому закрытие S1/S2 должно произойти до активации новой сериализации. Пока Production не перезапущен, действует старая проверка размера, S1 остаётся слишком большим и S2 не уходит.
- ✅ **Исправлено на диске.** Общий `encode_return_frame` пишет компактный JSON UTF-8 без ASCII-экранирования; им пользуются расчёт размера, HTTP relay и `native_host.write_message`. Постоянно слишком большой результат получает `not_attempted` / `return_payload_too_large` и `payload_frame_bytes`, текст сохраняется, следующая допустимая запись той же привязки выдаётся. Временные `held_*`, STOP, черновик, `uncertain` и `sent` не переведены на эту семантику. Выбор остаётся внутри `binding_id` и эпохи; независимая привязка не блокируется чужим отказом размера. История показывает причину, время в очереди, размер кадра и блокирующую запись. В карточке есть подтверждение «Отметить перенесённым вручную»; при `sending` закрытие отклоняется.
- 🧪 **Проверено.** Профильный pytest 111 passed (`test_gpt_return_frame.py`, `test_gpt_return_protocol.py`, `test_gpt_return_extension_integration.py`, `test_gpt_return.py`, `test_acp_protocol_gap.py`, `test_production_runtime.py`). TransferMini 61 passed. Изолированная очередь: слишком большой результат → `not_attempted` / `return_payload_too_large` (кадр 140377), следующий короткий проходит native host + relay, квитанция одна, после перезагрузки состояния сохраняются, ручное закрытие исключает повторную выдачу. Изолированная сборка UI вне `desktop_ui/dist` показала те же формулировки истории. Живая приёмка Chrome/ChatGPT не выполнялась.
- 👀 **Что уже загружено.** Native host Chrome перезапустился сам в 14:29:55 как PID **13808** и читает текущий `native_host.py` с диска. Production **15668** держит код до правок 14:24. Рабочий `desktop_ui/dist` от 22.12, исходники мини-пульта новее.
- ⏭️ Для активации владельцу: не удалять две новые записи из `owner-manual-returns.json`; собрать UI; штатно перезапустить Production; дождаться применения ручных закрытий до relay; не вставлять S1/S2 повторно. Обновление расширения для этого исправления не требуется. M5 не начинать.

### M9.13.22 — запуск Bridge после перезагрузки Windows (26 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20. Commit/push не выполнялись. Состояние Bridge, БД, настройки, история, токены и сессии не сбрасывались. Lock-файлы не удалялись.
- ✅ **Причина.** Перезагрузка 26.12 в 17:29:12 завершила Production PID **1168**. В `%LOCALAPPDATA%\Bridge\return-endpoint.json` остался дескриптор с `pid: 1168` и портом 50209. Процесса 1168 после загрузки нет (`tasklist`/CIM/снимок Toolhelp), порт не слушает. `OpenProcess(1168)` возвращает ошибку 5, а `_pid_alive` считает такой PID живым. `_relay_owner` поднимал `owner_conflict`, Production завершался с `production_return_endpoint_unavailable`. Ярлык `Bridge.lnk` при этом исправен: `pythonw.exe` → `launch_production.py` с `%LOCALAPPDATA%\Bridge`. После перезагрузки было 4 отказа владельца (PID 11504/8088/15516/4224); повтор `--dry-ui` дал тот же `owner_conflict`.
- ✅ **Исправлено.** `_relay_owner` больше не опирается только на `_pid_alive`. Прежний владелец жив, лишь если PID есть в текущем списке процессов; существующий PID с закрытым портом дескриптора тоже считается устаревшим. `_pid_alive` журнала отправки не менялся.
- 🧪 **Проверено.** Профильные тесты `test_gpt_return_protocol.py`, `test_gpt_return_extension_integration.py`, `test_production_runtime.py` — 73 passed. Штатный ярлык поднял Production PID **21180** в 18:09:04, окно «Bridge Production — проекты и задачи», статус «Интерфейс готов», relay `started`. Через ~30 с процесс жив и отвечает. 14 агентов на месте, контрольные ACP-сессии BridgeCursor/Helpdesk/M9TransferTest/BridgeDocs совпали, SHA `agents.json`/`transfer_mode_prefs.json`/`config.json` не изменились, очередь возврата и 607 файлов результатов на месте.
- ⏭️ Живые задания моделям не отправлялись. Helpdesk M9.21 не переисполнялся. M5 не начинать.

### M9.13.21 — изоляция проектов при подготовке контекста (23 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 124, stash 3. Commit/push не выполнялись. Production PID **1740** не перезапускался. Файлы Helpdesk и других проектов не менялись, привязки и переносы не трогались.
- ✅ **Причина (M9.13.20).** `_context_resolve_project` падал в fallback `self._logical_id(project_id, repo) == project_id`. `_logical_id` возвращает сам `copy_id`, когда у каталога нет `source_origin`, поэтому условие было истинно для всех 13 записей реестра и `matches[0]` давал первый по порядку репозиторий — Bridge. Перенос Helpdesk получал README, plan, MAP, DEV_HANDOFF и AGENTS проекта Bridge.
- ✅ **Исправлено.** Резолв идёт от реестра: `project_id` → множество папок агентов с этим id; одна папка — она и есть проект, несколько — отказ «Неоднозначный проект», ноль — точное совпадение ключа или отказ «Неизвестный проект». Выбора «первого попавшегося» больше нет. `transfer_cursor_cli_acp_session` дополнительно сверяет разрешённый проект с `agent.repo` и отказывает при расхождении. Оба пути — управляющие команды ChatGPT (`gpt_agent_commands._transfer_agent` → backend) и интерфейс Bridge (`DesktopApi.multi_agent_handoff`) — идут через один backend, поэтому исправление общее.
- ✅ **Структура проекта.** `_project_layout`: Git в корне либо в единственном репозитории первого уровня; несколько репозиториев — `ambiguous_repository` без угадывания, ноль — `no_repository`. Документы ищутся в порядке репозиторий → корень проекта, в каждом: корень, `docs-local`, `docs`. Поддержаны альтернативные имена `PLAN.md` и `HANDOFF_CURRENT.md`. Границы проверяются после `resolve`; симлинк за пределы проекта отклоняется. Обход — только сам проект и его прямые дети, без сканирования дерева и диска.
- ✅ **Чужое не подставляется.** Нет документа — источник помечается недоступным, `incomplete=True`, текст остаётся пустым. Текущая рабочая директория и глобальные источники не используются: путь всегда приходит из реестра агента.
- 🧪 **Фактические данные, только чтение.** Helpdesk → `C:\Dev\DS\Helpdesk`, Git `C:\Dev\DS\Helpdesk\helpdesk` (`dev2` @ `45734b2d`), README из репозитория, PLAN/MAP/HANDOFF_CURRENT из `docs-local`, 3819 символов, `incomplete=True` (нет AGENTS.md и ARCHITECTURE.md). BridgeCursor → корень, все шесть документов, 6681 символ, `incomplete=False`. SubRipper → `C:\Dev\DS\YouTube_Translator`, есть README и MAP, нет plan и DEV_HANDOFF, 3245 символов, `incomplete=True`. Чужого текста Bridge в Helpdesk и SubRipper нет.
- 🧪 **Тесты.** Новый `tests/test_project_context_isolation.py` — 9 passed: два проекта в одном реестре, перестановка порядка регистрации, несколько агентов одного репозитория, неизвестный проект, конфликт папок для одного id, вложенный Git с внешней документацией, отсутствие чужих документов, неоднозначные репозитории, отсутствующие документы без подстановки. Смежные наборы: 79 + 59 passed.
- ⚠️ **Осталось.** Личная история уже перенесённой сессии Helpdesk (`623daee5…`) загрязнена прежним контекстом — это данные сессии, не проектные источники; чистая подготовка теперь даёт только Helpdesk, но сама сессия не переписывается. Для живого переноса Helpdesk нужен AGENTS.md в проекте: без него `incomplete=True` и перенос откажет по замыслу.
- ⏭️ Для применения нужен перезапуск Production: исправлен Python-код. M5 не начинать.

### M9.13.19 — актуальный этап в переносе и счётчики сжатий в заголовке результата (23 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 120, stash 3. Commit/push не выполнялись. Production PID **1740** не перезапускался и держит код до M9.13.19. Реестр, привязки, inbox, расширение и файлы результатов не менялись.
- ✅ **Причина потери актуальности (диагностика M9.13.18).** `_document_marker` возвращал `_one_line(cells[1])` с дефолтом 190 символов, а строка «Сейчас:» в `plan.md` — 334 символа. `M9.13.17` начинался после 190-го и срезался вместе с хвостом `M9.13.16`; новая сессия видела последним этапом `M9.13.11`.
- ✅ **Исправлено.** `prepare_project_handoff` собирает этап из документов через `_stage_rows`: «Этап по plan.md» (маркер «Сейчас:», до 520 символов), «Текущая работа» (живой раздел `DEV_HANDOFF.md`, исторические «Ранее — …» не читаются), «Состояние реализации» (верхний раздел `MAP.md` без строки Git). Текущий этап не выводится из максимального номера; привязки к M9 нет — работают маркеры разделов, поэтому правило переносимо на другой проект. Лимит 12000 и приоритет решений/ограничений владельца сохранены.
- ✅ **Счётчики сжатий.** Для заданий CursorCLI в `BRIDGE_RESULT` добавлены `context_compactions` (общее число сжатий сессии после задания) и `compactions_during_task` (разница до/после той же сессии). Переиспользован локальный `read_compacted_context` + `public_compaction`, снимок «до» берётся перед исполнением. `unknown` вместо фиктивного нуля: нет данных, `reliability != confirmed`, уменьшение счётчика, смена или замена сессии. Сбой метрик не влияет на исполнение и возврат, дополнительных запросов к моделям нет. Поля стоят после `---`, чтобы совместимость квитанции установленного расширения не менялась; для Codex и других исполнителей конверт прежний.
- 🧪 **Тесты.** `tests/test_compaction_counters.py` — 11 passed: нет сжатий (известный 0), рост счётчика, неизвестные данные, частичная достоверность, смена и замена сессии, неизменный конверт для Codex. `tests/test_transfer_stage.py` — 8 passed: длинный этап не обрезан, этап из документов, разделение состояния проекта и личной истории, лимит сохраняет ограничения и не теряет этап. Смежные наборы: 117 + 162 passed.
- 🧪 **Актуальный этап в контексте.** Сформированный текст BridgeCursor — 6834 символа, `incomplete=False`; в разделе «Цель проекта и текущий этап» присутствуют `M9.13.19` (plan.md), «Текущая работа — M9.13.19» (DEV_HANDOFF.md) и `M9.13.19` (MAP.md), а `M9.13.17` остаётся в той же строке этапа. Строки этапа идут первыми в разделе, поэтому лимит срезает фон, а не этап.
- ⏭️ Для применения нужен перезапуск Production: исправлен Python-код. Живой перенос, ACP-сессии и запросы к моделям не выполнялись. M5 не начинать.

### M9.13.17 — компактный перенос получает содержимое последних результатов сессии (23 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 120, stash 3. Commit/push не выполнялись. Production PID **1740** (старт 22.12 22:15:14) не перезапускался и держит код до M9.13.16/M9.13.17. Реестр, привязки, inbox и файлы результатов не менялись.
- ✅ **Причина.** После M9.13.16 `prepare_session_transfer` получал пустые `result_rows` и писал только агрегаты исполнения. `read_result_rows` не отдавал `text`/`request_text`. Новая сессия не получала фактическую работу предыдущей.
- ✅ **Исправлено минимально.** `read_result_rows` сохраняет принадлежность и тексты привязанных записей. Генератор берёт последние содержательные задания и ответы переносимой сессии, цель/решения/ограничения/незавершённое/следующий шаг остаются из M4. Если у исходной сессии уже есть Cursor summary, оно добавляется справочно. Лимит 12000, секреты маскируются, исторические задания помечены как справочные и не для самостоятельного повтора. Дополнительных запросов к моделям нет.
- 🧪 **Фактическая проверка чистыми функциями, только чтение.** `M9TransferTest`: контекст 7007 символов, 8 разделов, `incomplete=False`; в тексте есть сведения из результата `c1eb852c-97e9-4980-9285-83cf7fd35567` (три контрольных маркера извлечены из файла результата, в код не записывались). `BridgeCursor`: 11593 символа, те же 8 разделов, `incomplete=False`, контрольные маркеры чужой сессии отсутствуют. Хеши результатов, `agents.json`, inbox и очереди возврата до и после совпали.
- 🧪 **Тесты.** `test_session_transfer.py`, `test_context_ownership_closures.py`, `test_acp_session_transfer.py`, `test_intelligent_handoff.py`, `test_context_lifecycle.py` — 55 passed. Смежный контур переноса (`test_acp_transfer_ui_backend`, `test_acp_transfer_commands`, `test_control_transfer_path`, `test_m9_transfer_acceptance`) — 57 passed. Documentation Gate `ok: true`.
- ⏭️ Для применения нужен перезапуск Production. Живой перенос, ACP-сессии и запросы к моделям не выполнялись. M5 не начинать.

### M9.13.16 — закрытые исторические результаты другого исполнителя больше не блокируют перенос (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 120, stash 3. Commit/push не выполнялись. Production (PID **1740** с 22:15:14, стартовал раньше правок 22:45–23:06), реестр, настройки, расширение Chrome, история и пользовательские базы не менялись. Перезапуска не было.
- ✅ **Причина M9.13.15 подтверждена воспроизведением на фактических данных.** В общей папке `C:\Dev\DS\ChatGPT_Cursor_Bridge` пять исполнителей: `BridgeCursor`, `BridgeCursor-Next`, `BridgeDocs`, `Codex`, `M9TransferTest`. У `Codex` нет `chat_id`, поэтому его владелец попадает в `ambiguous` (`desktop_service.multi_agent_handoff`). Ровно **14** исторических результатов Codex не имеют `session_id` (6 `stopped`, 6 `error`, 1 `abandoned`, 1 `uncertain`) и все имеют закрытые архивные записи inbox. `read_result_rows` возвращал `complete=False`, `handoff_state` — `incomplete=True`, и `transfer_cursor_cli_acp_session` отказывал строкой «Контекст переноса неполный».
- ✅ **Исправлено минимально.** `context_lifecycle.read_archive_closures` читает `events_archive` только на чтение и возвращает набор закрытий по `(task_id, project_id, alias, chat_id)`. `_closure_of` связывает результат с архивной записью по устойчивому `task_id`; `project_id`/`alias`/`chat_id` сравниваются **только если архив их записал** — отсутствие поля не считается ни подтверждением, ни противоречием, а присутствующее расхождение доказательством не является. `_ambiguous_verdict` снимает блокировку только когда закрытие доказано и запись не относится к текущему проекту/alias, не `running` и без `unconfirmed_pid`.
- ✅ **Защита сохранена.** Блокируют по-прежнему: активные операции, неподтверждённое завершение (`unconfirmed_pid`), записи текущего проекта и его alias, записи без проверяемой архивной связи, недоступные обязательные источники (`results`, `returns`, `inbox`, архив) и смена live lane во время чтения. Общая защита `incomplete` не отключалась, `prepare_session_transfer` продолжает отказывать при `incomplete=True`.
- ⚠️ **Семантика `uncertain`/`abandoned` не смягчена.** Ручное закрытие без повтора не доказывает отсутствие побочных действий. Такие записи дают отдельное предупреждение `closed_historical_risk` (`risk: true`, статус `blocked`) и никогда не повторяются автоматически. Содержимое чужих исторических результатов в передаваемый контекст не попадает.
- 📁 **Безопасная диагностика.** `multi_agent_handoff` возвращает `diagnostics`: `incomplete_reasons` (коды `lanes_changed`, `hub_unavailable`, `unproven_ambiguous_results`, `unreadable_result_files`, `results_unavailable`, `returns_unavailable`, `inbox_unavailable`, `archive_unavailable` с количеством), `warnings` (`closed_historical_unattributed`, `closed_historical_risk`), `archive_checked`, `closed_historical`. Только коды, счётчики и короткие формулировки — без секретов, путей и текста результатов.
- 🧪 **Фактическая проверка чистыми функциями на данных Production, только чтение.** `M9TransferTest`: привязанных записей 81, `complete=True`, закрытых исторических 14 (из них 2 с риском), недоказанных 0, `handoff incomplete=False`, контрольный `c1eb852c-97e9-4980-9285-83cf7fd35567` учитывается (`answered`, `has_result=True`, возврат `sent`). `BridgeCursor` — те же 81/14/0 и `incomplete=False`. Хеши файлов результатов и mtime inbox до и после чтения совпали.
- 👀 **Граница контрольного результата.** Передаваемый текст содержит только агрегаты («Незавершённых записей: 18», группы статусов) и не переносит тексты результатов: контрольные `СЕВЕРНЫЙ_МАЯК_8472` / индиго / датчик №37 в `transfer` отсутствуют **по замыслу генератора**, а не из-за нового фильтра. Запись учитывается в контексте, но её дословное содержимое в промпт не попадает. Подмешивания вручную не было.
- 🧪 **Тесты.** Новый набор `tests/test_context_ownership_closures.py` — **12 passed** (воспроизводящий отказ на пяти исполнителях, закрытие/риск/недоказанность, согласование владельца, блокировка running и `unconfirmed_pid`, отсутствие чужих текстов, read-only архив, inbox без таблицы архива, изолированный E2E с fake ACP). Широкая регрессия: 15 файлов — **205 passed** (включая `handoff`, `context_lifecycle`, ACP transfer, control transfer через `dispatch_once`). Documentation Gate `ok: true`.
- 🐛 **Побочно найден и закрыт регресс:** старые фикстуры создают inbox без таблицы `events_archive`; отсутствие таблицы теперь трактуется как проверяемый факт «архива нет», а не как недоступный источник. Битая БД по-прежнему `archive_unavailable`.
- ⏭️ Для применения нужен перезапуск Production: исправлен Python-код. До перезапуска поведение прежнее — живой PID **1740** (старт 22:15:14) держит старую версию в памяти. Живой перенос не выполнялся, ACP-сессии не создавались, запросы к моделям не запускались.

### M9.13.12 — доказанная причина сбоя transfer_agent и исправление (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 119, stash 3. Commit/push не выполнялись. Production, реестр, расширение и настройки не менялись.
- ✅ **Причина №623 доказана воспроизведением.** `cli_dispatcher/desktop_service.py`, `_run_gpt_agent_command`: `dict(ok=True, **execute(...))` падал с `TypeError: dict() got multiple values for keyword argument 'ok'`, потому что `gpt_agent_commands._transfer_agent` уже возвращает свой `ok`. `TypeError` не ловился (ловились только `ValueError`/`PermissionError`), исключение выходило из `on_agent_control`, и `bridge_gate` записывал начальное `'uncertain'`. После устранения первого `ok` всплыл второй такой же конфликт — `dict(action=command.action, **outcome)` при `action` внутри `outcome`.
- ✅ **Исправлено:** `_run_gpt_agent_command` собирает результат через `setdefault('ok')` и `setdefault('action')`, добавлена классификация непредвиденных исключений — `control_failed:<Type>` с этапом, без текста и секретов. Отказ до побочного действия остаётся доставленным ответом (`sent` + `ok:false`), а не молчаливым `uncertain`. Автоматического повтора нет.
- 🐛 **Второй доказанный дефект:** `transfer_cursor_cli_acp_session` вызывал `authorize_manual()`, который **сбрасывает `_stopped` в False**. STOP, нажатый во время подготовки контекста, стирался самим переносом. Добавлен `authorize_internal()` — выдаёт permit, не снимая STOP; перенос переведён на него. Явные ручные действия по-прежнему используют `authorize_manual()`.
- 🧪 `tests/test_control_transfer_path.py` (8) — путь через `_run_gpt_agent_command`; `tests/test_control_transfer_dispatch.py` (4) — полный путь через `bridge_gate.dispatch_once` с настоящим inbox, source, digest, lease; `tests/test_control_transfer_ui_blocking.py` (4) — синхронная блокировка, STOP до prompt, короткий путь опроса UI без команды. Итого 16 passed. Широкая регрессия — **160 passed**. Documentation Gate `ok: true`.
- 👀 **Риск блокировки UI подтверждён замером:** control-перенос выполняется синхронно внутри `get_auto_transfer_live_state`, поэтому опрос UI ждёт полного завершения (handoff + ACP prompt). STOP при этом работает: он проверяется до `session/prompt` и срабатывает за секунды, не дожидаясь конца. Рефакторинг не делался — дефект не доказан.
- ⏭️ Для применения нужен перезапуск Production: исправлен Python-код. Без перезапуска поведение прежнее.

### M9.13.9 — обновление расширения применено (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 115, stash 3. Commit/push не выполнялись.
- ✅ `Get-ExecutionPolicy -List`: `MachinePolicy` и `UserPolicy` — **Undefined**, принудительной корпоративной политики нет. Постоянные политики, реестр, `LocalMachine` и `CurrentUser` не менялись. Скрипт запущен отдельным процессом `powershell.exe -NoProfile -ExecutionPolicy Bypass -File` с абсолютными путями — разрешение действовало только на этот процесс.
- ✅ **Применено:** `-WhatIf` показал ровно 5 файлов без записи; реальный прогон обновил `build-info.json`, `capture_trace.js`, `content.js`, `core.js`, `worker.js`. Финальная сверка: SHA-256 всех файлов действующей сборки совпадают со staging (`ALL_MATCH=1`). Повторный запуск — «Nothing to update», изменений не вносит.
- ✅ **Резервная копия:** `C:\Dev\DS\ChatGPT_Cursor_Bridge\work\m9137-staging\backups\20261222-201708` — папка `files` с пятью прежними файлами (`build-info.json` 667, `capture_trace.js` 5530, `content.js` 7741, `core.js` 22425, `worker.js` 57998 байт) и `updated.txt` со списком. Откат: `.\tools\update_extension.ps1 -Rollback`.
- ✅ **manifest и разрешения не изменились:** SHA-256 `manifest.json` до и после совпадает (`C913A749…`), версия 0.2.6, разрешения `activeTab, scripting, webNavigation, storage, alarms, nativeMessaging, debugger, downloads`, поля `key` нет. Новых разрешений не добавлено.
- ✅ В установленных файлах присутствуют исправления: `WITNESS_TTL_MS`/`witnessedAt` (core), `streamWitness`/`sameBinding`/per-id `at` и отсутствие общего `witness_at` (worker), per-id передача в `seed` и отсутствие `witnessAt` (content), `witness_recovered` (trace).
- ⏸️ Chrome, расширение, Bridge и native-host **не перезапускались**. Живой native-host PID 18396 (с 19:04) по-прежнему держит старый `capture_trace.py` в памяти. Привязки и настройки не менялись.
- ⏭️ Для активации в браузере: «Перезагрузить» на карточке `ldcim…` в `chrome://extensions`, обновить вкладку ChatGPT (F5), нажать «Наблюдать». Для новых причин trace нужен перезапуск native-host.

### M9.13.8 — per-id TTL witness и скрипт обновления расширения (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 115, stash 3. Commit/push не выполнялись. Установленное расширение, Chrome и Production не менялись.
- ❌ **Уточнение к M9.13.7:** утверждение «эффективный TTL старых ID короче» было **неверным по направлению**. Фактически срок **продлевался**: `rememberWitness` перезаписывал `at` всех живых ID текущим временем, а `content.js` подставлял единый `witness_at` (время `hello`) каждому ID. При нескольких восстановлениях подряд witness жил бесконечно.
- 🐛 **Исправлено:** `liveWitness` возвращает `{id, at}` с исходной отметкой каждого ID; `rememberWitness` сохраняет время живых ID и обновляет его только при новом реальном `streaming` того же ID; `hello` больше не отдаёт общий `witness_at`; `content.js` передаёт массив `{id, at}` прямо в `Tracker.seed`, где `witnessedAt()` применяет TTL к каждому ID по его собственному времени.
- 🧪 `test_witness_ttl_perid.cjs` — 5 сценариев: streaming T0 → восстановление T0+9м → complete T0+11м без нового streaming = отказ; три восстановления подряд не продлевают срок; новый streaming обновляет время легально; разные ID держат свои отметки; Tracker применяет per-id TTL. Обновлены ожидания в `test_witness_worker.cjs`, `test_witness_scope.cjs` под формат `{id, at}`.
- 🧪 Все 14 extension-стендов PASS. Documentation Gate `ok: true`.
- 📦 **Staging пересобран:** `work/m9137-staging/extension_test` (assemble+verify). Отличаются 5 файлов: `build-info.json`, `capture_trace.js`, `content.js`, `core.js`, `worker.js`. `manifest.json` и разрешения идентичны действующей сборке (`activeTab, scripting, webNavigation, storage, alarms, nativeMessaging, debugger, downloads`).
- 🔧 **`tools/update_extension.ps1`** — проверка путей (существование, не та же папка, не вложенность), сверка разрешений и версии manifest, backup только заменяемых файлов, копирование только отличающихся, SHA-256 до и после, финальная сверка всего каталога, `-Rollback` из последнего backup, `-WhatIf`. Хеширование через .NET, чтобы работать под `-WhatIf`.
- ✅ **Скрипт проверен на временной копии** рабочего пакета: `-WhatIf` показывает план без записи; apply обновил 5 файлов и подтвердил SHA; повторный запуск — «Nothing to update»; `-Rollback` восстановил файлы байт-в-байт (сверка с исходными хешами); защита от одинаковых/отсутствующих/вложенных путей срабатывает. Действующее расширение не затрагивалось.
- 👀 **Перезапуск Python нужен.** `native_host.py` импортирует `capture_trace` на уровне модуля; живой процесс (PID 18396, с 19:04) держит старую версию в памяти. Без перезапуска native-host новые причины trace не принимаются, но захват и witness работают — они в расширении.
- ⏭️ Живая активация не выполнялась.

### M9.13.7 — проверка M9.13.6 и staging-сборка расширения (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 113, stash 3. Commit/push не выполнялись. Bridge и Chrome не перезапускались, установленное расширение не менялось.
- 📁 **Штатный путь сборки:** `tools/build_extension.py` → `work/bimg2b/extension_test`. **Фактический Production путь** подтверждён `Secure Preferences` профиля Chrome: `path=C:\Dev\DS\ChatGPT_Cursor_Bridge\work\bimg2b\extension_test`, `location=5` (unpacked), `from_webstore=false`, `version=0.2.6`, id `ldcimgpdmdkkcdbgjhpenbedlblegieb`. Native-host Production: `%LOCALAPPDATA%\Bridge\bridge_native.cmd`, тот же id в `allowed_origins`.
- 👀 **0.1.15 vs 0.2.6:** 0.1.15 — версия исходников `experiments/chrome_handoff/extension`, без `debugger`/`downloads`. 0.2.6 — версия собранного пакета: сборщик жёстко ставит `manifest["version"]="0.2.6"`, добавляет `debugger`+`downloads`, убирает `key` и переименовывает пакет. Это не рассинхрон, а два разных слоя.
- ✅ `debugger` и `downloads` — **уже существующие** разрешения рабочей сборки; новых не добавлено. Итоговый список: `activeTab, scripting, webNavigation, storage, alarms, nativeMessaging, debugger, downloads`.
- 🐛 **Найдено и исправлено два дефекта M9.13.6:**
  1. `witness_recovered` отсутствовал в allowlist `capture_trace.js` и `capture_trace.py` — диагностика восстановления превращалась в `unexpected_error`. Добавлен в оба списка.
  2. Witness записывался без сверки `binding_id`/`binding_epoch` отправителя: отложенный `note` старого content script после настоящего rebind создавал witness для новой привязки. Добавлена проверка совпадения с `verifiedSource`.
- 🐛 **Третий дефект:** TTL проверялся только при восстановлении. `Tracker` хранил witness без времени, поэтому ID, переданный в работающий Tracker, жил бесконечно. Теперь `Tracker.witnessed` — `Map(id → at)`, `Tracker.WITNESS_TTL_MS = 10 мин`, `witnessedAt()` отбрасывает просроченные; `seed` принимает `{id, at}` и обратносовместим с простым списком ID. Дополнительно закрыт случай A: witness-строка, отсутствовавшая при `seed` и появившаяся сразу `complete`, теперь проходит через `started` и эмитится один раз.
- 🧪 `test_witness_guards.cjs` (3 сценария), `test_witness_ttl.cjs` (4 сценария) — новые. Все 13 extension-стендов PASS. Python extension-набор — 168 passed. Documentation Gate `ok: true`.
- 📦 **Staging:** `work/m9137-staging/extension_test` собран штатным `assemble`+`verify`. `core.js`, `worker.js`, `content.js`, `capture_trace.js` отличаются от действующей сборки и содержат исправления; `manifest.json` совпадает. Рабочий пакет `work/bimg2b/extension_test` не перезаписан.
- ⏭️ Живая активация не выполнялась. Требуется решение владельца о замене файлов действующей сборки.

### M9.13.6 — witness наблюдавшихся ответов при переинъекции наблюдателя (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 109, stash 3. Commit/push не выполнялись. M9.06–M9.12 сохранены. Production не перезапускался, установленное расширение не менялось, реальные команды не исполнялись.
- 🐛 Причина потерь M9.13.1/M9.13.3: доказательство `in_progress` жило только в памяти `Tracker.started` (`core.js`). При переинъекции создавался новый `Tracker`, `started` обнулялся, а `note(streaming)` мог прийти уже после `session_missing` — worker его не сохранял. Ответ, ставший `complete` в этот момент, попадал в `seen` и терялся без диагностики.
- ✅ `core.js`: `Tracker.seed(shot, witnessed)` — ID из доверенного набора попадают в `started`, а не в `seen`; `Tracker.witnessed` хранит остаток. Ветка `emitted` разрешает witness-строку, даже если она совпала с anchor, при этом требуется настоящий маркер команды.
- ✅ `worker.js`: `streamWitness` в `chrome.storage.session` — только `response_id` и время, без текста. Scope `tabId|documentId|chatId|bindingId|bindingEpoch`, TTL 10 минут, не более 32 ID. Запись `note(streaming)` выполняется **до** проверки сессии и только при совпадении с последним `verifiedSource` того же документа. Выдача — в ответе `hello` (`witness`), чтобы content script получил её до `seed`. Очистка: настоящий `rebind`, смена документа/чата, STOP, отключение наблюдения, закрытие вкладки, `loading`, смена epoch. Доставленный кандидат удаляется из набора.
- ✅ `content.js`: `witness` из `hello` передаётся в `seed`; в `ready` добавлены `recovered_ids` для диагностики (количество, без текста).
- 🔒 Дедупликация не менялась: tombstone `seen:chat:response_id` ставится до native. Два одновременных кандидата одного ID дают один native-вызов, второй получает `duplicate`. Автоматического повтора при неопределённой доставке нет.
- 👀 Полностью пропущенный streaming не ослаблен: без witness-записи ход по-прежнему даёт `no_streaming_seen` и не эмитится. Положение строки после anchor как самостоятельное разрешение не используется.
- 🧪 `test_witness_recovery.cjs`, `test_witness_worker.cjs`, `test_witness_scope.cjs` — PASS. Все 11 extension-стендов PASS (`test_extension`, `test_rebind_document`, `test_capture_trace`, `test_channel_lifecycle`, `test_extension_return`, `test_native_reliability`, `test_extension_build`, `test_return_attachment_chooser`, плюс три новых). Python extension-набор — 81 passed. Documentation Gate `ok: true`.
- ⏭️ Живая проверка не выполнялась. Версия исходников расширения поднята до **0.1.15**; установленное расширение и Production не менялись.

### M9.12 — изолированная приёмка переноса M9.08–M9.11 (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 104, stash 3. Commit/push не выполнялись. M9.06–M9.11 сохранены. Production не перезапускался, реальных ACP-сессий не создавалось.
- 🐛 **Найден и исправлен дефект M9.11:** `DesktopApi.transfer_cursor_cli_acp_session` и `rollback_cursor_cli_acp_session` передавали keyword-аргументы в `_call(method, *args, startup_log=None)`, поэтому живая кнопка в UI падала с `TypeError` ещё до backend. Прокси переведён на позиционные аргументы, `transfer_from_ui`/`rollback_from_ui` принимают `expected_session_id` позиционно. Регрессия — `tests/test_m9_transfer_acceptance.py` (до исправления 18 FAIL, после — 19 PASS). Одна попытка исправления, остановка не потребовалась.
- ✅ Проверено реально: `DesktopApi` → `DesktopService` → `MultiAgentHub` → очередь/маршрутизация → `AcpCursorClient` (настоящий JSON-RPC клиент) → сохранение `agents.json` → повторное чтение после «перезапуска» → rollback → маршрутизация после возврата. Настоящие `prepare_project_handoff`, `prepare_session_transfer`, `assign_model`, `begin_transfer`/`activate_transfer`.
- 🎭 Имитировались только внешние зависимости: процесс CursorCLI (локальный скрипт `fake_acp.py` по argv), изолированный профиль (`nullcontext` вместо junction в реальное хранилище сессий) и транспорт доставки ChatGPT (перехват `_note_gpt_return_expects`).
- ✅ Матрица (19 сценариев PASS): сохранение alias/agent ID/project ID/model с `reasoning_effort=high`/mode/repo при смене только `acp_session_id`; порядок `initialize → authenticate → session/new → set_mode → set_config_option → prompt`; ограничения владельца в контексте, секрет не утёк, инструкция «подтверди и жди»; задание после переноса уходит в новую сессию, после rollback — в прежнюю; перезапуск читает `previous_acp_session_id`; rollback без нового prompt и без повторного исполнения; отказ `session/new`, отказ модели, падение процесса, пустой ответ и чужой токен оставляют прежнюю привязку; устаревшая карточка и двойное нажатие; неполный контекст не создаёт сессию; задание во время переноса отклоняется `acp_transfer_in_progress` и не теряется; STOP во время зависшего ACP возвращает управление без смены привязки; уведомление однократно, без дублей, при смене binding во время операции остаётся локальным.
- 🧪 `tests/test_m9_transfer_acceptance.py` — **19 passed**; backend-регрессия затронутых методов — **120 passed**; UI — **195 passed**. Documentation Gate `ok: true`.
- ⏭️ Живая приёмка владельцем не выполнялась. Реальный CursorCLI, реальные сессии и реальная доставка в ChatGPT не запускались.

### M9.11 — интерфейс переноса ACP-сессии (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 103, stash 3. Commit/push не выполнялись. M9.06–M9.10 сохранены. Production не перезапускался, живых ACP-сессий не создавалось.
- 🎨 `desktop_ui/src/ProjectContext.tsx`: основная кнопка «Перейти в новую сессию» в карточке выбранной сессии, «Подготовить перенос» осталась второстепенным действием. Заметки владельца необязательны и остались в раскрываемом блоке.
- 👀 Для CursorCLI ACP показываются агент, модель, режим и состояние привязки; UUID только в «Показатели и ID сессии». Счётчик сжатий стал фактическим числом «справочно»: убраны `N / 3`, полоски-ориентир, предупреждения и «Рекомендуется подготовить перенос». Порога и автоматического переключения нет.
- ✅ Статус операции без процентов; повторный запуск блокируется, навигация, обновление и STOP остаются доступны; модальных окон нет. Успех показывает «Контекст перенесён», новую сессию, модель и «Вернуться к предыдущей сессии» с встроенным подтверждением и пояснением, что история сохраняется и задания не повторяются. Ошибка показывает причину и фактическую привязку; при неуспехе кнопка повтора остаётся.
- 🔒 `transfer_cursor_cli_acp_session(alias, expected_session_id, notes)` и `rollback_cursor_acp_session(alias, expected_session_id)` отклоняют устаревшую карточку до старта и при смене привязки во время операции.
- ✅ `transfer_from_ui` фиксирует `binding_id` в начале операции и сверяет его перед доставкой. Без привязки, при её смене или выключенном автовозврате результат остаётся локальным (`no_binding` / `binding_changed` / `auto_return_off`); отказ доставки не отменяет смену сессии.
- 🖥️ RPC-прокси: `transfer_cursor_cli_acp_session`, `rollback_cursor_cli_acp_session`. `get_context_sessions` дополнен `model`, `mode`, `transfer_state`, `transfer_available`, `previous_session_id`, `rollback_available`.
- 🧪 `tests/test_acp_transfer_ui_backend.py` — 10 passed; `ProjectContext.transfer.test.tsx` — 11 passed; UI **195 passed**, `tsc --noEmit` ok, `npm run build` PASS с CSS isolation. Backend-регрессия затронутых методов — **120 passed**. Preview: `work/m9-visual/transfer_preview.py`, снимки `m9-transfer-idle/running/success/failed/refused.png`, `m9-transfer-mini-420.png` — все состояния 900px и мини-пульт 420px без горизонтального скролла.
- ⏭️ Живой перенос, живые уведомления и приёмка владельцем не выполнялись. Helpdesk не трогали.

### M9.10 — управляющие команды переноса и защита от конкурентных операций (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 101, stash 3. Commit/push не выполнялись. M9.06/M9.08/M9.09 сохранены. Production не перезапускался, живых ACP-сессий не создавалось.
- 🐛 Найдено в M9.09: `_acp_transfers` жил только в `DesktopService` и не был виден маршрутизатору. Новое задание во время переноса попадало в очередь lane, а не отклонялось. Смена модели/режима и прямая перепривязка во время операции не проверялись перед активацией.
- ✅ Исправлено: состояние переноса переехало в `MultiAgentHub._transfers` (`begin_transfer`/`end_transfer`/`transfer_state`/`activate_transfer`). `_route` при активном переносе возвращает `refused`/`acp_transfer_in_progress` и задание не ставится в очередь. `set_cursor_cli_preferences` и `bind_cursor_acp_session` во время переноса отклоняются. Перед активацией повторно сверяются чат, папка, прежний `session_id`, модель и режим; обходные записи ловятся этим recheck.
- ✅ Команды: `bridge: transfer_agent <alias>` и `bridge: rollback_agent <alias>` в `gpt_agent_commands.py` переиспользуют backend M9.09. Результат: `action`, `ok`, `operation_id`, `alias`, `project_id`, `previous_session_id`, `active_session_id`, `model`, `mode`, `confirmed`, `reason`. Неизвестный alias и не-CursorCLI агент дают структурированный отказ.
- ✅ `list_agents` дополнен обратносовместимыми `transfer_available`, `transfer_state`, `previous_session_id`, `rollback_available`. Содержимое контекста и секреты не выводятся.
- ✅ `DesktopService.notify_acp_transfer(outcome, gpt_binding=...)` ставит уведомление в существующую очередь возврата только при подтверждённом переносе, известной привязке и включённом автовозврате. Дубликат по `operation_id` не повторяется; ошибка доставки возвращает `failed` и не отменяет смену сессии.
- 🧪 `tests/test_acp_transfer_commands.py` — 19 passed; с `test_acp_session_transfer.py` и смежным ACP-набором — **98 passed**; полный `pytest tests/` — **1849 passed, 64 skipped**. Documentation Gate `ok: true`.
- ⏭️ UI не реализован. Живой перенос и живые уведомления не выполнялись. Helpdesk не трогали.

### M9.09 — безопасный перенос активной ACP-сессии (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 99, stash 3. Commit/push не выполнялись. M9.06 и M9.08 сохранены. Production не перезапускался, живых ACP-сессий не создавалось.
- ✅ Backend: `DesktopService.transfer_cursor_cli_acp_session(alias, notes='')` — меняет только `acp_session_id`. Alias, `project_id`, чат, папка, модель и режим сохраняются. Порядок: проверка исполнителя, занятости lane/очереди/STOP и действующей привязки → M4 handoff → `prepare_session_transfer` → `session/new` без записи в реестр → Ask → назначение модели M9.06 → один prompt с токеном `BRIDGE_ACP_TRANSFER_OK <token>` → атомарная `bind_acp_session(replace_session=previous)`.
- 🔒 Успех только при последней строке ровно `BRIDGE_ACP_TRANSFER_OK <operation_id>`. Пустой ответ, чужой текст, ошибка, timeout, STOP и неполный контекст оставляют прежнюю привязку. Дополнительных запросов модели нет. При смене исходной привязки во время операции активация отклоняется.
- 🗄️ Реестр хранит `previous_acp_session_id` в существующем `agents.json`; формат расширен обратносовместимо. `rollback_cursor_acp_session` возвращает прежнюю привязку без генерации; `previous_cursor_acp_session` читает сохранённое значение после перезапуска. Очереди, результаты, inbox и история не переписываются, старые задания не переисполняются.
- 👀 Гонки: словарь `_acp_transfers` не даёт двойному запуску начать вторую операцию; глобальная блокировка держится только на коротких участках реестра, а не на время ACP-процесса. При ошибке записи `bind_acp_session` сам возвращает прежнюю запись. M9.10 перенёс это состояние в `MultiAgentHub._transfers` и закрыл вход новым задачам и смену настроек.
- 🧪 `tests/test_acp_session_transfer.py` — 12 passed; профильный набор ACP/переноса — **78 passed**; расширенный ACP и контекст — **164 passed**; полный `pytest tests/` — **1829 passed, 64 skipped**. Documentation Gate `ok: true`.
- ⏭️ Не реализованы UI, GPT-команды и уведомление ChatGPT о переносе. Живой перенос не выполнялся. Команды и уведомление добавлены в M9.10.
- 👀 Остаток: подтверждение зависит от текста модели; при её отказе отвечать токеном перенос не активируется, привязка остаётся прежней. Helpdesk не проверялся и не менялся.

### M9.08 — компактный контекст для переноса ACP-сессии (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 98, stash 3. Commit/push не выполнялись. Прежний WIP и правки M9.06 сохранены. Production не перезапускался, живых моделей и сессий не запускалось.
- ✅ В `cli_dispatcher/handoff_recovery.py` добавлен `prepare_session_transfer`: строит компактный текст из существующего M4 handoff, второй системы хранения контекста нет. Ручной `prepare_project_handoff` и «Подготовить перенос» не менялись, кроме необязательного параметра `git=` для переиспользования уже прочитанного снимка.
- 📁 Разделы: идентификаторы агента/проекта/исходной сессии, рабочая папка + HEAD + ветка + WIP, цель и этап, решения/ограничения/запреты владельца, последние значимые результаты, незавершённая работа и безопасный следующий шаг, документация и Skills, инструкция новой сессии.
- 👀 Лимит 12000 символов сохранён. При сокращении первыми теряют строки результаты, документация, этап, Git и незавершённая работа. Решения, ограничения и инструкция не обрезаются; при неразрешимом превышении возвращается пустой `transfer`, `incomplete=True` и причина. Пустые заметки владельца отличаются от недоступного `AGENTS.md`.
- 👀 Секреты удаляются существующим `redact`; идентификаторы агента, проекта и сессии сохраняются. Исторические результаты помечены как справочные, инструкция требует подтвердить получение и ждать следующего задания. Счётчик сжатий остаётся информационным, порогов нет.
- 🧪 `tests/test_session_transfer.py` — 9 passed; вместе с `test_intelligent_handoff.py`, `test_context_lifecycle.py`, `test_acp_model_assign.py`, `test_cursor_acp_store.py`, `test_cursor_acp_gpt_route.py` — **66 passed**. Documentation Gate `ok: true`.
- ⏭️ Не реализованы и не проверялись: создание и замена сессий, UI, управляющие команды, уведомление ChatGPT о переносе. Следующий этап — по отдельному заданию.
- 👀 Остаток: Helpdesk с вложенным Git и внешним `docs-local` не проверялся; его структура не менялась. Живая передача контекста не выполнялась.

### M9.06 — назначение модели Cursor ACP (22 декабря)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 97, stash 3. Commit/push не выполнялись. Прежний WIP сохранён. Production не перезапускался. Живых запросов CursorCLI этот ход не делал. Documentation Gate: `ok: true`.
- 🐛 Причина: Bridge писал `selectedModelVariantId` в изолированный `acp-config.json` и принимал снимок `session/load` как подтверждение. Запрос модели строится `modelManager.buildRequestedModel()` из `cli-config.json`. Снимок ACP в режиме `variants` берёт `currentValue` из `acp-config.json`, поэтому подтверждение могло совпасть при глобальном Auto.
- 👀 Установленный CLI `2026.12.15-99da7c2`: `session/set_config_option` с `configId: "model"` вызывает `applyVariantModelConfigOption` → `setCurrentModelWithParameters` без раннего выхода при совпадении варианта. ID варианта — `variantStringRepresentation` вида `deepseek-v41-flash-1017[reasoning_effort=high]`. `reasoning_effort` входит в строку варианта, отдельного ACP-вызова нет. `session/set_model` идёт тем же путём, но возвращает `{}`. Каталоги CLI/ACP остаются под `CURSOR_CONFIG_DIR`, поэтому изолированный профиль Bridge не должен писать глобальный `~/.cursor`.
- ✅ Локально: после `session/new`/`session/load` и выбора режима Bridge вызывает `session/set_config_option` и проверяет `configOptions` до `session/prompt`. Снимок `session/load` больше не считается доказательством назначения. При явном выборе и отказе, пустом ответе, неоднозначности или несовпадении prompt не уходит. Создание ACP-сессии тоже назначает модель до seed. Диагностика различает `requested_model`, `assignment_method` и `assignment_confirmed`. Фактическая серверная модель без независимого доказательства не утверждается.
- 🧪 Офлайн: `tests/test_acp_model_assign.py` и смежная ACP-регрессия — **128 passed**. Живая проверка назначения и Usage не выполнялась.
- 👀 Остаток: подтверждение ACP в `variants` опирается на `acp-config.json`. Если `setCurrentModelWithParameters` тихо не применит модель, ACP всё равно может вернуть совпадающий вариант. Production PID 7804 этот Python ещё не загружал. Следующий шаг — минимальная живая проверка после отдельного GO, без начала следующих задач.

Роли документов: [README.md](README.md) — глобальная цель; [plan.md](plan.md) — план разработки, этапы и приоритеты; этот файл — фактическое состояние; [DEV_HANDOFF.md](DEV_HANDOFF.md) — передача работы; [docs/](docs/) — технические подробности. README меняется только с согласия владельца.

### Финальная Production-приёмка после рестарта владельца (21 декабря, 16:33)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 93, stash 3. Commit/push не выполнялись. Documentation Gate на старте: `ok: true`. Skills сверены: documentation-gate, git-workflow-agent-sync, verification-before-completion, ideas-and-code-map, coding-chat-defaults. Этот ход Production не перезапускал.
- ✅ Владелец самостоятельно перезапустил Bridge. Живой Production: PID **7804**, `pythonw launch_production.py --data-dir %LOCALAPPDATA%\Bridge --inbox %LOCALAPPDATA%\Bridge`, старт **16:15:52**, parent 19496. PID 5128 мёртв. Relay: pid 7804, порт **59130**, старт 16:15:53. Журнал: PID 5128 `closing` → `thread_stopped` `expected: true` → `closed` в 16:15:48, PID 7804 `started` в 16:15:53.
- ✅ Загрузка Python: процесс стартовал после правок `acp_cursor.py` 13:15:48, `multi_agent.py` 13:15:51, `desktop_service.py` 13:16:27 и pyc 13:16:52. На диске `protocol_gap` без лимита 20 000 байт, есть `acp_assistant_error`. Inbox №571 исполняется owner PID 7804, ACP node **8196** с 16:16:56 — ребёнок 7804. Ревизия подтверждена стартом процесса после патча и живым исполнением №571.
- ✅ UI 21.12: `desktop_ui/dist/index.html` 16:08:01 SHA256 `a79af031d047b859f1621a7c10ca213ffd9ea4c84681e2c4d8d15083f3c10836`, бандлы `index-D21FK9ys.js` / `chunk-BJe--O8k.js` / `mini-Clg_EMXa.js`. Живой мини-пульт Контекст 16:32: «Подготовить перенос», «Открыть оригинальные summary Cursor»; старой строки Compacted context нет. BridgeCursor 15/3, последнее сжатие 21.12.2026 16:30:12, источник `cursor_acp_store` confirmed. Снимки: `work/prod-accept-20261221/mini-context-now.png`, `mini-tasks-now.png`.
- ✅ Native Messaging / relay / ACP: HKCU `com.bridge.experimental_handoff` → `%LOCALAPPDATA%\Bridge\native-host.json` → `bridge_native.cmd`. Канал epoch 2. Живой host на 16:31: cmd **2392** / python **19956** с 16:31:36, parent Chrome. Inbox №571 захвачен 16:16:48, №572 захвачен 16:25:26 — оба owner 7804. Мини-пульт: GPT/CLI/Codex онлайн.
- ✅ Сохранность 16:33: 11 агентов, SHA `a18f40ca…`. Prefs `auto_send`/`auto_return` true, SHA `bbb0370a…`. Каталог SHA `4b3eba5a…`. Контексты 10 файлов, BridgeCursor 20/20. Результатов 496 после двух проб STOP; BridgeCursor по-прежнему 144. Activity 101. №561: `uncertain`, 27910 байт, SHA256 `b03122d1e58d3983f9c5de3d1887a193c18ca53e0b8a5756a4284b519e4b6d03`. №563: `answered` / `gpt_return_queued`, 482 байта, последняя строка RetriableError CANCEL. Исторические статусы не переписывались. Return queue 418: `sent` 339, `uncertain` 28, `not_attempted` 33, `cancelled` 14, `archived` 4, pendingish **0**, SHA `5c681ca4…` после штатного возврата №570. Исторические очереди не очищались.
- 🟡 Контрольная отправка: ChatGPT в закреплённом чате выдал блок `target: BridgeDocs` с маркером `BRIDGE_PROD_ACCEPT_OK`. Inbox №572 `pending`, route `0adf90aa-825`, очередь BridgeDocs = 1. Исполнение и возврат маркера в ChatGPT на 16:33 ещё не начались: BridgeDocs делит рабочую папку Bridge с занятым BridgeCursor №571, mutex `_may_start` держит очередь. №572 не отменялся. Полный возврат маркера станет наблюдаем после архива №571.
- ✅ STOP на отдельной задаче: ручная проба SearchCodex (`Search_JF`, Codex) шла ~43 с; на странице «Задачи» нажата только «Остановить SearchCodex». Результат `1a86b233-…` в 16:30:09 — `stopped`. BridgeCursor №571 продолжил работу, №572 остался в очереди, prefs остались true/true, глобальный STOP не нажимался. Проба SubRipper не использовалась как STOP: ACP вернул Workspace Trust Required для `YouTube_Translator`, trust не выдавался.
- 👀 Известные остатки, не потеря данных: основное окно Production по-прежнему показывает каталог R2 и «GPT: не подключён» / «Cursor: не найден» — это отдельный Project Loop, не отказ Native Messaging. №563 на Production остаётся историческим `answered`. 20 локальных коммитов не опубликованы. Codex D3 sandbox Python недоступен. HelpdeskCodex BLOCKED. SubRipper без Workspace Trust. M5 не начинался.
- ⏸️ Повседневный контур мини-пульта после рестарта подтверждён: загрузка, NM/relay/ACP, сохранность, inbound GPT→Cursor, адресный STOP. Полный возврат контрольного маркера №572 ещё в очереди за №571. Дальше пауза Bridge и Helpdesk Сергея. M5 не начинать. Повторный restart не нужен.

### Подготовка Production к паузе (21 декабря, 16:10)

- 📍 Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 93, stash 3. Commit/push не выполнялись. Documentation Gate на старте: `ok: true`. Skills сверены: documentation-gate, git-workflow-agent-sync, verification-before-completion, `C:\Dev\Skills\SKILLS_MAP.md`.
- ✅ Владелец 21.12 16:05: M4 считать принятым. Повторные тесты переноса не проводились. Ранее в новой ACP-сессии `00001002-0000-4000-8000-000000001002` handoff SHA256 `fef2f89aa3cd6b11d0f9e9652642fbbc4499d1efc31ecca670dc91aa50d76eaa` независимо восстановил цель, архитектуру, этап и ограничения; Git HEAD/WIP совпали. Старая сессия `00001001-…` не очищалась. Остаточные потери handoff: устаревший PID 21620 в known-errors, неполный список незавершённых ID. Это не откатывает принятие M4.
- 📍 Production на 16:09: PID **5128** с 12:57:02, relay pid 5128 порт **57161**. ACP node **21152** с ~16:04, ребёнок 5128, сессия `00001001-0000-4000-8000-000000001001`. Native host cmd **6020** / python **5716** с ~16:03. Процесс стартовал раньше правок классификации 13:15–13:16 и раньше сборки UI 16:08, поэтому в памяти старый Python и старый UI. PID не подтверждает загруженную ревизию. Production не перезапускался.
- 📁 На диске: `protocol_gap` без лимита 20 000 байт; `acp_assistant_error` помечает последнюю `Error: RetriableError:`; очередь доставляет `error`; `on_answered` сохраняет ошибку; история пишет `execution_status=error` отдельно от `gpt_return_status`. №561: `uncertain`, 27910 байт, SHA256 `b03122d1e58d3983f9c5de3d1887a193c18ca53e0b8a5756a4284b519e4b6d03`. №563: по-прежнему `answered` / `gpt_return_queued`, 482 байта, последняя строка RetriableError CANCEL. Исторические статусы не переписывались.
- 🧪 Полный pytest 21.12 14:36–15:04: **1802 passed, 64 skipped**. Повтор без причины не делался. Исходники классификации после того прогона не менялись.
- 👀 Очереди 16:09: inbox live только №**570** `pending` — текущая команда. Архив 569. Return queue 417: `sent` 338, `uncertain` 28, `not_attempted` 33, `cancelled` 14, `archived` 4, pendingish **0**. Исторические `uncertain` не очищались и не повторялись. Lane queues пусты, `max_parallel` 2. Transitions: 1 файл, owner PID 5128, alias BridgeCursor, inbox 570 — текущая задача. Quarantine нет. 11 агентов. Prefs `auto_send`/`auto_return` true. Результатов 493.
- 📁 UI: до сборки Production `desktop_ui/dist` был от 20.12 21:59, SHA256 `6739a6458287fe5a…`, без «Копировать полный summary». Копия: `work/m4-production-dist-backup-20261221-160721`, тот же SHA. `npm.cmd run build` 21.12 16:08: `index.html` SHA256 `a79af031d047b859f1621a7c10ca213ffd9ea4c84681e2c4d8d15083f3c10836`, совпадает с изолированной сборкой M4 `work/m4-handoff-integrated/dist`. В новом dist есть «Копировать сводку» и «Копировать полный summary». TypeScript и CSS isolation прошли внутри `npm run build`. Живой PID 5128 новый UI не загружал.
- ⏭️ Минимальное обновление — только после отдельного GO владельца. Этот ход restart не делал. Процедура ниже.
- 🚫 Живые ChatGPT → Cursor → ChatGPT, STOP и проверка сохранности после рестарта сейчас выполнить нельзя: нет GO на restart и на live send; restart остановит текущую ACP-сессию. После GO эти три проверки выполнимы: очереди без pendingish, prefs включены, baseline hashes записаны, локальные тесты доставки/STOP/restart уже есть.
- ⏸️ После GO и трёх проверок Bridge ставится на паузу. M5 не начинать. Следующий проект — Helpdesk Сергея.

#### Минимальная процедура обновления Production

Делать только после отдельного GO. Не `taskkill`. Не `prepare_install.py`. Не чистить `%LOCALAPPDATA%\Bridge`. Не повторять команду рестарта. Не очищать очереди вручную.

1. Дождаться архива текущей команды. Сверить: lane пусты, return pendingish 0. Исторические `uncertain` 28 / `not_attempted` 33 оставить как есть. Если появилась свежая задача или pendingish > 0 — остановиться.
2. Зафиксировать baseline: PID, relay, inbox last id, agents 11, BridgeCursor `00001001-…`, prefs, queue SHA `87e489dd…`, agents SHA `a18f40ca…`, prefs SHA `bbb0370a…`, catalog SHA `4b3eba5a…`, №561 SHA, №563 статус.
3. Трей Bridge → «Выход». Если пункта «Выход» нет — остановиться и сообщить, процесс не убивать.
4. Запустить ярлык `%USERPROFILE%\OneDrive\Desktop\Bridge.lnk`. Chrome должен сам переподнять native host. Команду рестарта повторно не исполнять.
5. Сверить новый PID ≠ 5128, relay pid совпадает с новым процессом, UI показывает «Копировать полный summary», 11 агентов, prefs, №561/№563 без изменений, результаты и история на месте.
6. Только после отдельного live GO: одна короткая цепочка ChatGPT → Cursor → ChatGPT с уникальным маркером; затем STOP; затем сверка сохранности. Старые результаты не переотправлять.
7. Откат UI при необходимости: скопировать `work/m4-production-dist-backup-20261221-160721` обратно в `desktop_ui/dist` и повторить шаги 3–5 только по новому GO.

#### Остаточные риски перед паузой

- Живой Production всё ещё PID 5128 со старым кодом и UI, пока нет restart GO.
- Restart останавливает ACP `00001001-…`; текущая сессия после выхода не продолжит этот ход.
- Трей «Выход» 20.12 один раз не находился. Повторный kill процесса запрещён.
- №563 на Production остаётся `answered`. Патч классификации действует только после загрузки нового Python.
- 28 исторических `uncertain` возвратов сохранены без автоповтора.
- Захват команды GPT по-прежнему 20 000 байт; кадр возврата `MAX_FRAME` 128 000.
- 20 локальных коммитов не опубликованы. Codex D3 sandbox Python недоступен. HelpdeskCodex BLOCKED.
- Живая тройка проверок после обновления ещё не выполнялась.

### Локальная проверка закрытия Bridge (21 декабря, 15:05)

- Git: ветка `cursor/autonomous-project-loop-f69a`, HEAD `90305eb8eb2cdcd098a7aeb3248bde1debc4e721`, origin `34028fd`, ahead 20, WIP 93, stash 3. Commit/push не выполнялись. Documentation Gate на старте: `ok: true`.
- Новая ACP-сессия `00001003-0000-4000-8000-000000001003` создана отдельно от живой `00001001-…`. Ход завершился `end_turn`. В prompt новой сессии нет файла `medication-reminders.mdc`, нет текста «Расписание таблеток» и «Фенотропил». Единственное вхождение имени `medication-reminders` — строка в `coding-chat-defaults.mdc`. Старая сессия и её store не очищались. Архив правила сохранён.
- На диске `protocol_gap` больше не отвергает ответ по лимиту 20 000 байт. `acp_assistant_error` помечает последнюю строку `Error: RetriableError:` как ошибку исполнения. Очередь может доставить текст при статусе `error`; `on_answered` сохраняет ошибку; история пишет `execution_status=error` отдельно от `gpt_return_status`. Захват команды GPT по-прежнему 20 000 байт, кадр возврата `MAX_FRAME` 128 000.
- Повторно: профильные ACP/return тесты 111 passed; смежные 91 passed. Полный `py -3.12 -m pytest tests -q --tb=line` завершён: **1802 passed, 64 skipped**, exit 0, 27 мин 29 с. Прогоны `523791` (77%) и `44152` (38%) ранее оборвались без итога.
- №561: архив inbox `abandoned`; файл `state/multi_agent/results/BridgeCursor/50496a0c-72ae-4ac4-84a6-6819fd01a30f.json` — `uncertain`, detail `Слишком большой ответ ACP`, **27910** байт, SHA256 `b03122d1e58d3983f9c5de3d1887a193c18ca53e0b8a5756a4284b519e4b6d03`. Отдельной записи возврата №561 нет. №563 на Production по-прежнему `answered` / `gpt_return_queued`, текст 482 байта, последняя строка RetriableError CANCEL. Исторические статусы не переписывались.
- Production: PID **5128** с 12:57:02, relay pid 5128 порт 57161, ACP node **2052** с 14:31:39, native host python **7012** с 14:32:55. Inbox live только №568 `pending` — текущая команда. Очередь возврата 415, pendingish 0. Процесс стартовал раньше правок классификации 13:15–13:16, поэтому новый Python в память не загружен. `desktop_ui/dist` от 20.12 21:59 старше изолированной сборки handoff 21.12 01:56. Production не перезапускался. Следующий шаг — отдельный GO владельца.

### ACP-сессия 00001001 — блокировка задачи правилом напоминания (21 декабря, 14:20)

- Источник: два живых файла с `alwaysApply: true` — user-level `~\.cursor\rules\medication-reminders.mdc` (mtime 2026-10-12 18:52) и родительский workspace `C:\Dev\DS\.cursor\rules\medication-reminders.mdc` (mtime 2026-10-12 10:27). У репозитория Bridge своего `.cursor/rules` нет. Bridge в prompt ACP правило не добавляет: `client.prompt(task.body)`.
- Read-only снимок `~\.cursor\acp-sessions\00001001-0000-4000-8000-000000001001\store.db`: хеши store/WAL/SHM до и после чтения совпали. В полных user-envelope сессии правило лежит как `always_applied_workspace_rule` с путём `C:\Dev\DS\.cursor\rules\medication-reminders.mdc`; отдельно встречается `~/.cursor/rules/medication-reminders.mdc`. 14 из 66 user-blob содержат полный envelope с правилом. Follow-up user-blob хранят только новый запрос, без повторной записи правил.
- Все 12 compaction-сегментов этой сессии содержат имя файла правила, маркер workspace-inject и текст слота. Это архив прошлых prompt, не отдельный загрузчик правил.
- В store ровно два ответа ассистента с текстом «14:00 — Фенотропил, 1 таблетка. Выпил?»: row 10674 после задачи паузы, начатой в 13:38, и row 10684 после system notification в 13:50. Блокировка следует из пункта правила: в живом окне до слота ждать «выпил» и не продолжать код/планы/коммиты. Cursor не останавливал инструменты отдельным механизмом.
- На ходе диагностики в 14:19 правило снова было в контексте агента, напоминание не выдавалось: слот уже прошёл. Правила не менялись, история и store не очищались, Production не перезапускался.
- 21.12 после разрешения владельца удалены активные копии: `~\.cursor\rules\medication-reminders.mdc` и `C:\Dev\DS\.cursor\rules\medication-reminders.mdc`. `~\.cursor\rules` — junction на `C:\Dev\Skills\rules`, поэтому user-level удаление сняло и файл библиотеки Skills. Архив `~\.cursor\rules_old_20261130\medication-reminders.mdc` сохранён, SHA256 без изменения. Остальные `.mdc` в user-level и `C:\Dev\DS\.cursor\rules` сохранили прежние хеши. `coding-chat-defaults.mdc` по-прежнему упоминает имя `medication-reminders` в списке файлов, сам файл правила больше не существует. История ACP и Summary не очищались. Проверка новой сессии `00001003-…` записана в верхнем блоке локальной проверки 15:05.

### ACP №561 и №563 — сверка после сбоя CursorCLI

- №561 (`50496a0c…`): архив inbox `abandoned`, результат `uncertain`. В сохранённом результате 27 910 байт UTF-8. Три сообщения из read-only снимка той же ACP-сессии совпали с результатом целиком. Записи в очереди и квитанции доставки нет. Лимит 20 000 снят только из `protocol_gap`, а оставшийся разрыв протокола сохраняет текст. Тесты подтверждают ответ на 28 000 байт, сохранение при ошибке доставки и отсутствие повтора в проверенных сценариях. Захват команды и лимит кадра возврата этим патчем не менялись.
- №563 (`922c44b7…`): запуск ACP prompt в 21:33:09.646 UTC 20.12, активное время 1 599 969 мс, бюджет 0, ожидание разрешений 0. Последний `agent_message_chunk` в 21:59:49.600 содержал HTTP/2 CANCEL. В 21:59:49.948 записан код выхода 1 после запроса завершения процесса при cleanup. Инициатор отмены потока неизвестен. Квитанция доставки текста ошибки в GPT записана в 21:59:57.248, уведомление `delivered` в 22:00:05.705.
- Статус №563 в истории `completed` ошибочен. `protocol_gap` допускает связанный `end_turn` с непустым текстом ошибки. Локальная проба это воспроизводит. Callback очереди ставит `answered` и `gpt_return_queued`; история отображает `answered` как `completed`. Квитанция подтверждает доставку сообщения об ошибке. Успешный исход исполнения не подтверждён.
- 🟡 21.12 локальный патч классификации: если последняя непустая строка ответа ACP начинается с `Error: RetriableError:`, DesktopService возвращает `error` и сохраняет полный текст. Очередь может доставить этот текст; `on_answered` больше не переписывает `error`/`uncertain`/`stopped`/`unavailable`/`refused`/`budget_exhausted` в `answered`. История оставляет `execution_status=error`, доставка читается отдельно из `gpt_return_status`. Лимиты ACP, handoff и Cursor Summary не менялись. Исторический результат №563 на Production не переписывался.
- 🧪 Локально: `tests/test_acp_protocol_gap.py`, `tests/test_cursor_acp_development.py`, `tests/test_acp_cursor.py`, `tests/test_acp_live.py`, `tests/test_cursor_acp_gpt_route.py`, `tests/test_gpt_return_extension_integration.py`, `tests/test_codex_completion_split.py`, `tests/test_gpt_return.py` — 111 passed. Смежные `tests/test_context_lifecycle.py`, `tests/test_task_activity.py`, `tests/test_gpt_return_protocol.py`, `tests/test_cursor_acp_store.py` — 91 passed. `TransferMini.test.tsx` — 60 passed. Подтверждены успех исполнения + доставка, ошибка исполнения + доставка текста ошибки, успех исполнения + ошибка доставки без потери 28 000 байт, сохранение текста при `protocol_gap`. Production не перезапускался и новый код не загружал. Живой повтор №563 не выполнялся. Commit/push нет.
- `523791.txt` обрывается после 77% полного pytest, финального итога и exit code нет. Повторно прошли 47 профильных Python-тестов и 67 UI-тестов. Новейший агентный handoff готов офлайн: документ восстановления и оригинальные summary просматриваются и копируются отдельно. Приёмки владельцем нет. Endpoint и последняя запись запуска relay указывают на PID 5128, фактически загруженная ревизия не подтверждена. Рабочий `desktop_ui/dist` старше изолированной сборки handoff.

### M4 — Prototype A, восстановление контекста (21 декабря)

- Офлайн-прототип и три материала сравнения находятся в `work/m4-prototype-a/`. Новый handoff — 2191 символ, техническая память и первоисточники вынесены отдельно. Утверждения имеют статус, время и доказательство. Отчёт Astra в доступных материалах не найден, гипотеза проверена по данным из задания.
- BridgeCursor: в текущем снимке 9 summary и 9 архивных сегментов. После последнего сегмента сохранён отдельный результат `stopped`; подтверждение его доставки в прочитанной очереди не найдено. Снимок сводки помечен неполным, живые lane не запрашивались.
- Проверено: 7 регрессий Prototype A и 23 профильных теста M4. Documentation Gate прошёл штатным Python владельца. Текущий процесс Production и PID relay endpoint совпали (21620 на момент сверки). Фактически загруженная версия и E2E не проверены. Production и исходные базы Cursor не менялись.
- Слепая оценка A/B/C завершена на одном срезе. Три независимых сеанса получили по одному тексту и восемь одинаковых вопросов. Оценки из 16: A — 2, B — 9, C — 15. Критических нарушений в ответах не выявлено. Вариант C восстановил актуальный этап и безопасный следующий шаг, но ему не хватило времени наблюдения и явного списка устаревших фактов. [Отчёт и ответы](work/m4-prototype-a/evaluation-run-01/REPORT.md). Production и код M4 не менялись.
- Повторная слепая оценка на SubRipper: по два независимых сеанса одной модели на формат. Из 16 баллов A получил 2/2, B — 8/7, C — 16/16. В C добавлены время формирования, даты фактов, пять отдельных состояний и максимум две поправки к архиву. Читатели C сохранили запреты владельца и восстановили актуальный шаг; один читатель B перенёс прежний commit/push в остаток работ без текущего допуска. [Отчёт и новый handoff](work/m4-prototype-a/evaluation-run-02/REPORT.md).
- Проверки повторного этапа: 10 тестов прототипа, 23 теста backend M4; в SubRipper 63 прошли и 1 пропущен. Прототип готов к согласованию ручной read-only интеграции M4. Рабочий M4, Production и исходные базы Cursor не изменялись. Живая приёмка и проверка автоматического извлечения фактов ещё открыты.
- После GO генератор Prototype A перенесён в `cli_dispatcher/handoff_recovery.py`. «Подготовить перенос» теперь строит датированный локальный handoff, показывает Git/Production/приёмку раздельно, обнаруживает расхождения и хранит ссылки на источники. Полные исходные summary Cursor открываются и копируются отдельным действием с маскированием. Исходная сессия и очередь не меняются.
- Изолированная сборка и примеры лежат в `work/m4-handoff-integrated/`. Прошли 27 профильных тестов Python, 10 регрессий прототипа, 184 UI-теста, TypeScript и проверка изоляции CSS. На сохранённых данных BridgeCursor и SubRipper доступны 9 и 5 оригинальных summary. Хеши проверенных DB/WAL/SHM и файлов состояния совпали до и после чтения. Production не обновлялся и не перезапускался, M4 ждёт ручной приёмки.
- 21.12 изолированная визуальная демонстрация на мини-пульте 460 и 960: BridgeCursor `9 / 3`, 9 оригинальных summary, handoff 2840 знаков при наблюдении PID 21620; SubRipper `5 / 3`, 5 summary, handoff 2125 знаков. Копия handoff содержит время формирования, источники и открытые ID; копия summary отдельная и совпадает с просмотром. У BridgeCursor показана поправка «Устарело. PID 18916 → PID 21620». Изолированная реплика без живого hub помечает снимок неполным. Снимки: `demo-*-handoff-*.png`, `demo-*-summary-*.png`, отчёт `visual-demo-report.json`. Production **21620** не перезапускался и новый UI не загружал. Commit/push нет.
- 21.12 владелец подтвердил: оригинальные Cursor summary оставлять без изменений. Handoff переделан как документ восстановления контекста для нового агента: инструкция продолжить разработку, восемь разделов, происхождение фактов, без ISO на каждой строке и без `[G]`/`[D1]`/`[C1]` в основном тексте. Копия handoff больше не добавляет список ID и ISO-источники. Оригинальные summary по-прежнему открываются и копируются отдельно. Слепые оценки A/B/C сохранены как базовая линия: Bridge A=2, B=9, C=15; SubRipper A=2/2, B=8/7, C=16/16. Проверки: 42 профильных Python-теста M4/прототипа, 184 UI-теста, TypeScript, изолированная CSS-изоляция. Образцы: BridgeCursor 10 summary, SubRipper 5 summary; хеши DB/WAL/SHM и state совпали. Изолированный UI: `work/m4-handoff-integrated/dist`. Production **21620** и `desktop_ui/dist` не менялись. Commit/push нет. M4 ждёт ручной приёмки нового handoff.
- 21.12 диагностика inbox №561 без исправлений. Команда BridgeCursor / `cursor_cli` стартовала 01:48:13, ACP prompt 01:48:49, `end_turn` около 02:04:19. `protocol_gap` отверг накопленный текст ассистента: лимит 20000 байт UTF-8 в `cli_dispatcher/acp_cursor.py`. В store той же сессии три текстовых сообщения хода: 215 + 211 + 27484 = **27910** байт, превышение 7910. Одно последнее сообщение уже 27484 байт (+7484). Символов в последнем сообщении 17418 — лимит сработал по байтам, не по символам. Tool-result и JSON-RPC `session/prompt` этим лимитом не меряются. Bridge записал `uncertain` с пустым `text`, автовозврат в GPT не ставил. Полный ответ остался в `~/.cursor/acp-sessions/00001001-…/store.db` и в хвосте activity (SHA256 последнего сообщения совпал). Официальный результат `results/BridgeCursor/50496a0c-….json` текста не содержит. Тот же рисунок `uncertain` + пустой `text` уже был у Helpdesk 18.12 и CursorCLI 15.12. Production **21620** не перезапускался, лимит и протокол не менялись, commit/push нет.
- 21.12 минимальный патч на диске: искусственный лимит 20000 байт в `protocol_gap` снят. Реальный потолок последующей передачи — кадр GPT return `MAX_FRAME` 128000 байт JSON; ответ 28000 байт в этот кадр входит. Захват команды GPT по-прежнему 20000 байт и не менялся. При оставшемся `protocol_gap` DesktopService сохраняет собранный `text`. Тесты подтверждают сохранность ответа при сбое доставки и отсутствие повторного исполнения. Результат №561 восстановлен из снимка ACP store: `text` 27910 байт UTF-8, статус оставлен `uncertain`, запись возврата отсутствует. На момент патча Production **21620** продолжал работу. Commit/push нет. Локальная классификация ACP после этого закрыта отдельным патчем; см. верхнюю сверку №561/№563.

### 🚨 Восстановление после перезапуска Production — 20 декабря, 20:30

- Выключение не было самопроизвольным сбоем процесса. В **20:30:03** журнал `%LOCALAPPDATA%\Bridge\state\desktop_events.jsonl` записал штатное закрытие PID **17216**: `relay_lifecycle` `closing` → `thread_stopped` с `expected: true` → `closed`. Тот же рисунок был у предыдущего штатного выхода PID 11816 в 19:43. Журнал Application за 20:28+ ошибок не показал.
- Причина: предыдущий ход интеграции M4 запустил помощник `work/m4-visual/_restart_production_now.py` — трей «Выход» и ярлык `Bridge.lnk`. Команда оборвалась в чате, но выход и повторный старт успели выполниться. Это остановило инфраструктуру, через которую шла ACP-задача.
- Остановлены: Production **17216** (старт 19:43:21) и его WebView; ACP-исполнитель той сессии, дочерний к 17216. Native host после обрыва канала переподключился из Chrome: сначала PID 16196 с 20:32:34, затем Chrome снова поднял host PID **17548** в 20:39:37 через `bridge_native.cmd`. Этот ход Host не перезапускал. Chrome не закрывался Bridge (`chrome_teardown: skip`).
- Снова запущен ярлыком: Production **9148** в 20:30:12, UI готов 20:30:33. Текущая ACP-сессия **8080** с 20:31:42, родитель 9148. Этот восстановительный ход Host, ACP и Production не завершал и повторно не перезапускал. Сборку не повторяли.
- `desktop_ui/dist` уже был от **20.12 19:40**: `index.html` SHA256 `9B9051F046ADB619CAC79C21C4A1CF5E4926582D8CE65301D83974FA18B7A58D`, бандлы `index-D0EScnYi.js` / `mini-CREp1AeV.js` / `chunk-CpK0V_uc.js`. Резервная копия 18.12: `work/m4-production-dist-backup-20261220-193922`, `index.html` SHA256 `C24F857D4D4D4EF27A944B317C2443D85261DBE75F62B7EEDB8B3CAEA6C4A735`. Откат возможен копированием обратно, не выполнялся.
- Данные `%LOCALAPPDATA%\Bridge` на месте: 11 агентов в `agents.json`, Codex-сессии Codex/SearchCodex, контексты проектов, `transfer_mode_prefs.json` (`auto_send`/`auto_return` true), каталог Production, история activity. Commit/push нет.

### D1 — Documentation Gate (20 декабря)

- Согласованы роли документов. Противоречия «MAP = план» и «MAP = только история» сняты в действующих инструкциях. Validator не реализовывался. Код Bridge и Production этим этапом не менялся.

### D2 — read-only Validator (20 декабря)

- Общий Validator: `C:\Dev\Skills\tools\validate_project_docs.py`. Тесты: `C:\Dev\Skills\tools\test_validate_project_docs.py`. Проверяет наличие README/plan/MAP/DEV_HANDOFF/`docs/`, Git HEAD, ветку, upstream, WIP и поля/свежесть DEV_HANDOFF. Смысл произвольного текста не разбирается. WIP и ahead/behind не ошибки. Если после записанного SHA были только коммиты документации, handoff не считается устаревшим.
- Офлайн: `py -3.12 -m pytest tools/test_validate_project_docs.py -q` в `C:\Dev\Skills` — 8 passed. Прогон на Bridge: ok, HEAD `90305eb`, ветка `cursor/autonomous-project-loop-f69a`, ahead 20, WIP присутствует и не считается ошибкой.
- Оставшиеся заголовки D1 в parts/PROMPT/HANDOFF_CURRENT/UI_PLAN поправлены точечно. Runtime Bridge и Production не менялись. Commit/push не выполнялись.

### D3 — практическая проверка Gate (20 декабря)

- CursorCLI ACP видит `documentation-gate` среди 69 команд. Живой `agent -p` нашёл навык, прочитал README/plan/верх MAP/DEV_HANDOFF и сам запустил Validator: `ok: true`, HEAD `90305eb`, ветка `cursor/autonomous-project-loop-f69a`, WIP 89 не ошибка. Хеши README/plan/MAP/DEV_HANDOFF/AGENTS после прогона не изменились.
- Codex нашёл `$documentation-gate`, прочитал те же документы и сверил handoff с Git. Автозапуск Validator начат, но не завершён: в `codex exec --sandbox read-only` не исполняются `py` и `Python312\python.exe`, хотя строка PATH эти каталоги ещё содержит. Запасной `Cursor_TTS\.venv` ссылается на отсутствующий Python 3.13 (`VALIDATOR_EXIT=103`). Вне sandbox `py -3.12` работает. Причина не чинилась вслепую.
- Офлайн: pytest Validator 8 passed. Изолированные fixtures: допустимый WIP — ok; устаревший handoff после code commit — `stale_handoff_head`; после обновления MAP/plan/DEV_HANDOFF — ok, note `handoff_head_docs_only`. Повторный прогон на Bridge после правок D3: ok, WIP 89.
- README и Production не менялись. Существующий WIP сохранён. Commit/push не выполнялись.

#### Исправления по независимому аудиту

- Ошибка Git теперь означает «Проверка недоступна» и даёт ненулевой код выхода. Отключены необязательные блокировки Git и вызов fsmonitor. Неверный или отсутствующий Workdir отклоняется. Исключение для коммитов документации проверяет историю, поэтому коммит кода с последующим revert оставляет handoff устаревшим.
- Полный прогон Validator: 13 тестов и 2 подслучая прошли. На Bridge получено `ok: true`, хеш Git-индекса совпал до и после проверки. Проверка выполнялась штатным Python владельца. Автозапуск внутри Codex sandbox остаётся недоступным и отложен.

### M4 — страница сессий по согласованному макету (20 декабря)

- «Контекст» открывается из верхней панели основного окна и из мини-пульта рядом с настройками. «Назад» в шапке мини-пульта возвращает на главную. Большая карточка показывает выбранную сессию, остальные сессии видны в списке по три с раскрытием всех.
- Исправлено холодное открытие: M4 читает типизированные записи реестра, а до запуска диспетчера использует существующие `agents.json` и `codex_sessions.json`. Выбранная для просмотра карточка хранится в `context_view.json` каталога экземпляра, поскольку WebView работает в приватном режиме. Выбор карточки не меняет рабочую привязку исполнителя.
- «Подготовить перенос» заново читает сводку проекта. Отчёт можно дополнить решениями и прогрессом и скопировать со всеми открытыми ID. Выбор новой сессии и отправка остаются ручными, история исходной сессии сохраняется.
- У Codex `contextCompaction` подтверждён для App Server, тогда как исполнение в Bridge использует `exec --json`. ACP `compaction_update` требует объявить `session.compaction`; действующий клиент CursorCLI этого не делает. Обе карточки показывают «Неизвестно». Пороги 2 и 3 испытаны на синтетических данных с разными ID сессий, новые обращения к моделям не выполнялись.
- Сценарий приёмки мини-пульта: `work/m4-visual/mini_context_preview.py`. Снимки изолированной сборки: `m4-mini-home-460.png`, `m4-mini-context-460.png` и `m4-mini-context-960.png` в той же папке. Расширенная аналитика остаётся в Backlog.
- Точечные исправления после предварительного одобрения дизайна: мини-пульт оставляет нижний отступ у страницы «Контекст», чтобы последние строки и «Свернуть список» прокручивались целиком над STOP; основное окно показывает только сессии выбранного проекта; выбор карточки возвращает её в видимую область; счётчик сжатий без подтверждённого `last_at` показывается как «Неизвестно». Регрессии: `ProjectContext.test.tsx`, `TransferMini.test.tsx`, `tests/test_context_lifecycle.py`.
- Повторная проверка изолированного стенда 20 декабря: `py -3.12 -m pytest tests/test_context_lifecycle.py -q` — 8 passed; `npm test` в `desktop_ui` — 182 passed; `npx tsc --noEmit` — ok; изолированная сборка Vite в `work/m4-visual/mini-dist` и `session-dist`. `mini_context_preview.py` и `session_preview.py` — PASS. STOP: после прокрутки до конца страница и последний элемент остаются выше панели (`pageBottom` 494, `stopTop` 506). Фильтр основного окна: в списке только сессии Bridge, чужие Portfolio/Search_JF/Helpdesk не показаны. После выбора Portfolio карточка вернулась в видимую область. Без `count`+`last_at` карточка показывает «Неизвестно»; на фикстуре с подтверждёнными данными полоски совпали с `2 / 3` и `3 / 3`. На 460 следующая строка списка может обрезаться нижней границей прокрутки над STOP; после прокрутки последние кнопки видны целиком. Снимки стенда: `work/m4-visual/m4-mini-context-460.png`, `m4-mini-context-460-selected.png`, `m4-main-context-960-expanded.png`, `m4-main-context-960-transfer.png`, `m4-mini-context-460-transfer.png`. Передача PNG в ChatGPT этим ходом недоступна: M5 не реализован.
- Интеграция в Production после GO владельца: копия dist 18.12 сохранена, `npm run build` выполнен 20.12 в 19:40, процесс 17216 поднялся в 19:43 и загрузил эту сборку. Повторный выход 17216 в 20:30 описан выше. Текущий PID 9148 стартовал уже после сборки 19:40.
- Живая проверка PID 9148 без повторного выхода, без перезапуска Host и без STOP: в основном окне видны «Контекст» / «К проекту»; выбран YouTube_Translator, карточка CursorCLI · SubRipper, сжатия «Неизвестно», список не показывает чужие проекты. «Подготовить перенос» собрал локальную сводку и кнопку «Копировать сводку»; копирование и отправка не выполнялись. В мини-пульте «Контекст» открывает рабочие сессии; после прокрутки «Показать все (7)» и «Лимиты аккаунта» остаются над STOP; выбор BridgeDocs поднимает карточку в текущую сессию. Снимки: `work/m4-visual/recovery-main-maximized.png`, `recovery-main-context-topmost.png`, `recovery-main-after-restore.png`, `recovery-main-transfer-result.png`, `recovery-mini-home-again.png`, `recovery-mini-context.png`, `recovery-mini-context-scrolled.png`, `recovery-mini-after-select.png`.
- Наблюдения после первой живой проверки: в каталоге Production сейчас sandbox R2 (`YouTube_Translator` / `hello_ba970b02`). В основном окне при ширине около 1100 шапка может обрезать «Контекст»; на развёрнутом окне кнопка видна.
- Повторная визуальная приёмка владельцем **не принята**. На мини-пульте у привязанной CursorCLI · BridgeCursor: сжатия «Неизвестно», «Подготовить перенос» неактивна, текст «Сводка доступна для проектов, открытых в Bridge». Снимок: `work/m4-visual/m4-reject-mini-context-live.png`, детали `m4-reject-mini-details-live.png`.
- Причина отказа в сводке: `get_context_sessions` заполнял `project_id` только если `agent.repo` совпадал с открытым каталогом `self.projects`. Каталог Production сейчас содержит лишь R2-копии, поэтому у BridgeCursor `project_id` был `null`, хотя реестр, `contexts/BridgeCursor.json` (20 задач / 20 результатов) и `results/BridgeCursor` (125 файлов) на диске есть. Совпадение с каталогом было только у SubRipper через `source_origin` YouTube_Translator, поэтому основное окно на выбранной копии могло готовить сводку.
- Сжатия: это не ошибка чтения и не пустой счётчик. Текущие маршруты не отдают подтверждённый compaction: ACP `initialize` не объявляет `session.compaction`, Codex идёт через `exec --json`. Код ставит `compactions=None`. Совпадения слова «compaction» в activity — текст поиска/правок исходников, не события протокола. Выдуманные числа не подставлялись.
- Показатели CLI BridgeCursor на живом PID 9148: «неизвестно». Наблюдения usage живут в памяти процесса и пишутся только после завершённого prompt при валидном `usage_update` / `turn.completed.usage`. В activity этих событий нет: `usage_update` в журнал задач не пишется. Текущий prompt ещё не завершён, прошлые завершённые ходы этого процесса валидного usage в UI не оставили.
- Исправление на диске: M4 резолвит проект по зарегистрированному repo, даже если папки нет в открытом каталоге. `multi_agent_handoff` принимает этот ключ. Регрессии: `test_registered_session_handoff_without_opened_catalog_project`, `test_compaction_text_in_activity_is_not_a_confirmed_count`, UI `mini context prepares a handoff...`. Проверки: `tests/test_context_lifecycle.py` — 10 passed; `npm test` — 183 passed; `npx tsc --noEmit` — ok. Реплика копии Production-state: у BridgeCursor `project_id=07fd76d139fd25b4`, сводка читается, `compactions=None`, observation на реплике пуст.
- Живой PID 9148 новый Python не загружал: Bridge целиком не перезапускали. На Production мини-пульт по-прежнему показывает старый отказ. Подхват исправления потребует загрузки нового кода процесса; этот ход Host, ACP и Production не останавливал. Commit/push нет.
- Применение исправления в работающий Production 20.12 вечером: отдельного Python-backend нет. `launch_production.py` держит в одном процессе PID 9148 UI, `DesktopService`, relay возврата (`return-endpoint.json` pid 9148, порт 52180) и дочерний ACP. Текущий ACP node **17644** (старт 20:54:17) — ребёнок 9148. Native host **20492** живёт отдельно, родитель Chrome. Горячей перезагрузки модулей нет. Второй экземпляр блокируют `desktop.lock`, `ChannelLease` и владелец relay. Штатное закрытие вызывает `hub.stop_and_wait()` и останавливает ACP. Поэтому backend нельзя перезапустить, сохранив Relay и ACP. Эксперименты с инъекцией, tray «Выход» и убийством процесса не выполнялись.
- Живая проверка после отказа применять небезопасный перезапуск: мини-пульт PID 9148 по-прежнему показывает CursorCLI · BridgeCursor, сжатия «Неизвестно», неактивную «Подготовить перенос» и текст «Сводка доступна для проектов, открытых в Bridge». Session id `00001001-0000-4000-8000-000000001001`, показатели CLI «неизвестно». Снимки: `work/m4-visual/m4-apply-mini-context.png`, `m4-apply-mini-details.png`. Основное окно открыто на выбранной R2-копии YouTube_Translator: карточка SubRipper, сводка готовится и копируется («Сводка скопирована»). BridgeCursor в основном окне нет, потому что страница «Контекст» основного окна ограничена выбранным проектом каталога, а Bridge в каталоге Production сейчас нет. Снимки: `m4-apply-main-context.png`, `m4-apply-main-copied.png`. PID 9148, ACP 17644 и native host 20492 после проверки живы. Повторная реплика: `REPLICA_PASS`. Commit/push нет.
- 21:03: владелец разрешил контролируемый перезапуск Production ради M4. Перед выходом: PID 9148, native host 20492, ACP 17560, Relay порт 52180. Lane-очереди пусты, возвратов в полёте нет. Inbox `pending` только №550 — текущая команда перезапуска; B1 не должен исполнять её повторно. Копия dist: `work/m4-production-dist-backup-20261220-210318`.
- Первая попытка помощника в 21:04 не нашла tray «Выход» и Production не остановила. Повтор в 21:05:32 выполнил штатный выход PID 9148: `relay_lifecycle` `closing` → `thread_stopped` `expected: true` → `closed`. Chrome не закрывался. Ярлык `Bridge.lnk` поднял Production **18916** в 21:05:49, UI готов 21:05:56. Relay нового процесса: pid 18916, порт **63582**. Native host Chrome поднял сам: PID **9540** в 21:05:54. ACP после простоя появился как **19324** в 21:07:35, родитель 18916, когда пришла следующая задача. Повторно Production не выключали.
- Состояние сохранилось: 11 агентов, BridgeCursor session `00001001-0000-4000-8000-000000001001`, `transfer_mode_prefs.json` auto_send/auto_return true, каталог R2, контексты, результаты BridgeCursor 128 файлов. Событие №550 после рестарта в архиве как `stopped`, повторно не исполнялось.
- Исправление загружено: мини-пульт PID 18916 показывает BridgeCursor, «Подготовить перенос» активна, текст про открытые проекты исчез. Сводка собрана, после прокрутки «Копировать сводку» дала «Сводка скопирована»; буфер содержит `Источник: CursorCLI · BridgeCursor · 00001001-…` и локальную сводку. Сжатия остаются «Неизвестно». Снимки: `work/m4-visual/m4-restart-mini-context.png`, `m4-restart-mini-transfer.png`, `m4-restart-copy-scrolled.png`, `m4-restart-copy-after.png`.
- Сводка SubRipper с основного окна до рестарта совпадает с диском: последний подтверждённый итог `6f1ba585-…`, незавершённая `d1ee8c9d-4627-4e52-b1f9-ef0894d986fc`. У этой задачи исполнение `answered`, результат сохранён 11.12 17:32:23; автовозврат в GPT `not_attempted` / `preflight_send_button_missing` в 17:32:30. Сводка показывает это отдельно: «итог: answered, возврат: отправка не выполнена». Повторной отправки не делали.
- M4 ещё не принят владельцем вручную. Основное окно после рестарта отдельно не перепроверяли: оно было свёрнуто, сводку BridgeCursor подтвердили в мини-пульте. Commit/push нет.
- Сверка 21:15 без повторного выхода: Production **18916** и ACP **19324** живы; Relay по-прежнему pid 18916 порт **63582**. Native host **9540** уже нет: Chrome в 21:12:50 сам поднял host **21992** через `bridge_native.cmd`, родитель Chrome 22384. Этот ход Host не перезапускал. 11 агентов, сессии BridgeCursor/SubRipper, prefs, каталог R2, контексты и результаты на месте. Inbox №551 — текущий отчёт статуса, `pending`. Реплика сводки SubRipper с живого state совпадает со снимком основного окна до рестарта: последний итог `6f1ba585-…`, незавершённая `d1ee8c9d-…` с `answered` и возвратом «отправка не выполнена».
- READ-ONLY исследование локальной истории CursorCLI 20.12 вечером. Установленный CLI: `2026.12.15-99da7c2`. Живой ACP Bridge хранит сессию не в `~/.cursor/chats` и не в IDE `state.vscdb`, а в `~/.cursor/acp-sessions/<session>/store.db` (`meta` + content-addressed `blobs`). Для BridgeCursor `00001001-…` JSON-blobs читаются: system/user/assistant/tool, у tool есть `toolName` и `result`. Рядом есть архив сжатий `~/.cursor/projects/C-Dev-DS-ChatGPT-Cursor-Bridge/agent-transcripts/00001001-…/compaction/` (INDEX + 7 segment markdown) и 7 user-blobs `<conversation_summary>`. Это настоящие compacted summary Cursor, не сводка M4. JSONL этой ACP-сессии нет. Образцы Nexting/`state.vscdb` и episodic-memory/`cursor-session` этот ACP store не покрывают. Чтение `mode=ro` шло при живых Production 18916 и ACP 12416. UI M4 по-прежнему ставит `compactions=None`: локальные файлы не контракт ACP. Код M4 не менялся.
- GO 20.12 21:36: локальный compacted context подключён к M4 на диске. Адаптер [cursor_acp_store.py](cli_dispatcher/cursor_acp_store.py) копирует `store.db`/`WAL`/`SHM` во временный каталог и открывает копию `mode=ro` + `query_only`. Исходные файлы BridgeCursor и SubRipper после чтения сохранили SHA256. Счётчик — user-blobs, которые начинаются с `<conversation_summary>`; упоминание закрывающего тега внутри текста больше не обрезает сводку. Архив `compaction/` даёт время и сверку числа сегментов. Проектная сводка Bridge и compacted context Cursor идут раздельно; в копируемый текст входят источник, время и достоверность, секреты маскируются.
- Живая проверка адаптера без остановки сессий: BridgeCursor `00001001-…` — 8 summary / 8 сегментов, `confirmed`, время `2026-12-20T16:38:26Z`, последний summary 17060 знаков. SubRipper `00001014-…` — 5 / 5, `confirmed`, время `2026-12-11T12:51:19Z`. У SubRipper архив на диске есть, вопреки более ранней записи исследования. Изолированная реплика DesktopService с домашними store: BridgeCursor `compactions.count=8`, `multi_agent_handoff` вернул отдельный `compacted_sessions`. Production **18916** и ACP **2804** после чтения живы. Native host Chrome поднял сам: PID **18360** в 21:50:34. Этот ход Host не запускал и не останавливал.
- Офлайн после интеграции: `tests/test_cursor_acp_store.py` + `tests/test_context_lifecycle.py` — 23 passed; `npm test` в `desktop_ui` — 184 passed; `npx tsc --noEmit` — ok. Живой мини-пульт Production новый код не загружал: перезапуск не делался. На PID 18916 сжатия по-прежнему показывает старый UI. Commit/push нет. M5 не начинался.
- GO 20.12 21:56 на загрузку compacted context в Production. Существующая копия `work/m4-production-dist-backup-20261220-210318` целая: 7 файлов, SHA256 совпали с тогдашним `desktop_ui/dist`, `index.html` `9B9051F0…A58D`. Новую копию не создавали. `npm run build` выполнен в 21:59: `index.html` SHA256 `6739A6458287FE5AD774E2ED0C0AA49DF50DAE877C24487634921F1F5573091D`, бандлы `index-k-FEVALq.js` / `mini-LsKoSIzk.js` / `chunk-BRpYXWO0.js`. В `chunk-BRpYXWO0.js` есть `Compacted context Cursor` и `compacted_sessions`.
- Перед выходом: Production **18916**, ACP **18892** (21:55:55), native host **12956** (21:57:33), Relay pid 18916 порт **63582**. 11 агентов, BridgeCursor `00001001-…`, prefs auto_send/auto_return true, каталог R2, результаты BridgeCursor 131. Lane-очереди пусты, возвратов в полёте нет. Inbox `pending` только №554 — текущая команда GO.
- Штатный выход в 21:59:41 не выполнен. Помощник `_m4_controlled_restart.py` нашёл tray-иконку Bridge и сделал right-click, но пункт «Выход» в меню не появился: `tray item not found: Выход`. Production не останавливался. Повторный выход и второй запуск не делались. После отказа живы PID 18916, ACP 18892, native host 12956, Relay 63582. Живые проверки 8/5 сжатий, полного compacted context и копирования на Production UI не проводились: процесс новый Python/UI не загружал. Dist на диске уже новый. Commit/push нет.

### Инструкции Bridge — формат команд (20 декабря)

- Канон ChatGPT: [BRIDGE_PROTOCOL.md](BRIDGE_PROTOCOL.md). Управление — один блок `@bridge` / `@endbridge` с одной строкой `bridge: …` без `target:`. Задание — тот же блок с обязательной первой строкой `target: <alias>`. Смешение `target:` и тела `bridge: …` Bridge отклоняет как некорректную команду управления. Строка без маркеров не исполняется. Примеры в ограждении, цитате и с отступом парсер игнорирует. Лимит ответа 20 000 байт UTF-8.
- Исправлены противоречия: `docs/parts/13-multi-agent-routing.md` больше не показывает голые `bridge: …` и не ставит `CURSOR_TASK` основным форматом новых заданий; README разделяет два формата; ARCHITECTURE и `docs/parts/INDEX.md` ссылаются на канон.
- Офлайн без Production-задач: `tests/test_handoff_command_format.py` + `tests/test_gpt_agent_commands.py` — 31 passed; `node experiments/chrome_handoff/test_extension.cjs` — PASS; разбор успешных и отказных примеров протокола — PASS, включая CRLF, регистр маркеров, ограду, отсутствие `target:` и смесь `target:` + `bridge: list_agents`. `create_agent` / `select_agent` / `update_agent` проверялись только разбором, без исполнения.
- Skills `C:\Dev\Skills` отдельного навыка `@bridge` не содержат. `cursor-dispatch` — другой launcher Codex→Cursor, не протокол ChatGPT Bridge.
- Публикация отделена от 20 локальных ahead-коммитов и текущего WIP: коммит `e0e6b81e1936edd7c9d3a23c05db2cccb163b03e` на `docs/bridge-command-format`, родитель `34028fd`. В коммите только `BRIDGE_PROTOCOL.md`, `README.md`, `ARCHITECTURE.md`, `docs/README.md`, `docs/parts/INDEX.md`, `docs/parts/13-multi-agent-routing.md`. Рабочая ветка `cursor/autonomous-project-loop-f69a` на origin осталась `34028fd`. Код Bridge, M4, M5 и Production этим этапом не менялись. Локальные правки инструкций в рабочей копии остаются WIP и на рабочую ветку не коммитились.

### Документация — ревизия и архив (20 декабря)

- Снятые дубли и старые handoff перенесены в `docs/archive/superseded/`: `plan.txt`, `Bridge_plan_TZ.txt`, `docs/TZ.txt`, `HANDOFF_CURRENT.md`, `docs/PROMPT_FOR_AGENT.md`, `UI_PLAN.md`. Публикуемые отчёты M0/B сохранены в `docs/archive/reports-2026-12/`. Локальные диагностические оригиналы, включая `ACP_AUTH_DIAGNOSTICS.txt`, остаются на диске и в публикацию не входят. Индекс: [docs/archive/README.md](docs/archive/README.md).
- Удалены только однозначные временные журналы `_launch_probe.log` (пустой) и `_launch_error.log` (21 октября). `_react_r2_launch_error.log` оставлен: на него ссылается MAP. `SANDBOX.md`, `CONTEXT_LIFECYCLE_RESEARCH.md`, `docs/CHRONICLE.md` и `docs/reports/` не удалялись.
- В действующих инструкциях сняты остатки «MAP = очередь»: `cli_dispatcher/README.md`, `docs/TZ.md`, быстрый обзор `plan.md`. Исторические ноябрьские тексты в архиве сохранены как снимки.
- M4 WIP, Production и runtime не менялись. Skills не трогались. Commit/push не выполнялись.
- Documentation Gate после ревизии: `py -3.12 C:\Dev\Skills\tools\validate_project_docs.py --root C:\Dev\DS\ChatGPT_Cursor_Bridge` — `ok: true`, HEAD `90305eb`, ветка `cursor/autonomous-project-loop-f69a`, ahead 20, WIP присутствует и не считается ошибкой. Автозапуск Validator в Codex sandbox по-прежнему отложен.

## 🚫 BLOCKED — регистрация HelpdeskCodex (Codex) на C:\Dev\DS\Helpdesk

Штатного способа **нет**. Проверено read-only, реестр не менялся.

**Факт 1.** `projects()` отдаёт Codex-ключи только из двух источников:
- зарегистрированные агенты с `executor='codex'` (сейчас `Codex` → Bridge, `SearchCodex` → Search_JF);
- неиндексированные пути из `_cursor_cli_projects()` = `self.projects` (R2 sandbox: hello + copy_YouTube_Translator) + `cursor_cli_store.cwd` (= `C:\Dev\DS\Search_JF`).

**Факт 2.** `C:\Dev\DS\Helpdesk` **отсутствует** в этом пуле. Кодекс-ключа для него не существует.

**Факт 3.** `Helpdesk` уже занят агентом `cursor_cli` (repo `C:\Dev\DS\Helpdesk`, ACP-сессия `00001013…`). `_gpt_codex_binding` отвергает чужой executor на том же alias.

**Факт 4.** Legacy `create`/`create_agent` требует **существующий** проект из `projects()`. Создать проект «с нуля» через эти команды нельзя — только сессию внутри известного проекта.

**Следствие.** Ни `create_agent Codex …`, ни legacy `create` не могут зарегистрировать `HelpdeskCodex` для этого пути. Codex CLI установлен (`codex.exe` найден), но проекта нет.

**Что нужно (не сделано, требует решения владельца):** добавить `Helpdesk` в пул проектов работающего экземпляра — либо через `add_local_project` (создаст disposable-копию в sandbox, не оригинал), либо через экземпляр с реальными проектами (launcher отсутствует, см. RELEASE.3).

Рефакторинг не начинался, код и реестр не менялись.

## BACKLOG — Production и управление контекстом

Архитектура согласована владельцем 18.12.2026, последовательность M0–M5 и
техника M0.1–M0.3 — [part14](docs/parts/14-production-storage.md), [part15](docs/parts/15-native-messaging-production.md). Регистрация
HelpdeskCodex выше остаётся BLOCKED.

| Этап | Статус |
|---|---|
| **M0.1** — постоянный каталог, backup, миграция, изолированный launcher | 🟡 выполнен офлайн (`storage_root.py`, 29 тестов, пробная миграция); реальная миграция ждёт GO |
| **M0.2** — два источника (`--inbox`), защита цели, прерывание/повтор/откат, согласованный backup | 🟡 выполнен офлайн (52 теста, сквозная миграция 18 шагов); реальная миграция ждёт GO |
| **M0.3** — Native Messaging: независимость Production/Sandbox, пересоздание привязки, отсев устаревших команд и возвратов, единоличное владение каналом, восстановление регистрации Windows | 🟡 выполнен офлайн (`native_channel.py`, 41 тест + JS lifecycle + сквозной прогон 16 шагов); реальное переключение ждёт GO |
| **M0.4 / M0.4.1** — Production-сервис и восстановление задач из JSON-журнала | Штатный и аварийный пути проверены офлайн. Перед извлечением сохраняется полная задача; неподтверждённое исполнение защищено от повтора |
| **M0.5a** — подготовка переключения и отката | Скрипты Audit/Rehearse/Apply и откат проверены офлайн. PowerShell 7.7.1 установлен из winget/Microsoft |
| **M0.5b** — переключение Sandbox → Production | Apply выполнен. Production запущен, регистрация на `%LOCALAPPDATA%\Bridge`. Sandbox не удалялся |
| **M0.5c** — живая приёмка | Пройдена в согласованном объёме. Новый Production PID 19696 через `Bridge.lnk`, данные и переподключение подтверждены. Codex №505 доставил `BRIDGE_M05C_CODEX_OK2` в M8: один запрос, один итоговый ответ, одна квитанция GPT. После STOP оба режима выключены. №504 сохранена без изменений. Отдельный FAIL фикстуры без `executor_created` воспроизведён и объяснён дифференциальной пробой. [Отчёт M0.5c — локальный оригинал](docs/archive/README.md) |
| **B1 / B2** — восстановление приёма и возврата | **Закрыты владельцем** по [офлайн-приёмке](docs/archive/reports-2026-12/BRIDGE_ARCHITECTURE_B_FINAL.txt) и [трём живым E2E Codex — локальный журнал](docs/archive/README.md). Живой E2E CursorCLI в рамках B не завершён. Причина прежнего `send_permit_expired` не установлена, расследование перенесено в существующий план P0–P4 |
| **M1** — оригинальные папки проектов без копии | ⬜ |
| **M2** — проект/исполнитель/сессия/задача как отдельные сущности, N исполнителей, default, владение записью | исключён из плана решением владельца 19.12.2026; существующая функциональность сохранена; номер этапа не переназначается |
| **M3** — адресная отмена, восстановление сессий, ACP-диагностика | ⬜ |
| **M4** — Context Lifecycle, вариант B | ✅ Принят владельцем 21.12.2026. Агентный handoff и отдельные оригинальные Cursor summary приняты. Повторные тесты переноса не проводить. Production UI на диске собран 21.12 16:08; живой PID 5128 новый UI и патч классификации не загружал. Загрузка — только по отдельному GO. [План](plan.md#m4--контекст-и-передача-работы) |
| **M5** — Artifact Transfer: файлы от исполнителя в ChatGPT | ⬜ backlog (согласован, не реализуется) |

Решения: Production `%LOCALAPPDATA%\Bridge`; Sandbox независим; старые данные
копируются, не удаляются; `uncertain` сохраняются без повторного исполнения и
доставки (число — по фактическому снимку); оригинальные папки — только по явному
выбору; лицензия, `main` и Helpdesk в этой линии не меняются; план P0–P4 по
надёжности транспорта остаётся отдельным.

Два источника данных: каталог состояния Bridge + каталог Native Messaging
(inbox SQLite и `config.json`). Оба обязательны, ни один файл не пропускается
молча; backup согласованный.

M0.3: канал Native Messaging — [part15](docs/parts/15-native-messaging-production.md).
Production и Sandbox имеют независимые `config.json`, inbox, endpoint и binding;
ключ реестра Windows один, поэтому активен ровно один канал. Смена binding
повышает эпоху; команды и возвраты со старым штампом не исполняются и не
доставляются. Отсев подключён к живому пути: `screen_capture` вызывается в
`bridge_gate.dispatch_once` и в admission хаба, `screen_return` — в
`GptReturnQueue.archive_stale_returns` при старте Production. В штатном
цикле отклонённое задание попадает в `quarantine.json`. M0.4.1 сохраняет в
JSON-журнале полную задачу до извлечения из очереди. После аварии новый хаб
восстанавливает карантин для неподтверждённого исхода, сохраняет digest и
признаёт завершение по долговечному результату. Владельца определяют по PID
и времени создания. Legacy pending с неподтверждённым владельцем не возобновляется.

Независимая сверка M0.5a: уже запущенный старый native host принял захват
в прежний inbox после имитации смены регистрации, а новый хост отказал
старому контексту. На момент M0.5a запись №469 была `pending` без доказанного
итога; №495 уже в архиве `sent` с сохранённым `answered`. Подробности —
[исходный отчёт](docs/archive/reports-2026-12/BRIDGE_M0_5A_REPORT.txt), [итоговый отчёт](docs/archive/reports-2026-12/BRIDGE_M0_5A_FINAL_REPORT.txt)
и [регламент](docs/parts/17-m05-switch-procedure.md).

M0.5b 19.12.2026: после остановки Bridge и Chrome снята проверенная
копия `C:\Dev\DS\_backups\ChatGPT_Cursor_Bridge\m05b-pre-id-align-20261219`.
№469 закрыта командой владельца: статус `abandoned`, исходные envelope/result
сохранены (`queued_on_agent` / `pending`), повторного исполнения нет, `sent`
не ставился, ответ записан в ledger по историческому pin события. Первая
попытка закрытия отказала из‑за смены текущего pin чата; `close_pending`
принимает pin самой записи. Рабочий ID выровнен на включённую сборку
`work\bimg2b\extension_test` (`ldcimgpdmdkkcdbgjhpenbedlblegieb`):
`config.json` и `native-host.json` содержат ровно этот origin, `verify_native`
проходит без ослабления. Откат ID — точные originals из backup по SHA-256.

По GO `M0.5b-SWITCH` выполнены повторные профильные тесты (17 passed), Audit
без блокеров, свежая копия
`C:\Dev\DS\_backups\ChatGPT_Cursor_Bridge\m05b-pre-switch-20261219` и Apply.
Журнал: `C:\Dev\DS\_backups\ChatGPT_Cursor_Bridge\m05b-switch-run-20261219`.
Production запущен, главное окно `Bridge Production — проекты и задачи`.
Реестр Native Messaging указывает на `%LOCALAPPDATA%\Bridge\native-host.json`.
Расширение на диске обновлено до build `20cedec811d365f9…`. Sandbox
`%TEMP%\Bridge-React-R2-hello` сохранён. Автоматизация выключена.
`production_rebind_verified: true` после действий владельца в Chrome.
M0.5c: живой E2E Codex №504 выполнен. На диске механизм завершения Codex
исправлен: успех хода = `turn.completed` + итоговый ответ; выход процесса —
отдельный факт. Delayed cleanup, обрыв stdout после подтверждения и STOP во
время cleanup покрыты офлайн-тестами. Следующий запуск через обычный
`Bridge.lnk` поднял Production PID 19696. Живой Codex №505 завершился
с `turn.completed` и кодом 0, ответ получен в M8 с одной квитанцией.
Sandbox PID 16900 закрыт владельцем. После STOP автоматизация выключена:
`auto_send/auto_return=false`. №504 закрыта без повтора: исходный `uncertain`
сохранён, повторного исполнения нет.
Откат ярлыков: `C:\Dev\DS\_backups\ChatGPT_Cursor_Bridge\m05c-shortcuts-production-20261219`.
Миграция не перенесла `cursor_acp_models.json`, `cursor_models_cache.txt`,
`connection_diagnostic.json`, `cursor_permission_sound.json` и
`auto_transfer_cdp`. Выбранные модели живут в `agents.json`. Кэш CursorCLI
пересоздаётся при запросе каталога; каталог ACP появляется после первой
загрузки ACP. `auto_transfer_cdp` — журнал старого CDP-маршрута; в
`desktop_service._get_auto_transfer_live` этот маршрут удалён, копировать
старое CDP-состояние в Production не нужно. `connection_diagnostic.json`
пишется заново при диагностике соединения. Для `cursor_permission_sound.json`
в текущем коде ссылок нет.
Новый E2E и обновление Production ждут GO владельца. Commit/push не выполнялись.
Отчёты: [подготовка — локальный оригинал](docs/archive/README.md),
[правки — локальный оригинал](docs/archive/README.md),
[переключение — локальный оригинал](docs/archive/README.md),
[приёмка](docs/archive/reports-2026-12/BRIDGE_M0_5C_REPORT.txt).

## React R2 — диагностика таймаута запуска

- Журнал `_react_r2_launch_error.log` фиксирует первый RPC `get_snapshot`,
  вызов и обработку `ui_ready`, `window.show()`, установку `shown` и таймаут.
  В диагностических метках только этапы, время, PID и тип серверного исключения.
- Один холодный запуск штатным ярлыком после пересборки React. Первый снимок
  получен React через 14,470 с после `launch.begin`. Вызов `ui_ready`
  начался через 21,117 с, окно прошло `show()`, `shown` установлен через
  21,182 с. Ответ `ui_ready` получен. За 35 с наблюдения таймаут не повторился.
  При проверке спустя 64 с процесс уже отсутствовал, новой ошибки в журнале нет.
  Видимость окна визуально не проверена. Причина исходного таймаута не установлена.
- Офлайн: 53 Python-теста, 51 React-тест, штатная сборка и проверка меток
  исключений без текста исключения прошли.

## B-DIAG.4 — возобновление Safe Delivery Gate после отправки пользователя

- В живом инциденте предыдущий результат ожидал **14 мин 50 с**. Safe Delivery
  Gate сообщал `user_turn_pending` до первого `return_poll`. Результат
  управляющей команды, стоявший следующим, позже получил автоматическую
  квитанцию. Обе записи завершены штатно.
- Офлайн-тесты воспроизвели два дефекта прежней проверки. При вытеснении старых
  реплик число строк не менялось, и реальная отправка оставалась неподтверждённой.
  При догрузке старой истории число строк росло, и гейт мог открыться раньше времени.
- Гейт подтверждает отправку по тексту доверенного Send и положению новой
  пользовательской реплики сразу после прежнего конца диалога. При смене ID
  прежний конец сверяется по уникальной последовательности двух соседних реплик.
  После подтверждения по-прежнему требуется завершённая генерация и свободный
  редактор. При недостаточном контексте результат остаётся в очереди.
  Сравнение идёт в памяти документа. В диагностику попадают только причины ожидания.
- Проверено офлайн на исходниках и собранном пакете. Постоянное число строк,
  перерисовка и догрузка истории, пользовательский Send во время опроса,
  два ожидающих результата, автовозобновление по изменению DOM, STOP, rebind,
  черновик и дедупликация. **120 Python-тестов**, основной и четыре смежных
  набора JS прошли. Старый код провалил все три новых сценария истории.
- Пакет `work/bimg2b/extension_test` **0.2.6**, отпечаток
  `5273ec4a680dc34a70bcb54b562d5a3a8ead6ba26f82b6fd301b1291ce9540c9`.
  Штатный сборщик сохранил предыдущий пакет. `--check` прошёл.
  Для применения нужна перезагрузка расширения и обновление закреплённой вкладки.
  Живая отправка в этом этапе не выполнялась.

## 📦 RELEASE.3 — автономная подготовка к публикации (2026-12-17)

Ветка `cursor/autonomous-project-loop-f69a`, ahead `origin/master` на 236 коммитов.
Push/merge/публикация не выполнялись. Bridge не перезапускался, Codex не использовался.

### 1. Разобраны 56 незакоммиченных файлов → 5 логических коммитов

| SHA | Группа | Содержание |
|---|---|---|
| `be60aca` | B-IMG | визуальные вложения, чанки, SHA-256, `capture_trace`, `capture_route` |
| `ab6d2bd` | B-NOTIFY | уведомления о доставке, проверка origin native host, диагностика сборки |
| `ca9ff6b` | Bridge/extension | safe delivery gate, квитанции, отказ от старого lease при rebind |
| `f129ebc` | UI | диагностика маршрута захвата в пульте |
| `da0e7f8` | Docs | публичный README, 5 Mermaid-диаграмм, CHRONICLE, варианты лицензии |

Удалён `test_extension_return_head.cjs` — одноразовый артефакт отладки B-FINAL.1,
нигде не упомянут (бэкап в `work/bdiag3/backup/`). Рабочее дерево **чистое**.

Проверки: 130 Python-тестов группы визуальных вложений, 84 Python-теста Bridge,
40 тестов уведомлений/диагностики, 3 JS-набора, 21 UI-тест копирования,
175 UI-тестов, `tsc` чистый, production build PASS.

### 2. Аудит секретов и персональных данных

Проверена **вся история** (все ветки, 10,3 млн символов диффа) и 483 отслеживаемых
файла. Реальных секретов не найдено: совпадения `github_pat`, `aws_key`, `bearer`,
`LOGIN_INFO` — это **тестовые фикстуры** в `taskActivityCopy.test.ts`
(`ghp_aaaa…`, `AKIAAB…`, `Bearer abc…`), проверяющие редактор секретов.

Исправлено коммитом `0a20d1c`:
- `tests/test_native_visual_fields.py` использовал `%USERPROFILE%\Downloads\...` → `tmp_path`;
- MAP и `docs/reports/2026-11-15-gpt-content-pin.md` цитировали URL чатов владельца → ID больше не публикуются, смысл записей сохранён.

Проверено после правок: личных путей, `OneDrive`, `Инвестиции`, личных email, приватных IP — **0**.

### 3. Воспроизводимая сборка

Найден и устранён блокер: **сборщик расширения лежал в `work/` (gitignore)**, поэтому
чистый клон не мог собрать расширение вообще.

- `tools/build_extension.py` (`fea4b55`) — сборщик перенесён в отслеживаемые исходники;
- `install()` теперь создаёт выходной каталог (`Release: create the build output directory…`) — без этого чистый клон падал с `WinError 3`.

Проверка в чистом клоне (`git clone --depth 1`, без `work/`):
сборка → `verified`, отпечаток **`619ca302…` совпадает** с локальным, `--check` exit 0,
JS-тест на собранном пакете PASS.

### 4. Инструкция установки

Найден существенный разрыв: README велел грузить `experiments/chrome_handoff/extension`,
а это **0.1.14 без разрешений `debugger`/`downloads`** и с другим `popup.html`
(1057 B против 3579 B). Свежий пользователь получил бы нерабочее расширение.

Исправлено (`4ed36b1`): README теперь требует `tools\build_extension.py` и загрузку
**`work/bimg2b/extension_test`** (0.2.6), с шагом `--check`.

### 5. План перехода на main и публикации

Ветки `main` нет: есть `master` и рабочая `cursor/autonomous-project-loop-f69a`.

Предлагаемая последовательность (выполнять только по решению владельца):

1. **Выбрать лицензию** — `docs/LICENSE_CHOICE.md`. Без неё публичный репозиторий
   юридически неоднозначен.
2. Создать `main` от текущего HEAD рабочей ветки и сделать её веткой по умолчанию
   на GitHub (или переименовать `master`).
3. Проверить, что публикуемая ветка не содержит `.env`, `data/`, `work/` — они
   в `.gitignore`; `git ls-files` подтверждает.
4. Открыть репозиторий публично, проверить README/лицензию/описание на GitHub.
5. Удалить локальную ветку `checkpoint/multi-executor-ui-20261127` после сверки
   (лимит веток — 3).

### Оставшиеся риски и решения владельца

| Риск | Суть | Решение |
|---|---|---|
| **Нет лицензии** | публичный репозиторий без лицензии | выбрать вариант из `docs/LICENSE_CHOICE.md` |
| **Нет ветки `main`** | публикация обычно идёт с `main` | создать/переименовать по решению владельца |
| **236 коммитов впереди master** | `master` сильно отстал | решить: merge или сделать `main` от рабочей ветки |
| **Источник расширения ≠ сборка** | `experiments/.../extension` — 0.1.14, сборка — 0.2.6 | задокументировано в README; можно синхронизировать исходники отдельным этапом |
| **`.github/` отсутствует** | нет CI, шаблонов issue/PR, SECURITY | добавить при желании; не блокер публикации |
| **Известные ограничения** | приватные API ChatGPT, Windows-only, `marker_missing` | перечислены в README честно |

## 🏁 B-FINAL.1 — завершение функциональных исправлений (2026-12-17)

Ветка `cursor/autonomous-project-loop-f69a`. Push/merge не выполнялись, рабочий
Bridge не перезапускался, Codex не использовался, архитектура не менялась.

#
## ✅ B-DIAG.3 — Safe Delivery Gate: реализовано (C + A)

Ветка `cursor/autonomous-project-loop-f69a`, HEAD `8931196`, WIP сохранён.
Изменены: `return_dom.js`, `test_extension_return.cjs`, `tests/test_delivery_gate_policy.py` (новый), `MAP.md`.

### Причина (доказана фактами)

`check()` в `return_dom.js` не сверял появление нового пользовательского turn с
baseline операции: `userIds` использовался только в квитанции (`inspectTurn`).
`idleBlocker()` видит занятость лишь через Stop-кнопку, `data-is-streaming`,
`aria-busy` и **последнюю** строку.

Дыра: пользователь нажал Send → composer пуст → ChatGPT ещё не отрендерил turn и
не показал Stop → `idleBlocker` пуст → Bridge вставлял payload и жал Send →
квитанции нет, результат оставался черновиком.

### Реализация (одобрено владельцем: C + A)

**C — обнаружение пользовательской отправки** (`onUserSend`, capture-фаза):
- ловит `click` по кнопке Send и `keydown` Enter на composer;
- `event.isTrusted` — разделитель: собственный клик Bridge программный, поэтому
  гейт сам себя не взводит (нет самоблокировки);
- снимает baseline `rows` **до** очистки composer;
- пустой composer не считается отправкой.

**A — подтверждение состояния диалога** (`userSendBlocker`):
- `user_turn_pending` — turn пользователя ещё не отрисован (`rows` не вырос);
- `user_generation_pending` — ChatGPT ещё генерирует или composer занят;
- гейт снимается (`userSend=null`) только когда диалог доказанно осел;
- проверка стоит **первой** в `editorBlocker` и в `check()`, поэтому причина
  специфичная, а не общий `latest_assistant_not_complete`.

Гейт не добавляет таймеров: только DOM-факты. STOP/rebind/document change
сбрасывает гейт в `cancel()`, чтобы ожидание не залипло в другом чате.

### Поведение доставки

| Ситуация | Что делает Bridge |
|---|---|
| Пользователь ничего не делает | доставляет сразу, как раньше |
| Пользователь печатает | не вмешивается, черновик не затирает |
| Пользователь отправил сообщение | ставит результат обратно в очередь и ждёт |
| ChatGPT генерирует ответ | ждёт завершения, не отправляет вслепую |
| Генерация завершилась | отправляет ожидаемый результат автоматически |
| Состояние неопределено | держит в очереди (`held_busy`), без слепой отправки |
| STOP / rebind / смена чата | гейт и ожидание сбрасываются |

Чтения ответа ChatGPT не требуется: ждём только конец генерации.

### Тесты

- JS `test_extension_return.cjs` → **PASS**, включая новый блок
  `PASS bdiag3 safe delivery gate (C+A): 11 scenarios`:
  обычная доставка · отправка во время работы агента · задержка появления turn ·
  длительная генерация · завершение и авто-отправка · повторный рендер истории ·
  новый ввод во время ожидания · защита от повторной доставки · программный клик
  не взводит гейт · STOP сбрасывает ожидание · гейт не залипает.
- Python `tests/test_delivery_gate_policy.py` → **7 passed** (held-политика,
  `isTrusted`, ожидание turn+генерации, отсутствие таймеров, приоритет проверки).
- Профильный прогон `test_gpt_return*` + `test_delivery_*` → **111 passed**.
- Red-green `work/bdiag3/redgreen.js`: в `HEAD` гейта нет, в текущей версии есть,
  числовых таймеров в гейте **0**.
- Adjacent JS (`test_extension_build`, `test_capture_trace`,
  `test_return_attachment_chooser`) → exit 0.

⚠️ `python -B work/_bimg2b_build.py --check` возвращает 1 — **не из-за B-DIAG.3**.
Пакет `work/bimg2b/extension_test` (0.2.5) собран из промежуточного WIP:
его `return_dom.js` sha `99309b25…` не совпадает ни с `HEAD` (`e30c1c15…`), ни с
текущим (`0ae4668b…`). Рабочее расширение намеренно **не пересобиралось**
(запрет на изменение рабочего расширения); при следующей штатной сборке `--check`
даст `verified`.

## ✅ RELEASE.2 FINAL VERIFICATION — пройдено (2026-12-16 16:40)

Ветка `cursor/autonomous-project-loop-f69a`, HEAD **`8931196`** (совпал с ожидаемым).
Push/merge не выполнялись, WIP не откатывался, рабочий Bridge не перезапускался.

### Результат полного регрессионного прогона

`work/release2/pytest_final_verification.log`, exit code **0**, длительность 30 мин 59 с:

| Метрика | Значение |
|---|---|
| Собрано тестов | 1649 |
| **Прошло** | **1585** |
| Пропущено | 64 |
| **Упало** | **0** |
| Крэшей (`0x80000003` / `Tcl_AsyncDelete`) | **0** |

Прошлый прогон (`pytest_regression.log`, 15:54) давал 2 падения
(`test_prosemirror_real_content_change_still_refuses_send`,
`test_switch_on_delivers_each_fresh_command_until_it_is_turned_off`). Оба **исправлены
в коммите `8931196`** (15:59), который был сделан уже после того прогона. Новый
прогон подтверждает: падений нет.

### Почему 64 пропуска — не проблема

Все пропуски окруженческие и намеренные (`skipif`/`skip`):
`DISPATCHER_NATIVE_TESTS != 1` (opt-in нативные Tk-тесты), отсутствие Chrome CDP
`:9222`, отсутствие Node для части DOM-прогонов, `desktop_ui/dist/mini.html` не
собран, `TV_BOT_ROOT` не задан (внешний репозиторий), права на symlink.

### Engine-крэш `0x80000003` — закрыт

Причина была установлена и исправлена в `8931196`: Tcl выводил
`Tcl_AsyncDelete: async handler deleted by the wrong thread`. Контрольный опыт с
одним `tkinter.Tcl()` воспроизвёл код только при сборке цикла ссылок в рабочем
потоке; сборка в потоке, создавшем Tcl, дала код 0. Завершение Tk-тестов
переписано: STOP и ожидание выхода Engine, затем уничтожение окон и сборка
циклов в главном потоке. Проверка: `test_engine_mock` + `test_engine_simple` +
`test_engine_skip_send` → **6 passed**, и в полном прогоне все 6 тоже прошли.

⚠️ Отдельно: искусственная выборка «engine-тесты + два ранее падавших теста в одном
процессе» дала `_tkinter.TclError` (ttk::LoadThemes). Это артефакт ручного запуска
(Tk инициализируется после Qt в общем процессе), а не дефект: изолированно те же
файлы дают 6 passed, в полном прогоне падений нет.

### JS-регрессии расширения

`test_extension_return.cjs`, `test_extension_build.cjs`,
`test_return_attachment_chooser.cjs`, `test_capture_trace.cjs` — **4/4 exit 0**.

### Вывод

RELEASE.2 подтверждён. Критических проблем не осталось. К подготовке публикации
переходить можно с оговорками из RELEASE.1: нет ветки `main`, не выбрана лицензия
(`docs/LICENSE_CHOICE.md`), незакоммиченный WIP (54 файла, включая B-IMG/B-DIAG)
должен быть либо закоммичен отдельным этапом, либо осознанно оставлен локально.

## 🔧 RELEASE.2 — исправление регрессий перед публикацией

Ветка `cursor/autonomous-project-loop-f69a`, база `89abb94`. Push/merge не выполнялись.
Обновлено после восстановления прерванной команды №434 (BridgeCursor / DeepSeek):
**2026-12-16 ~14:50** (UTC+5).

Воспроизведены все 12 падений из RELEASE.1. Разбор по каждому — ниже в таблице;
итог: **3 настоящие регрессии кода** и **9 устаревших тестов** (контракт менялся
намеренно ранее, тесты не обновлялись). После STOP №434 добавлен ещё один
закрытый дефект отображения STOP (см. ниже).

### Восстановление после STOP №434

- 📍 WIP DeepSeek сохранён (не откатывался). HEAD по-прежнему `89abb94`, локально
  dirty + untracked (B-DIAG / visual / release2 правки).
- ✅ Все **12** исходных падений RELEASE.1 закрыты точечным прогоном:
  `work/release2/pytest_twelve.log` → **46 passed** (12 кейсов + `test_delivery_notify`).
- ❌ Финальный полный прогон **не завершился**: `work/release2/pytest_final.log`
  оборван на **~78%** (последняя запись 14:39:39). Ранее `pytest_full` /
  `pytest_no_engine` упали на известном `0x80000003` в `test_engine_*`.
- ✅ Дочерних pytest/engine процессов после остановки **нет**.
- 🐛 Уведомление в **14:38** «Ответ не доставлен в ChatGPT (CursorCLI)»: не живой
  сбой доставки. Интеграционный тест
  `test_final_scroll_refusal_shows_answer_without_pending_or_uncertain_return`
  создаёт `DesktopService(is_fixture=False)` → включается `NotificationDispatcher`
  → реальное Windows-balloon на `delivery_failed` / alias `CursorCLI`
  (`pytest-335/.../desktop_events.jsonl`, seq 5, `2026-12-16T09:38:33Z`).
  Режим уведомлений рабочего Bridge — `all`. Добавлен запрет OS-balloon при
  `PYTEST_CURRENT_TEST`.
- 🐛 **stopped / cursor_cli_ready** (№432/434): при STOP deliver без `detail`
  `multi_agent` подставлял probe `cursor_cli_ready`. Живой результат №434:
  `status=stopped`, `detail=cursor_cli_ready`. Исправлено: detail берётся из
  deliver либо равен `status`, probe readiness больше не наследуется.
  Регрессия: `test_stopped_cursor_cli_keeps_stopped_detail_not_probe_ready` PASS.
- ⬜ Полный офлайн-прогон без `test_engine*` — не перезапускался (есть достоверный
  точечный PASS по 12 + известный engine crash). Push по запросу владельца запрещён.

### Настоящие регрессии кода (исправлены)

**1. Перепривязка GPT-чата оставляла старое разрешение commit действительным.**
`native_host.rebind()` при том же pin возвращал конфиг без изменений и не трогал
`source` — lease оставался валидным, поэтому permit, выданный до rebind, мог
пройти commit. Теперь rebind всегда удаляет lease (`DELETE FROM source`), даже
если pin не изменился. `binding_id` сохраняется — идентичность чата не теряется,
worker после re-attach получает свежий lease через `hello`.
Тест: `test_existing_desktop_owner_revokes_offer_before_send[rebind]` PASS;
`test_extension_gpt_bind` обновлён под новый контракт (rebind того же pin
инвалидирует lease, но не меняет `binding_id`).

**2. `uncertain` скрывался состоянием `watching`.** `extension_poll()` всегда
возвращал `state="watching"` при здоровом канале наблюдения и перекрывал
durable-запись `auto_transfer_cdp/state.json` со `state="uncertain"`. То есть
незавершённая отправка переставала быть видимой в пульте. Добавлен
`_restore_terminal_transfer_state()`: терминальное состояние (`uncertain`,
`finalizing_unsent`, `stopped`) из durable-файла побеждает статус транспорта, а
`live_available`/`permitted`/`preview` при этом принудительно сбрасываются.
Это усиление защиты от повтора, не ослабление.
Тест: `test_actual_service_rpc_restart_stop_and_separate_owner_confirmation` PASS.

**3. Несогласованная форма ответа ACP.** ACP-ветка возвращала состояние без
ключей `acp_live_armed` / `acp_resume_verified` / `acp_live`, которые вызывающая
сторона читает безусловно (`KeyError`). Ключи добавлены через `setdefault`;
`_acp_live_view()` сделан устойчивым к частичным объектам (`getattr`).

### Устаревшие тесты (контракт изменён ранее, код не менялся)

| Тест | Причина | Контракт изменён в |
|---|---|---|
| `test_manual_task_uses_same_lane_and_stop_revokes_waiting_permits` | CursorCLI по умолчанию Agent+ACP; тест ждал plain CLI | `7177ac4` (06.12) |
| `test_cursor_cli_lane_persists_binding_and_refuses_old_or_duplicate_commands` | то же | `7177ac4` |
| `test_manual_and_automatic_share_persisted_preferences_and_resume` | очередь стала durable; восстановленная задача сохраняет режим, с которым принята | `0cf5c3d` (11.12) |
| `test_acp_budget_is_snapshotted_and_survives_stop_and_restart` | дефолт бюджета 1800 → 0 («без ограничения»), список опций → любое целое ≥ 0 | `fb12e30` (11.12) |
| `test_transport_choice_does_not_arm_live_send` | CDP-маршрут удалён, текст отказа изменился | `d15250c` (25.11) |
| `test_service_preview_is_wired_and_live_cli_is_not_called` | ACP стал единственным транспортом, отказа «сначала выберите ACP» больше нет | `d15250c` |
| `test_malformed_block_rejected` | `addressed_command()` возвращает `None` вместо `ValueError` для пары END→BEGIN | `9232a55` (30.11) |
| `test_bridge_command_parity_and_legacy_mentions` | проза после `@endbridge` — допустимый контракт, хвост в тело не попадает | `9232a55` |
| `test_desktop_live_state_merges_answer_copy` | `live_state` теперь включает автовозврат; частичный объект нужен `is_fixture`/`_notifications` | RELEASE.1/WIP |
| `test_browser_stop_and_cancel` | пилюли GPT/Cursor тоже имеют `role=status` → селектор неоднозначен | UI-изменения |

Во всех случаях защита не ослаблена: `_command_text_ok()` по-прежнему отвергает
все malformed-блоки (проверяется в тесте), STOP и антидублирование не тронуты.

### Причина аварии Engine

- До исправления последовательность `test_engine_mock.py → test_engine_simple.py
  → test_engine_skip_send.py` завершалась с `0x80000003`.
  Tcl вывел `Tcl_AsyncDelete: async handler deleted by the wrong thread`.
- Контрольный опыт с одним `tkinter.Tcl()` воспроизвёл тот же код только
  при сборке цикла ссылок в рабочем потоке. Сборка в потоке, создавшем Tcl,
  завершилась с кодом 0. Qt, SQLite и код Bridge в опыте не участвовали.
- Исправлено завершение Tk-тестов: сначала STOP и ожидание выхода Engine с
  обработкой оставшихся событий Tk, затем уничтожение окон и сборка циклических
  ссылок в главном потоке. Тест использует отдельный буфер обмена. Режим
  сборки мусора Python и код рабочего Engine сохранены. Повтор той же
  последовательности дал **6 PASS**.

### Проверки

- Точечно (восстановление): 12 бывших FAIL + notify → **46 PASS**.
- Предыдущий прогон DeepSeek прерван на ~78% (`pytest_final.log`).
- Полная регрессия Windows завершилась без нативной аварии: **1 583 PASS,
  64 SKIP, 2 FAIL** из 1 649 (`work/release2/pytest_regression.log`).
  Оба отказа относятся к тестовому окружению, подробности ниже.
- Desktop UI: **154 PASS**. Расширение: **7 наборов PASS** на офлайн-данных.
- Изолированная копия будущего коммита: **155 PASS**, включая Engine,
  восстановление неопределённого состояния, STOP, ACP и отзыв разрешения Send
  при перепривязке. Отдельная проверка в WIP подтвердила, что уведомления под
  pytest не запускают системный процесс Windows.
- В регрессии выявлен отдельный таймаут тестового Node при запуске jsdom.
  Контрольный запуск простого DOM занял от 4,17 до 13,12 с при прежнем лимите
  10 с. Дедлайн только этого офлайн-стенда увеличен до 30 с. Проверки черновика,
  условия отправки и таймауты Bridge сохранены. Повтор всего модуля дал
  **15 PASS**, включая запрет клика при изменённом черновике.
- Второй отказ в `test_switch_on_delivers_each_fresh_command_until_it_is_turned_off`
  зависел от `diagnose_cursor(9226)` на машине. При `wrong_install` неполный
  двойник Cursor не содержал `reason`, поэтому RPC возвращал
  `REQUEST_BLOCKED` вместо данных. Фикстура теперь явно задаёт результат
  диагностики, соответствующий проверяемому сценарию. Реальные проверки
  установки Cursor и логика STOP сохранены.
- Итоговый целевой прогон с обеими правками фикстур и всеми тестами Engine
  дал **32 PASS**. После этих правок целиком повторялись затронутые группы.
- Постоянный журнал диагностики (B-DIAG.1) проверен вживую:
  `python -B -m cli_dispatcher.capture_route --state "<runtime>/state"` вернул
  структурированные события (`stage`/`reason`/`response_id`/`binding_id`),
  `tests/test_capture_trace.py` 3 PASS. Регрессий в журнале нет.
- Живой `state.json` рабочего Bridge: `state=complete`, поэтому новая проверка
  терминальных состояний на него не влияет. Новый grant перезаписывает состояние
  в `watching`, «залипания» `stopped` нет.

### Граница публикации

- Локальный коммит включает исправления RELEASE.2 и тесты. Остальной WIP,
  в том числе визуальный транспорт, диагностика и реализация уведомлений,
  остаётся в рабочем дереве. Офлайн-тесты расширения и пульта проверяют это
  дерево, включая WIP.
- Изолированные проверки старого Tk и опциональных интеграций допустимо
  оставить в тестовом долге, пока базовый набор проверяет защиту и проходит
  без аварии. Перед публичным релизом нужны проверка целевой установки,
  согласованный состав и проверка истории на приватные данные, а также
  решение владельца о лицензии. Рабочий Bridge не перезапускался.

## B-DIAG.1 — постоянная диагностика захвата

- RELEASE.2 не обнаружен в текущем MAP и локальных Git-ссылках. Предыдущий WIP
  сохранён. Источник Chrome подтверждён по `source_build` и `Secure Preferences`.
  Рабочий пакет 0.2.4 из `work/bimg2b/extension_test` прошёл проверку сборщика
  до изменения исходников.
- Точная причина периодического исчезновения команд не доказана. Подтверждены
  разрывы наблюдаемости. До INSERT журнал расширения содержал 12 записей и
  очищался при перепривязке. После INSERT причины отказов оставались в inbox
  или архиве, а обычная история задач их не поднимала. Входящая команда SubRipper
  по подготовке репозиториев ранее в доступном архиве не найдена.
- Добавлены метки DOM, стриминга, стабилизации, распознавания, перехода документа,
  передачи, визуальных отказов и квитанции inbox. Барьеры захвата, STOP,
  получатель, исполнитель и автовозврат продолжают использовать действующие правила.
  Буфер Chrome и отдельная SQLite хранят только разрешённые метаданные.
- В «Логах» доступны последние метки и экспорт маршрута по ID ответа, задачи,
  документу или `#номер inbox`. Для прежних задач экспорт использует
  сохранившиеся inbox, историю исполнения и очередь возврата. Старые DOM-метки
  можно получить только из сохранившихся артефактов. При неизвестном коде
  диагностика выдаёт общий код без записи произвольной строки.
- Read-only проверка рабочих артефактов. Маршрут №427 извлекает
  `visual_requires_codex` из архива, а №433 связывает ответ на управление
  агентами с записью возврата `sent`.
- Офлайн. Python 143 PASS и одно известное падение
  `test_existing_desktop_owner_revokes_offer_before_send[rebind]` из RELEASE.1.
  JS-регрессии захвата и возврата прошли, включая восстановление буфера после
  недоступности native-host и визуальный отказ `visual_marker_missing` на
  собранном 0.2.5. В этой проверке визуальная команда до inbox не дошла.
  Сборка пульта, проверка изоляции CSS и все 154 UI-теста прошли.
- Пакет 0.2.5 подготовлен отдельно в `work/bdiag1/extension`, dist пульта —
  в `work/bdiag1/ui-dist`. Для применения в согласованное окно собрать
  `desktop_ui` в обычный dist и штатно запустить Bridge, затем обновить пакет
  существующим `python -B work/_bimg2b_build.py`, перезагрузить установленное
  расширение и обновить наблюдаемую вкладку. Тот же путь расширения сохраняет
  его ID и существующую регистрацию Native Messaging.
- Для проверки из Shell без DevTools:
  `python -B -m cli_dispatcher.capture_route --state "<runtime>/state" "#427"`.
  Без селектора выводятся последние сохранённые события. Живой Bridge и
  установленное расширение в этом этапе не переключались.

## 📦 RELEASE.1 — подготовка первого публичного релиза (2026-12-16)

Публикация заблокирована. Рабочая ветка `cursor/autonomous-project-loop-f69a`, HEAD
`89abb94`, локальный upstream `34028fd` (ahead 4). Ветка `main` отсутствует в
локальных и сохранённых удалённых ссылках. При восстановлении обнаружены 28
изменённых и 22 новых файла, включая незавершённый B-IMG.

- **Документация.** Сохранены README, пять Mermaid-диаграмм, индекс `docs/README.md`
  и варианты лицензии из задания №432. Содержимое `docs/CHRONICLE.md` совпадает
  с README из HEAD. README уточнён по штатному восстановлению переключателей и
  подготовке Native Messaging для новой рабочей копии. Лицензия ждёт выбора.
- **Аудит.** Проверены 2 041 уникальный blob из локальных refs и reflog и 505
  файлов рабочей копии. Проверка по шаблонам не подтвердила действующих ключей.
  Заголовки ключей и URL с учётными данными обнаружены в известных тестовых
  фикстурах. Бинарные файлы и токены неизвестного формата требуют отдельной
  проверки. Локальные пути обнаружены в 35 исторических и 29 текущих файлах,
  URL разговоров — в `MAP.md` и `docs/reports/2026-11-15-gpt-content-pin.md`.
  До публикации нужен согласованный состав публичной версии и проверка её истории.
  Проверены границы действующей схемы. Native host проверяет origin расширения,
  relay слушает loopback и проверяет ключ, возврат проверяет lease и grant.
  В разрешённом ACP Agent-режиме Bridge делегирует политику команд Cursor CLI.
- **Установка.** Генерация launch-скрипта, manifest, config и HKCU-артефакта
  проверена в изолированном каталоге с пробелами. Регистрация рабочего хоста,
  запуск Chrome и проверка на другом компьютере не проводились. В чистой копии
  `desktop_ui` прошли установка зависимостей по lockfile с отключёнными
  install-скриптами, сборка и проверка изоляции CSS. Отдельно прошли 153 UI-теста.
- **Регрессии.** Профильный набор прошёл (32 Python-теста, 9 проверок
  JS-расширения). В журнале первого прогона 1 296 passed, 62 skipped, 12 failed.
  Продолжение с ещё не запущенных случаев дало 256 passed, 8 failed, 11 setup errors.
  Для ошибок подготовки копий воспроизведён отказ Git for Windows
  `NtCreateDirectoryObject 0xC0000022` в песочнице. Повтор упавших сценариев
  и соседних проверок подготовки копий за пределами песочницы дал 29 passed.
  Все 12 ранних падений воспроизвелись при отдельном запуске за пределами
  песочницы. Одиннадцать из этих кейсов падали и на чистом HEAD. Браузерный
  кейс на HEAD не сопоставим, так как экспорт коммита не содержит `dist`.
  Интеграционный тест `test_existing_desktop_owner_revokes_offer_before_send[rebind]`
  получил разрешение commit после повторной привязки того же pin. Это результат
  офлайн-фикстуры. Живую доставку и перепривязку в этом этапе не запускали.
- **Диагностика №432.** ACP завершён после STOP через 28 мин 05 с работы,
  счётчик обновлений 4 224, итоговый текст пуст. `cursor_cli_ready` берётся
  из проверки доступности, когда STOP-результат не вернул `detail`.
  Inbox пуст, очереди исполнителей пусты. В 33 последних командах после разбора
  тела не найдено точных повторов для одного target. Архив содержит №427 с
  `visual_requires_codex`, затем `event_expired`, и №428 с повторно
  сформулированным заданием для другого исполнителя. №431 и №432 — разные
  задачи BridgeCursor. Недавнего задания SubRipper на подготовку репозиториев
  в доступном архиве и очереди нет. Идентификатор исчезнувшего ответа неизвестен.
  До INSERT причины видны в кратком журнале расширения. После INSERT
  диспетчерские отказы остаются в metadata inbox, но история восстановления
  выбирает `uncertain` и `abandoned`. Исправления рабочего кода требуют
  отдельного согласования.
- **Следующая проверка захвата.** На одной свежей команде с уникальной меткой
  сверить native message ID в расширении, запись inbox и решение диспетчера.
  Отдельные регрессии должны связывать STOP с причиной остановки и сохранять
  видимое решение для отказавшей захваченной команды после её архивации.

## 🛑 Правило визуальной передачи: две попытки — смена подхода

Обязательно для всех этапов B-IMG и любых дальнейших работ с передачей изображений.

Если одна и та же проблема не устраняется **за две попытки**:

1. **Остановить** исправления. Не делать третью однотипную правку.
2. **Определить причину** по фактам: логи, замеры, минимальное воспроизведение.
3. **Предложить альтернативу** на основе этих фактов (другой механизм, другой слой,
   другой источник данных) — и сначала согласовать с владельцем.

Признаки «однотипной» попытки: та же функция, тот же вызов, тот же класс ошибки,
изменение только констант/порогов. Смена подхода — это другой API, другой слой
(расширение ↔ Bridge ↔ исполнитель) или другой способ получить данные.

Зафиксировано владельцем 2026-12-15 после этапов B-IMG.2b/3.

### B-IMG.9.6 — владение вложением отдельно от готовности загрузки

- 🎯 Задача: перестать блокировать Send только из-за обработки изображения. Владелец подтвердил: ChatGPT позволяет нажать Send во время обработки картинки и сам дожидается загрузки.
- 📍 **Причина установлена фактами, а не догадкой.** Живые данные `attachment_region` задания `ce3d2c47-226c-4c88-b40c-4b167f0b9aa3`, элемент `ae7462e177454cb8aa738ba1fb15ab0b`, сборка `853115d6…` (0.2.3):
  - `insert_view_before` / `insert_view_after`: `cards:1 names:1`, `tag:"span"`, `label:"Удалить <name>"`, `text:"<name>"`, `busy:false`, **`matched:1`**;
  - `preflight_first` 16:07:08.791 / `preflight_last` 16:07:09.382: `tag:"div"`, `alt:"<name>"`, `label:"Загрузка <name>"`, `text:"Загрузка..."`, **`busy:true`**, **`matched:1`**;
  - `reason:"attachment_not_ready"`, `editor_state:"expected_text"`.
- ✅ **Вывод:** имя совпадало на всех стадиях (`matched:1`), карточка никуда не исчезала. Единственное отличие — признак загрузки `busy`. Гипотеза «несовпадение имени» окончательно снята. Вторая попытка того же задания (16:07:45) закончилась раньше, на `insert_attachment_draft_changed`.
- ✅ **Вторая причина — окно ожидания в preflight.** Префлайт ждал кнопку всего `limits.readyMs` = **1500 мс**, тогда как для вложения уже был отдельный `attachmentReadyMs` = 15000. Загрузка 2,5 МиБ в 1,5 с не укладывается, поэтому отказ приходил почти сразу.
- ✅ **Новая логика (по пунктам задания):**
  1. прикрепить изображение → `attachImages` ждёт **владение**, а не завершение загрузки;
  2. подтвердить принадлежность → `inspectAttachments` возвращает **два разных факта**: `owned` (ровно одна карточка на каждое объявленное имя) и `uploading` (идёт обработка);
  3. вставить текст отчёта — больше не заблокировано загрузкой;
  4. если штатная Send доступна — отправка идёт через существующие `return_commit` / `permit`, гейт теперь `owned`, а не `ready`;
  5. подтверждение доставки — **отдельно для текста и для вложения** (новая стадия `receipt_attachment`: `left_with_message` / `still_in_composer`).
- ✅ **Защиты сохранены:** `attachment_unexpected` (чужая карточка), `attachment_upload_failed` (ошибка загрузки), `draft_or_composition`, `empty(composer)`, STOP (в т.ч. «Stop generating» — regex расширен), проверка документа/pin, отсутствие `.focus()` и перехвата фокуса.
- ✅ **Повторная отправка исключена:** `owned:false` и `attachment_upload_failed` никогда не откладываются в `held_*` (нет автоповтора), `cleanupAttachments` по-прежнему выходит при `op.clicked`, а подтверждение вложения не кликает повторно — при не ушедшей карточке исход `uncertain`, а не второй клик.
- ✅ **Таймеры не увеличены вслепую:** значение 15000 не менялось, оно лишь переиспользовано в 4 местах (settle, владение перед вставкой, окно preflight, подтверждение вложения). Новых числовых таймеров нет — это проверяется тестом. Транспорт чанков не тронут.
- ✅ **Сборка:** версия **0.2.4**, `--check` → `verified` (exit 0), отпечаток `420f1d60fff1674020a489cbfe178486ed339c6e0bde412534d3235374e7dc18`, `return_dom.js` `99309b25…`. Сборщик теперь сам отказывается собирать, если контракт 9.6 пропал.
- 🧪 **Тесты:** JS 10/10 PASS, включая новые `test_attachment_ownership` (8 сценариев на реальном DOM) и `test_attachment_receipt`; red-green `test_attachment_ownership_redgreen` доказывает, что 0.2.3 на той же разметке даёт `ready:false`, а 0.2.4 — `owned:true`. Python **139 PASS** (новый `test_attachment_ownership_policy`, плюс 2 проверки стадии квитанции).
- ⚠️ **Не проверено живьём:** реальная отправка под загрузкой не выполнялась (запрет владельца). Требуется перезагрузка расширения в Chrome, чтобы 0.2.4 стала активной.
- 🚫 Commit/push нет. Bridge не перезапускался. Новое изображение не создавалось.

### B-IMG.9.4 — факты DOM карточки вложения

- 🎯 Задача: получить реальные атрибуты карточки PNG, а не выводить причину из логов. **Исходное предположение B-IMG.9.3 («несовпадение имени») не подтверждено** — точных DOM-данных не было ни в журнале, ни на диске (CDP-порта на рабочем Chrome нет).
- 📍 Найден **реальный снимок разметки** (`work/txt-readiness-stable-20261101.json`): карточка вложения — `SPAN.group/composer-attachment …` с кнопкой имени и кнопкой `Удалить <name>`. Прогон настоящей `inspectAttachments` по этой структуре: полное имя в `textContent`+`aria-label` → `ready:true`; усечённый текст с полным `aria-label` → `true`; усечённый текст **без** `aria-label` → `false`; карточка с `role="progressbar"` → `false`. Значит структура карточки проверку проходит, а `ready` в `attachImages` действительно был получен — отказ пришёл позже, в `check()` через 208 мс.
- ✅ Добавлена **диагностика фактов** (не догадок): `attachmentReport()` пишет по ≤4 карточкам `tag`, `title`, `alt`, `aria-label`, обрезанный `textContent`, признак `busy` (progressbar/aria-busy/uploading/spin), `matched` и индекс совпавшего имени. Поле `attachment_region` включается в `preflight_*` только для задач с вложениями.
- ✅ Схема диагностики расширена аккуратно: `_attachment_region()` в `gpt_return_protocol.py` — жёсткие рамки (≤4 карточки, строки ≤96 символов, однострочно), неизвестные поля отбрасываются. Проверено тестом на состав полей.
- ✅ Таймеры не увеличены (`attachmentReadyMs` остался 15000), транспорт не менялся, защита чужих вложений и черновика не ослаблена: `attachment_unexpected`, `attachment_upload_failed`, `busy` и проверка `empty(composer)` на месте.
- ✅ Сборка: версия **0.2.3**, `work/_bimg2b_build.py` пересобрал `work/bimg2b/extension_test`, `--check` → `verified` (exit 0), отпечаток `853115d6dad31c66aca02ee8aa174c63d7a4dc94f82c7c2b989fe42e111c6841`. Предыдущая сборка — `.previous-187a8497…`.
- 🧪 Тесты: JS `test_attachment_report` PASS (5 сценариев на реальной структуре карточки), `test_extension_return` PASS, `test_extension_build` 3/3, `test_attachments` PASS, `test_attachment_readiness` PASS; Python `test_attachment_region_diagnostics` **5 PASS**, `test_extension_build_diagnostics` 4 PASS.
- ✅ **Причина установлена в B-IMG.9.6** по живым данным `attachment_region` задания `ce3d2c47`: карточка совпадала по имени (`matched:1`), отличался только признак загрузки `busy`. Гипотеза «имя не совпало» снята окончательно.
- 🚫 Commit/push нет. Автоматическая отправка тестового сообщения не выполнялась. Bridge не перезапускался.

### B-IMG.9.1 — готовность вложения и доставка одним сообщением

- 🐛 Живой отказ `d6120add-a0b2-4a10-bc28-09f3f7400262`: PNG 2 622 790 B (43 чанка) прикрепился в реальном ChatGPT, но пришёл `insert_attachment_not_ready` через **19,5 с** после `return_prepare`. Пользователь отправил вручную, ChatGPT прочитал код и фигуры.
- 📍 **Причина:** в `attachImages` срок ожидания готовности был **зашит числом `now()+6000`**, а не брался из `limits`. Для файла в 2,5 МиБ загрузка и обработка не укладываются в 6 с, поэтому функция возвращала `attachment_not_ready` **до** внешней проверки. `timing` такого параметра не имел вовсе.
- ✅ **Фикс (минимальный, без новых функций):**
  - `timing` получил `attachmentReadyMs:15000`;
  - оба ожидания (settle после `change` и пост-проверка) читают `limits.attachmentReadyMs ?? 15000` — жёсткий 6000 удалён;
  - готовность теперь требует и осевшую карточку, и **ровно одну включённую кнопку Send** → изображение и текстовый отчёт уходят **одним сообщением**;
  - отказ `insert_attachment_not_ready` сохранён для действительно неготового вложения.
- ✅ **Debugger:** уже отключается в `finally` `openReturnFileChooser` **до** того, как `input.files` получает байты (chooser `detach` на строке 75, установка файлов — в `return_dom` строкой позже). Перехват `Page.setInterceptFileChooserDialog` снимается перед `detach`. Ничего не удерживается во время обработки изображения.
- ✅ **Защита сохранена:** `sameDraft`/`trustedEdit`/`composing` перепроверяются в цикле; выход по `insert_attachment_draft_changed` при пользовательском вводе или STOP; фокус не перехватывается (нет `.focus()`, кликов по композеру нет).
- ✅ **Сборка:** `work/_bimg2b_build.py` пересобрал `work/bimg2b/extension_test` (0.2.2), `--check` → `verified`, exit 0. Предыдущая сборка сохранена как `.previous-97b26365…`.
- 🧪 Тесты: JS `test_extension_return` PASS, `test_attachments` PASS, `test_extension_build` 3/3, `test_return_attachment_chooser` 4/4, новый `test_attachment_readiness` PASS (запрещает возврат жёсткого 6000 и требует Send в условии готовности).
- ⚠️ **Не проверено живьём:** исчезновение предупреждения Chrome «отлаживает браузер» после `detach` — требует перезагрузки расширения и живой операции; без перезапуска не подтверждается. Глобальные предупреждения Chrome не отключались.
- 🚫 Commit/push нет. Bridge не перезапускался (pid 9776, 15:36:46). Старое изображение повторно не отправлялось.

### B-NOTIFY.1 — уведомления Windows о выполнении и доставке

- В рабочем маршруте CursorCLI и Codex завершение lane не вызывало уведомление. Квитанция Native Messaging также обходила единственный обработчик, стоявший в старой ветке `_deliver_one`. Та ветка читала режим из каталога возврата, а пульт сохранял его в общем каталоге состояния. Снапшот мини-пульта теперь возвращает сохранённое значение.
- Окончание исполнения и конечный исход доставки уведомляются отдельно. Подтверждение доставки берётся из сохранённой квитанции, а ожидание редактора и отложенные повторы не уведомляются. «Все» включает успехи и ошибки, «Важные» — ошибки и неподтверждённые исходы, «Выключены» отключает автоматические уведомления.
- В «Настройки → Автоматизация» добавлена кнопка проверки с результатом от Windows. Сохранён скрытый `NotifyIcon` со стандартным системным звуком. Показ подтверждается событием `BalloonTipShown`, технические исходы пишутся в журнал пульта. Проверка вручную не меняет режим.
- Проверка: 119 профильных Python-тестов, 46 финальных Python-проверок настроек и пульта, 57 UI-тестов и сборка. Изолированный RPC кнопки получил `shown` от реального Windows за 9,36 с. Опрос foreground подтвердил, что процесс уведомления не получал фокус; в звуковой схеме Windows задан системный звук уведомления. Живые задачи агентов не отправлялись, рабочий Bridge не перезапускался.

### B-IMG.8.6 — отпечаток работающего content script

- На пакете 0.2.1 воспроизводятся пустой `ping` при отказе `hello` и два ответа после повторной инъекции. Отпечаток вычислялся после допуска к автовозврату, сбой вычисления скрывался, а вытесненный обработчик продолжал отвечать. В живом `ping` 0.2.1 все эти причины давали одно пустое поле.
- Пакет 0.2.2 вычисляет отпечаток загруженных функций независимо от результата `hello`, дожидается его в `ping` и сообщает ошибку явно. Действующий `hello` сохраняет версию worker, наличие chooser, отпечаток документа и время проверки. Диагностика Bridge сверяет их с пакетом и исходниками, выявляет смену документа или выбор основного расширения. Консоль Chrome для сверки не нужна.
- Установленный пакет `work/bimg2b/extension_test` прошёл `--check`. Ожидаемый отпечаток `70645643c9af6022f32d9248b99ca33cb7bee171922b90eb3bceb32023e0d7b3`. Проверки выполнялись офлайн. Для проверки в Chrome требуется штатное применение готового обновления; Bridge и Chrome в рамках задачи не перезапускались.

### B-IMG.8.4 — синхронизация установленной тестовой сборки

- Штатный сборщик обновил `work/bimg2b/extension_test` до 0.2.1 с обработчиком B-IMG.8.1. До подмены каталога проверяется промежуточный пакет, команда `work/_bimg2b_build.py --check` сверяет состав и байты выпущенных файлов с текущими исходниками и преобразованиями. Старая сборка сохранена в `work/bimg2b/extension_test.previous-48087f23fdda4672ad7c84fc34dcfea2`.
- Ожидаемый отпечаток content script `33f347ba1e5cd85e4a700ba1d6c80983d5cb63ff9879440e8da88642856dd58f`. Тестовый `ping` возвращает вычисленный отпечаток работающего закреплённого документа без обращения к Native Messaging. Инструкции — `work/bimg2b/INSTALL.md`.
- Офлайн: 127 Python-тестов прямой передачи PNG, формата вложений, чанков, TTL, STOP и протокола. Две проверки сборщика подтверждают отказ при отсутствующем модуле и изменённом адаптере. JS-проверки итогового пакета покрывают захват, 43 чанка с проверкой SHA-256, текстовый возврат, перепривязку, STOP и совпадение `ping` с отпечатком доставки. Пакет на диске сверен. Рабочий Bridge и расширение в Chrome не перезапускались, живой возврат не запускался.

### B-IMG.8.1 — исходящие изображения через штатный диалог ChatGPT

- Живой отказ `8fb14996-1ef3-46e5-9d0d-d22fd8b6846d`: проверены 44 чанка и SHA-256 PNG, затем поиск внутри composer не нашёл подходящий input. Send не достигнут, запись `not_attempted`, очередь освобождена.
- Расширение использует штатный маршрут «+ → Загрузить с компьютера» из существующего адаптера. На закреплённой вкладке `chrome.debugger` перехватывает диалог до нажатия и связывает input с событием главного кадра. Перехват и debugger освобождаются в `finally`. Активация вкладки, управление системным фокусом и передача локальных путей отсутствуют.
- Существующие чанки, лимиты и очередь сохранены. Повторный запрос первого чанка проверяет grant до открытия меню и перед передачей input. Документ, пользовательский ввод, пустота редактора и отсутствие чужих файлов перепроверяются перед установкой файлов. Подтверждение готовности и очистка используют точные имена с одноразовым префиксом; обычный Send сохраняет существующий допуск и квитанцию.
- Компонентные проверки покрывают привязку документа и grant, отключение debugger при ошибке, PNG и несовпадение SHA-256, STOP, пользовательский черновик, чужое вложение и отказ перед Send. Живая приёмка отдельного чата остаётся открытой: browser access host недоступен. Рабочее расширение и Bridge не перезапускались, тестовое сообщение и вложение в ChatGPT не создавались.

### B-IMG.7.3 — ограничение обратной доставки вложений

- Relay продлевает срок оффера только после успешного чтения чанка для подтверждённого документа, задачи и действующего grant. Пауза ограничена 30 с, весь оффер с вложениями — 300 с с момента выдачи. STOP отзывает доступ к следующим чанкам даже при повторном включении автовозврата.
- Временные отказы до Send допускают максимум два автоматических повтора на результат. Окончательный отказ вложения, ошибка чтения или истечение оффера сохраняются с фактической причиной, исключают повтор и освобождают очередь. Текст и метаданные вложений остаются в истории. Повторный Send не разрешается.
- Рабочие `ac275a56…` и `babd4e4f…` уже были `cancelled / stopped`, без активных резервов и выданных разрешений Send. Оба отчёта сверены с историей, у первого сохранены метаданные и путь вложения. Runtime прочитан без изменений.
- Проверка: 94 теста Python по чанкам, вложениям и протоколу возврата, JS-проверка контракта вложений. Покрыты истечение TTL, длительная передача, потеря файла, STOP во время чтения, одноразовый Send и переход к следующему результату после ошибки.
- Код relay применяется при следующем штатном запуске Bridge. Для этого этапа Bridge оставлен в текущем процессе. Живая отправка не запускалась.

### B-IMG.7.1 — обратная передача без ограничения 128 КБ

- 🎯 Ограничение снято **чанкованием**, а не пережатием: лимит кадра остаётся 128 КБ, изображение до **10 МиБ** идёт частями.
- ✅ **Сквозной тест** (`work/bimg7_1/e2e_result.json`): PNG **3.17 MiB** (3 319 867 B) → 55 чанков, крупнейший кадр **81 974 B** (< 128 000) → реальный Chrome → `attach_ok=true`, `chips=1`, страница получила **тот же SHA-256** `00185310…fc97`, `size_matches=true`. Без ухудшения качества.
- ✅ **Разделение направлений (корень прошлой ошибки):** раньше обратная передача брала `task['images']` — это **ВХОДЯЩИЕ** картинки. Теперь:
  - **ВХОДЯЩИЕ** — `visual:`-захват и входы задачи → `visual_attachment.py`;
  - **ИСХОДЯЩИЕ** — файлы, созданные агентом, объявленные им в ответе маркером `[[attach: C:\path\shot.png]]` → `return_attachments.split_outgoing`.
  Входящие больше **не отражаются** обратно в ChatGPT.
- ✅ Оффер несёт **только метаданные** (`name`, `mime`, `sha256`, `bytes`, `parts`) — ни байтов, ни путей. Пути хранятся в `item['attachment_paths']` (внутреннее, в оффер не попадают).
- ✅ Новый вид сообщения `return_chunk{attachment,index}`: Bridge отдаёт чанк из файла, ограниченный `CHUNK_BYTES=60 KiB`. Проверки: `return_grant_invalid` (grant должен принадлежать **живому** офферу и его `item_id`), `return_chunk_unknown_attachment`, `return_chunk_file_missing`, `return_chunk_out_of_range`, `return_chunk_too_large`.
- ✅ **Расширение** (тестовая сборка через `patch_return_dom` + `patch_worker_return_chunk`): `attachmentsOf` валидирует только метаданные; `fetchAttachment` тянет все чанки, сверяет `bytes` и **SHA-256** через `crypto.subtle`, и только затем собирает Blob → `attachImages`. Повреждённые/укороченные данные → `attachment_sha_mismatch` / `attachment_size_mismatch`, вложения нет.
- ✅ **Защита сохранена:** `attachment_present` при чужих файлах/чипах; вставка только после `empty(composer)`; `cleanup()` удаляет свои вложения по `attachedCount`; нет `.focus()` и кликов по композеру.
- ✅ Агент может вернуть **только изображение**: `format_return(has_attachments=True)` не падает на пустом тексте.
- 🧪 Тесты: `test_return_attachments` **21 PASS**, `test_return_chunks` **6 PASS** (включая `grant`-форж и bounds), `test_gpt_return_protocol` **45 PASS**, остальные визуальные/уведомления — итого **141 PASS**; JS `test_attachments` + 4 набора расширения + `test_extension_return` PASS.
- 🐛 По ходу: (1) `return_chunk` не был в `returnKinds` worker и не пробрасывал `attachment/index` — добавлено в сборке; (2) `send()` шлёт `payload_sha256`, добавлен в разрешённый набор чанка; (3) я временно сломал условие проверки полей в протоколе — восстановлено, 45 тестов зелёные.
- ⚠️ **Для живого прогона:** перезагрузить тестовую сборку; Bridge перезапустить (новый Python-код чанков).
- 🚫 Commit/push нет. Production-расширение не тронуто. Search_JF не тронут. Bridge не перезапускался.

### B-IMG.7 — обратная передача изображений агентом в ChatGPT

- ✅ Предварительная проверка: очереди всех lane пусты, `B-IMG.7` в MAP отсутствовал — задача не дублировалась.
- ✅ **Сквозной контрольный тест** (`work/bimg7/e2e_result.json`): PNG агента 1 377 B → `bridge_sha256=9ac7dff7…a57a0` → оффер → реальный Chrome → `attach_ok=true`, `chips=1`, страница получила файл **ровно 1 377 B** (`size_matches=true`). Повторно уже пройденные проверки не гонялись.
- ✅ `cli_dispatcher/return_attachments.py`: только PNG/JPEG (по магическим байтам, не по расширению), ≤60 KB на файл, ≤90 KB суммарно, ≤3 вложений. Имя санитизируется, дубликаты схлопываются. Отказы: `attachment_missing`, `attachment_too_large`, `attachment_not_image`, `attachment_count_exceeded`, `attachments_total_too_large`.
- ✅ **Привязка к задаче:** вложения пишутся в `item['attachments']` конкретного `item_id`; в оффер попадают только своему элементу. Тест `test_attachment_stays_with_its_own_item` подтверждает, что второе задание их не получает.
- ✅ **Транспорт не менялся:** те же `return_poll`/`return_prepare`/`return_commit` и `MAX_FRAME=128 KB`; вложения — часть JSON оффера.
- ✅ **Расширение** (только тестовая сборка через `patch_return_dom`): `attachmentsOf(offer)` строго валидирует `data:image/(png|jpeg)` + 64-hex SHA + имя ≤80 символов, ≤3 штук. `attachImages` работает через единственный `input[type=file]` с DataTransfer + `change`.
- ✅ **Защита черновика и чужих вложений:** отказ `attachment_present`, если в инпуте уже есть файлы или в композере висят чипы; вставка начинается только после `empty(confirm.composer)`; при провале `cleanup()` удаляет **свои** вложения (`attachedCount`) и восстанавливает прежние узлы.
- ✅ **Без перехвата фокуса:** нет `.focus()`, нет клика по композеру/Send; только `input.files` + событие `change`.
- ✅ **Уведомления с настройкой в GUI:** `notifications.mode` в снапшоте + RPC `set_notification_mode`; селект «все ответы / только важные / выключены» в «Настройки → Уведомления о доставке».
- ✅ **Важность по типу события, а не по alias:** `IMPORTANT_EVENTS` (`uncertain`, `error`, `refused`, `failed`, `blocked`, `manual_delivery_unconfirmed`, `gpt_binding_changed`). Тест `test_important_mode_uses_event_not_alias` доказывает: успех от «важного» alias не будит владельца, а сбой будит. `is_important(alias)` помечен как deprecated.
- 🧪 Тесты: `test_return_attachments` **12 PASS**, `test_delivery_notify` **23 PASS**, JS `test_attachments` PASS, смежные наборы **126 + 73 PASS**, `npm run build` + CSS isolation PASS, `tsc --noEmit` чистый.
- 🐛 По ходу: (1) я по ошибке правил рабочий `return_dom.js` — откатил, патч перенесён в сборку; (2) `attachImages` сначала ссылалась на `now`/`sleep` из `create()` — заменено локальными таймерами; (3) `on_answer_delivered` переведён с `important=` на `event=`.
- ⚠️ **Для живого прогона:** перезагрузить тестовую сборку; Bridge перезапустить (новый Python-код загрузки/валидации/уведомлений).
- 🚫 Commit/push нет. Прямая передача изображений не тронута. Search_JF не тронут. Bridge не перезапускался.

### B-IMG.6 — SHA сверка, стрелка, debugger, уведомления, очередь

- ✅ **SHA-256 сверен (факт):** задача `b966babc` → `images[0].sha256 = 3fa1ccb3ae0a2b20fdd02e37fd1047b0b515b3bc4b85a2788fa9a208f32c0c21`, файл `3fa1ccb3ae0a2b20fdd02e37fd1047b0.png`, 27 588 B. Совпадает с эталоном **байт в байт**, `delivered=attached`. Codex в ответе назвал тот же хеш.
- 🐛 **Стрелка прокрутки в PNG:** `hideFloating` фильтровал только `position:fixed|sticky`. У ChatGPT стрелка часто `position:absolute` внутри relative-обёртки → фильтр её пропускал. Исправлено: второй аддитивный признак по `aria-label` («Scroll to bottom» / «прокрутить вниз») и `data-testid` (`scroll-to-bottom-button`), но **только** при реальном пересечении клипа. Обычный контент не задевается.
- ✅ **Немедленное отключение `chrome.debugger`:** проверено по коду — `detach` стоит первым оператором в `finally`, сразу после `Page.captureScreenshot`; между снимком и detach нет ожиданий.
- ✅ **Уведомления с тремя режимами** (`cli_dispatcher/delivery_notify.py`): `all` / `important` / `off`. `should_notify()` — единая чистая политика. `intermediate=True` **никогда** не уведомляет (в `all` тоже). Tray-хелпер скрытый, без `SendKeys`/`Activate`/`SetForegroundWindow` — фокус не перехватывается. Ошибка уведомления не ломает доставку. Подключено к `_deliver_one` в ветке `sent`. **Важность по alias была заменена на важность по типу события в B-IMG.7.**
- 📍 **Проблема очереди зафиксирована (без реализации).** Факт из runtime: в inbox 1 строка `pending`, target `BridgeCursor` / `cursor_cli`. Guard в `native_store.receive`:
  ```
  SELECT result FROM events WHERE pin=? AND state='uncertain'
  ```
  ключ — **только `pin` + `gpt_binding`**, без alias/executor. Значит `uncertain` одного исполнителя **блокирует всех** на том же чате (`multi_agent` при этом уже сериализует per-alias и умеет параллельность).
  **Предложение на будущее:** ключ блокировки `(pin, target|executor)` вместо `pin`; строки без target считать «чат-широкими» (совместимость). Не реализовано — требует согласования.
- 🧪 Тесты: `test_delivery_notify` **22 PASS** (матрица режимов, промежуточные, отсутствие фокуса), `test_gpt_return_protocol` + `test_result_delivery` + визуальные **72 PASS**. JS `test_overlays` PASS с новым кейсом absolute-FAB.
- 🚫 Commit/push нет. Захват и транспорт не переписывались; рабочее расширение не менялось.

### B-IMG.5 — полностью автоматическое прикрепление по `visual: <id>`

- 🎯 Владелец ставит в сообщении `VISUAL_BEGIN:<id>` … `VISUAL_END:<id>` и пишет в задании `visual: <id>`. Захват делает **расширение**, Bridge только валидирует файл и прикрепляет к Codex. Ни кнопок, ни копирования путей, ни прокрутки.
- 🏛 **Архитектура (требование владельца, 15.12):** захват идёт через **расширение Chrome + Native Messaging**. CDP-порт 9222 **не используется**, второй Chrome **не запускается**. Ранее сделанная реализация на `SyncCdp`/9222 удалена целиком (`cli_dispatcher/visual_capture_service.py` удалён, `bridge/visual/auto_capture.py` переписан на валидацию).
- ✅ Поток: `content.js` → `worker.js`: `visualIdFromText(event.text)` → `captureMarkerBlock(tabId, id)` (debugger attach → `Page.captureScreenshot` с `captureBeyondViewport` в **document-координатах** → detach в `finally`) → `analysePng` (пустой кадр = отказ) → `downloads` в `bridge-visual/<sha>.png` → native `candidate` с `visual_path` + `visual_sha256`.
- ✅ `native_store.receive`: поля `visual_path`/`visual_sha256` **опциональны**; текстовый формат не изменился. Проверки: абсолютный путь `.png`, 64-hex SHA, `visual_sha_without_path` → отказ.
- ✅ `bridge.visual.auto_capture.plan_visual(visual_id, visual_path=, visual_sha256=)`: только валидация (существование, PNG-сигнатура, ≥400 B, совпадение SHA). Отказы: `visual_not_captured`, `image_missing`, `image_not_png`, `incomplete_png`, `image_sha_mismatch`. Никакого CDP.
- ✅ `multi_agent._route`: `visual:` → Codex-only, путь валидируется до постановки в очередь; при отказе задача **не** ставится и текстом не уходит.
- ✅ Один JS на два потребителя: `bridge/visual/capture_markers.js` — источник для расширения и тестовой сборки.
- 📍 Факт из замеров (`work/_bimg5_diag*.py`, 4 пробы на локальной странице): `clip` во вьюпортных координатах → 1 цвет (пусто); в **document-координатах** + `captureBeyondViewport` → 1000 цветов. Прокрутка не нужна — только правильная система координат.
- ✅ `work/chrome-handoff-install/native-host.json`: в `allowed_origins` аддитивно добавлен id тестовой сборки `ffpbohgiobfejbiggklnnpfleieaonjl` (бэкап `.json.bak`, рабочее расширение и его id не тронуты).
- 🧪 Тесты: `test_visual_capture` (валидация + **архитектурный guard**: модуль не содержит `SyncCdp`/`9222`/`captureScreenshot`), `test_visual_attachment` (грамматика `visual:`), `test_native_visual_fields` (опциональные поля, отказы), JS `test_visual_path` (захват в worker, пути+sha, нет 9222). Итого **103 Python PASS** + 5 JS-наборов PASS.
- 🐛 Найдено пробами: (1) `Runtime.evaluate` с голой стрелкой не вызывается; (2) порог 2000 B отбрасывал валидный PNG на 1.4 KB → 400 B + пиксельная проверка; (3) скролл и ожидание кадра не помогали — причина была в системе координат.
- 🐛 **Живой тест 620e583c провален — причина установлена по логам (не гипотеза):**
  1. **В inbox пришёл candidate БЕЗ `visual_path`** (event 392: `visual_path=None`, поля визуала отсутствуют). Значит команду передало расширение **без кода захвата** — production `onmcil…` 0.1.14.
  2. **Тестовое расширение установлено и включено** (`ldcimgpdmdkkcdbgjhpenbedlblegieb`, `granted_permissions` содержит `debugger`+`downloads`), путь `work/bimg2b/extension_test`. **Оба расширения наблюдают один и тот же чат.** Production отправил candidate первым; вторая попытка отсеклась по `UNIQUE(pin,response_id)` → `duplicate_response_id`.
  3. **PNG не создавался вообще**: папки `Downloads/bridge-visual` и `state/multi_agent/visual` не существуют.
  4. **`--image` не передавался**: в истории задачи `620e583c` нет поля `images`; `request_text` содержит `visual: bridge_final01` **внутри тела** — старый парсер его не распознал.
  5. **Блокировка не сработала потому, что живой Bridge загрузил код до правок:** процесс стартовал **03:06:58**, а `command_format.py` изменён **04:33:15**, `multi_agent.py` **04:51:28**, `native_store.py` **04:54:48**.
- ✅ **Исправление 1 (факт из профиля):** `allowed_origins` native-host содержал **неверный id** (`ffpbohgi…` — мой path-hash guess). Реальный id из `Secure Preferences` — `ldcimgpdmdkkcdbgjhpenbedlblegieb`. Исправлено, богус удалён, бэкап `.json.bak2`.
- ✅ **Исправление 2 (защита на транспортном слое):** `native_store.receive` отклоняет candidate со строкой `visual:` в тексте, но **без** `visual_path` → `visual_required`. `native_host.py` работает отдельным процессом и читает модуль при каждом запуске, поэтому защита действует **без перезапуска Bridge**.
- ✅ **Исправление 3 (второй барьер, найден чтением кода):** `native_host.serve` сверял origin **только** с `config.extension_id` и вернул бы `extension_origin_mismatch` тестовой сборке. Теперь `_allowed_origins()` берёт список из соседнего `native-host.json` (тот же источник, что проверяет Chrome), малформированные записи игнорируются, production id остаётся главным.
- ✅ **Конфликт расширений разрешён безопасно** (`test_visual_conflict_resolution`): candidate production-сборки без картинки → отказ `visual_required`, ничего не записывается, тот же `response_id` остаётся свободным; candidate тестовой сборки с PNG → принят. Порядок прихода больше не важен.
- 🧪 Тесты: **153 Python PASS** (`test_native_host_origins` 6, `test_visual_conflict_resolution` 1, `test_native_visual_fields` 10, `test_extension_handoff_mvp` 41, визуальные и смежные наборы).
- ⚠️ **Для живого прогона нужно от владельца:** (1) **отключить production-расширение** на время теста — два расширения на одном чате конфликтуют; (2) **штатно перезапустить Bridge** для загрузки нового Python-кода; (3) перезагрузить тестовую сборку.

### B-IMG.5 — регрессия захвата и возврат механизма B-IMG.3

- 🐛 **Повторный живой тест → `visual_blank_frame`. Причина установлена сравнением двух реализаций:**
  - **B-IMG.3** (проверен владельцем, работал даже в свёрнутом Chrome): `scrollToRect` → блок внутри своего скролл-контейнера выводится в кадр → **viewport-клип** → `restoreScroll`.
  - **B-IMG.5** (провал): document-клип + `captureBeyondViewport` **без прокрутки**.
  - 📍 **Факт:** ChatGPT держит ленту во **внутреннем overflow-контейнере**. Chrome не композитит его содержимое за пределами видимой части, поэтому document-клип даёт пустой кадр — независимо от координат.
  - 🧪 **Воспроизведено на одинаковой разметке** (`work/_bimg5_regression_proof.py`, внутренний скроллер): A) document+beyond → **1 цвет** (пусто); B) scroll+viewport → **588 цветов** (реальный контент). Один блок, разница только в механизме.
- ✅ **Регрессия подтверждена → механизм B-IMG.3 возвращён** в `captureMarkerBlock`: измерение → `scrollToRect` → повторный замер → `hideFloating` → **viewport-клип без `captureBeyondViewport`** → `analysePng` → сохранение → `restoreScroll` в `finally`.
- ✅ Защита от пустых кадров **не ослаблена**: `analysePng` на месте, `visual_blank_frame` остаётся отказом. Пороги и координаты не трогались.
- ✅ **Прокрутка владельца восстанавливается** (проверено): 500 → 2264 → **500**, `restored=true`, режим `container`.
- 🚫 Транспорт и интеграция Codex не переписывались; commit/push нет.

- 🚫 Commit/push нет. Рабочее расширение не заменялось. Search_JF не тронут.

### B-IMG.4 — PNG как настоящее вложение в Codex

- ✅ **Контрольный тест (факт):** PNG с надписью `CTRL-62CDD7`, которой **нет** в промпте, отправлен в Codex через `codex exec`. Ответ модели — `CTRL-62CDD7`. Модель реально получила пиксели.
- 📍 Неизвестный факт закрыт: `codex exec` **поддерживает** `--image`. Форма `-i <FILE>...` variadic и проглатывает промпт → используется только `--image=<path>`.
- ✅ `cli_dispatcher/visual_attachment.py`: `store_image` (sha-named файл + проверка хэша), `load_image`, `resolve_for_task(required=)`. Отказы: `image_empty`, `image_not_png`, `image_missing`, `image_sha_mismatch`, `image_required`, `image_too_large`.
- ✅ Грамматика команд: строка `image: <абсолютный путь .png>` (до 4 штук) в блоке `@bridge`. Проброс: `CommandSyntax.images` → `ParsedCommand.images` → `QueuedTask.images` (переживает restart очереди).
- ✅ `codex_executor`: повторная валидация перед запуском; `provider.send(images=...)`; при отказе — статус `refused` + причина, задача **не** запускается текстом.
- ✅ `CodexCliProvider.send(images=)` → аргументы `--image=<path>`.
- ✅ История задания (`results.store(images=)`) хранит `path`, `sha256`, `bytes`, `source`, `delivered` (`attached` / `refused`).
- ✅ Расширение сохраняет PNG через `downloads` в `bridge-visual/<sha>.png`, попап показывает готовую строку `image: <путь>`.
- 🐛 Найдено тестом E2E: `_payload` возвращал `CommandSyntax` без `images` → картинка терялась. Исправлено.
- 🧪 Сквозной тест `work/bimg4/e2e_result.json`: `hash_match=true`, `recognized=true`, `outcome=ok`.
- 🧪 Регрессии: `test_visual_attachment` **15 PASS**; `test_multi_agent` + `test_gpt_agent_commands` + `test_acp_session_persist` **41 PASS**; `test_handoff_command_format` + `test_control_list_agents_capture` **25 PASS**; JS `test_extension` PASS; 4 набора расширения PASS.
- ✅ Совместимость: команда без `image:` парсится как раньше (`images=()`), текстовый транспорт не менялся.
- 🚫 Commit/push нет. Рабочее расширение не заменялось. Search_JF не тронут.

### B-IMG.3 — захват по маркерам (авто-прокрутка; ✅ актуальный механизм, возвращён после B-IMG.5)

- 🐛 Живой тест 2b: в PNG попадала **плавающая круглая стрелка прокрутки**; при неактивной вкладке — **`block_outside_view`**.
- 📍 `block_outside_view` — **собственный фильтр** `select()` (`b.y >= 0 && b.y + b.h <= composerTop`), не Chrome. `chainOf`/`measure` берут `getBoundingClientRect()` — только текущая прокрутка.
- 🐛 **Живой тест 3 дал полностью чёрный PNG** (`clip 768×646 @ y=27792`, 3937 B). Причина: клип лежал в **внутреннем overflow-скроллере**, а `captureBeyondViewport` не рендерит содержимое, обрезанное внутренним контейнером → захватывалась неотрисованная область. Не виртуализация.
- ✅ **Фикс:** `scrollToRect` автоматически прокручивает блок внутри его скроллера (`computeScrollTarget`), снимок — **вьюпортным клипом** после прокрутки, затем `restoreScroll` возвращает исходную позицию. Ручная прокрутка владельцем не нужна, вкладка не активируется.
- ✅ **Модуль `capture_markers.js`**: прямоугольник между `VISUAL_BEGIN:<id>` и `VISUAL_END:<id>`.
  - `resolveId` (pure): уникальная пара, правильный порядок; отказы `marker_missing` / `marker_duplicate` / `marker_ambiguous` — содержимое **не угадывается по тегам**.
  - `boundsFor` (pure): верх = верх BEGIN, низ = низ END, ширина = текстовая колонка, а не текст маркера.
  - `absRectDeep`: складывает прокрутку всех родительских скроллеров → абсолютные координаты.
  - `hideFloating` / `restoreFloating`: временно скрывает `position: fixed|sticky`, пересекающие клип.
- ✅ **Проверка содержимого кадра** `analysePng`: canvas-семплирование 64×64, число цветов, min/max/mean яркости, контраст. `colors ≤ 2` или контраст < 8 → **`blank_frame`**, OK не выдаётся, PNG не отдаётся.
- ✅ `worker.js` → `capture_markers`: attach → `Page.setWebLifecycleState: active` (без фокуса) → снимок → `detach` в `finally`; отказы: `not_bound_chat`, `marker_*`, `bounds_too_small`, `incomplete_png`, `blank_frame`, `block_taller_than_viewport`, `markers_lost_after_scroll`, `debugger_capture_failed`.
- ✅ Попап: «🎯 Захватить по маркерам» + поле id; вывод цветов/контраста/яркости и режима прокрутки с восстановлением. Механизм 2b сохранён отдельной кнопкой и регрессией.
- 🧪 Offline: `test_capture` **PASS**, `test_container_dom` **PASS**, `test_markers` **PASS** (6 `resolveId`, 4 `computeScrollTarget` на числах живого теста, 4 `boundsFor`, 8 потоков worker включая `blank_frame`), `test_overlays` **PASS**. `node --check` 4/4.
- ⚠️ Блок выше вьюпорта при `height > window.innerHeight` одним кадром не снимается → явный отказ `block_taller_than_viewport`. Свёрнутый Chrome: `setWebLifecycleState` — попытка пробуждения без фокуса, при провале будет отказ с диагностикой.
- 🚫 Рабочее расширение не заменялось, второй Chrome не запускался, commit/push не делались.

### B-IMG.2b — захват визуальных макетов через расширение (тестовая сборка)

- 🎯 Цель: отдельный `chrome.debugger`-захват одного графического блока ChatGPT, без правки рабочего расширения и текстового транспорта.
- ✅ Собран **тестовый** билд `work/bimg2b/extension_test/` (gitignore): `manifest` + `debugger`, версия `0.2.0`, без фиксированного `key` → свой ID `ffpbohgiobfejbiggklnnpfleieaonjl`. Рабочее расширение `experiments/.../0.1.14` **не изменено**.
- ✅ `capture_find.js`: выбор **только графического** блока (img/canvas/svg/figure/artifact). `table`/`pre` отбрасываются **и в `collect()`, и повторно в `select()`**.
- ✅ **Определение границ макета** (живой тест 15.12 показал захват только графика 736×221 без заголовка/статистики/кнопки): `chainOf` строит цепочку родителей до `[data-turn-key]`, `pickContainer` выбирает самый высокий уровень, который добавляет контент (заголовок/кнопка/+40 символов) **и** имеет видимую рамку. Стопы: `message_root`, `stopped_too_wide` (>2.2×), `stopped_too_tall`, `stopped_too_big`. Если подходящего родителя нет — захватывается сам график (прежнее поведение сохранено как регрессия).
- ✅ Диагностика в попапе: размер контейнера, размер графика, уровень, причина, полная цепочка родителей с метками `H`/`B`/`[MSG]` и длиной текста.
- ✅ `worker.js` → `capture_check`: attach `1.3` → `Page.captureScreenshot(clip)` → `detach` в `finally`; отказы: `not_bound_chat`, `no_graphical_mockup`, `block_under_composer`, `block_outside_view`, `ambiguous_block_choice`, `debugger_capture_failed`.
- ✅ Попап: «🔗 Привязать этот чат (тест)» (локальный pin + запрос host-permission) и «📷 Проверить захват» + поле задержки для проверки неактивной вкладки; превью + «Скачать PNG».
- 🐛 Найдено и исправлено по ходу: (1) `select()` пропускал таблицу — защита была только в `collect`; (2) `png_size` был заглушкой `[0,0]` — теперь из IHDR; (3) `popup.js` вызывал `BridgeHandoff.pinOf`, но `core.js` в попапе не подключался.
- 🧪 Offline: `node work/bimg2b/test_capture.cjs` → **PASS** (manifest, порядок скриптов попапа, 14 кейсов выбора, 9 кейсов `pickContainer`, 6 сценариев attach/detach включая ошибки). `node work/bimg2b/test_container_dom.cjs` (jsdom, реальная DOM-структура макета) → **PASS**: график 736×221 корректно расширяется до карточки 760×520, тело сообщения `[MSG]` исключено. `node --check` по трём файлам — OK.
- ⬜ Живая приёмка **требует владельца**: загрузить `work/bimg2b/extension_test` как распакованное, подтвердить предупреждение Chrome о `debugger`. Инструкция — `work/bimg2b/INSTALL.md`. Для применения правки границ: `chrome://extensions/` → **Обновить** (↻) на тестовой сборке.
- ⚠️ В закреплённом чате M7 графического макета нет (2 таблицы + 1 код) → ожидаемый ответ `no_graphical_mockup`. Нужен чат с реальной картинкой/схемой.
- 🚫 Рабочее расширение не заменялось, второй Chrome не запускался, commit/push не делались.

### Автовозврат после смены GPT-чата

- Возвраты M5 для inbox №322 (`bc603f5e…`) и №323 (`61ff3307…`) закрыты как `cancelled / gpt_binding_changed` через `GptReturnQueue.mark()` под штатной блокировкой после выхода Bridge. Активных резервов и выданных разрешений Send не было. Резервная копия `queue.before-cancel-322-323-*.json.bak` хранится рядом с runtime-очередью. Сравнение подтвердило сохранность обоих полных ответов, всех остальных записей и `sent_digests`.
- Счётчик ожидания транспорта расширения показывает текущую привязку. Старые привязки доступны в истории. При неподтверждённой очистке редактора ответ остаётся в `not_attempted` с причиной `preflight_draft_cleanup_unverified`, и очередь может предложить следующий результат, когда редактор снова доказанно пуст. Защита пользовательского черновика и квитанция Send сохранены.
- Проверка: обе новые регрессии упали до исправления и прошли после него. В профильной серии Python 76 прошли, сбой `test_existing_desktop_owner_revokes_offer_before_send[rebind]` отдельно воспроизведён на прежнем коде. Регрессия расширения по DOM автовозврата, STOP, перепривязке и восстановлению прошла.
- Для загрузки изменения достаточно штатного запуска Bridge обычным ярлыком. Изменение находится в Python, сборка пульта или перезагрузка расширения для него не нужны. Живую отправку этой правкой не проверяли.

### Активность исполнителей — этап 2 и восстановление после сбоя

- Сохранён незавершённый UI этапа 2. Главная карточка показывает проект и текущую операцию, лента задачи группирует операции, показывает план и разделяет итоги исполнения и доставки. Контракт RPC этапа 1 сохранён.
- Навигационные кнопки оставались в сборке, но скрывались при переполнении Home. Панель навигации находится над STOP вне прокручиваемой области. Регрессия проверяет область клика всех пяти кнопок в Chromium при размере 338×440.
- В живом M5 расширение 0.1.12 зарегистрировало `streaming → stabilizing → marker_missing` для того же ID, из финальной разметки которого штатный парсер извлёк `bridge: list_agents`. Промежуточный текст не сохранялся. Tracker преждевременно закрывал такой ID. В 0.1.13 тот же ID можно перепроверить после обновления разметки, пока реплика последняя и её генерация наблюдалась. Требования стабильности, привязки и дедупликации сохранены.
- Popup 0.1.12 выводил фиксированное сообщение об отключённой отправке после получения разрешения Native Messaging, независимо от включённых переключателей Bridge. Popup 0.1.13 показывает наблюдение и указывает, где проверять переключатели.
- После аварии рабочий inbox #317 уже был архивирован штатным восстановлением как `abandoned / executor_interrupted_before_final_report`. Записи #314–316 сохранили статус `sent`, рабочий relay поднялся после запуска. Для диагностики использовалось чтение; задания и результаты не запускались повторно.
- Проверка: сборка и изоляция CSS, 151 UI-тест, 5 проверок production dist в Edge, 41 тест Native Messaging и захвата, 21 профильный тест активности и восстановления. Изолированный WebView2 загрузил production dist с тестовым сервисом и сохранил фокус исходного окна. Рабочую отправку на новой версии не запускали.
- Для рабочей приёмки нужен штатный перезапуск Bridge и перезагрузка расширения 0.1.13. Новый живой цикл провести после отдельного GO. Старый ответ M5 оставить в baseline.

### Активность исполнителей — этап 1

- По исследованию на `34028fd` Codex JSONL и Cursor ACP нормализуются в структурированные записи до формирования текстовой выдачи. Операции обновляются по ID в пределах задачи и исполнителя. Завершение ACP сохраняет название, тип и путь из начала вызова. Codex читает пути и виды изменений из `item.changes[]`.
- `TaskActivityStore` сохраняет активные операции, текущие планы и последние 16 ревизий каждого плана. Повторы состояния не создают строк. Подтверждённый STOP закрывает оставшиеся операции этой задачи, а итог исполнения хранится отдельно от статуса возврата в GPT.
- В историю текущей задачи входят только обновления активного ACP-хода с подтверждённым ID сессии. Воспроизведение при `session/load`, `agent_thought_chunk`, сырые выводы инструментов и диффы не сохраняются. Из Codex берётся только опубликованная сводка JSONL `reasoning.text`.
- Старые строки активности читаются в исходном формате. RPC `list_task_activity` сохраняет существующие поля и добавляет `active_operations`, `plans` и `executions`. Работающий Bridge не перезапускался. Проверки офлайн, без обращений к моделям.
- Проверка: 144 профильных теста прошли, финальная проверка хранилища и переходов состояния — 16 тестов. Два известных сбоя (`acp_live_armed` и старое ожидание бюджета 1800 с) отдельно воспроизведены на `34028fd`.
- По ревью `c61fc52`: при запуске владелец хранилища переводит старые активные операции без подтверждённого живого процесса в `unconfirmed`, затем применяет лимиты истории. Записи работающих исполнителей защищены по PID из SQLite. Отсутствие шагов плана и повреждённые текстовые записи больше не блокируют ленту. Задачи, очередь исполнения и результаты при этом не удаляются.
- Автовозврат `5a789ec7-0d3d-46ae-8611-e176d96c8896`: результат Codex сохранён, SQLite #314 завершён как `sent`. Антициклический фильтр `record_completed_answer` отверг исходный текст с обоими буквальными маркерами результата до создания записи очереди. Точный payload и контроль без маркеров воспроизведены на временной очереди. Доставка и транспорт не изменены. Ограничение и обход на уровне текста отчёта описаны в [BRIDGE_PROTOCOL.md](BRIDGE_PROTOCOL.md).
- Профильная регрессия: 166 прошли. Три падения отдельно воспроизведены на чистом `c61fc52`: `test_transport_choice_does_not_arm_live_send`, `test_acp_budget_is_snapshotted_and_survives_stop_and_restart` и `test_existing_desktop_owner_revokes_offer_before_send[rebind]`. Примеры команд и результата в BRIDGE_PROTOCOL.md проверены без запуска агентов.

### Cursor + Codex: реальные лимиты в пульте

- 🎯 Цель: на Home рядом показывать остаток Codex (5 ч / 7 д) и Cursor (Auto / API) с локальным временем сброса; общий Cursor — в details; без выдуманных % и без траты токенов.
- ✅ Backend `cursor_rate_limits.py`: `GetCurrentPeriodUsage` на `api2.cursor.sh`, Bearer из CLI `auth.dpapi` (DPAPI); `remaining = 100 − server used%` только; кэш/coalesce/60 с / `stale` как у Codex; 401/429/5xx/timeout/network → typed error + last-known; без auth → `no_auth` / «Нет данных»; токены не пишем и не логируем.
- ✅ UI: секция «Лимиты» (Codex — 5 часов / 7 дней, Cursor — Auto / API); `↻` обновляет оба провайдера последовательно; устарело + время обновления; без вертикального скролла Home.
- 🧪 Offline: 10 `test_cursor_rate_limits` + 7 Codex PASS; TransferMini 53 PASS; `npm run build` + CSS isolation PASS; живой RO-probe usage (Auto/API/total + billing end) и cache smoke без печати секретов. Bridge не перезапускали. Main не трогали.
- ⬜ Дальше: живая приёмка панели после штатного restart Bridge.

### Home: компактные строки активных исполнителей

- 🎯 Верхняя карточка Home показывает всех busy-исполнителей: проект (имя папки repo), последнее событие из `list_task_activity`, elapsed; автообновление ~1,5 с.
- ✅ Нет событий → «Ожидание событий»; нет задач → прежний idle («Ожидание задачи»). DotMatrix + полоса без процентов. Длинный текст клипится; полная лента на «Задачи».
- 🔒 Геометрия/высота Home без роста, без вертикального скролла страницы; Astra / no-activate сохранены.
- 🧪 Offline: TransferMini + taskActivityView 63 PASS; `npm run build` + CSS isolation. Bridge не перезапускали. Main не трогали.
- ⬜ Дальше: живая приёмка после штатного restart Bridge.

### Автовозврат: структурный defer переходных состояний до Send

- 🐛 Подтверждено: task `d1ee8c9d` → `completed` / `not_attempted` / `preflight_send_button_missing`. Пользователь писал одновременно с завершением; расширение вставило результат, сняло свой черновик и не возобновило доставку.
- 📍 Причина: allowlist `_DEFER_BEFORE_SEND` не покрывал переходные preflight-состояния (кнопка Send временно отсутствует и др.) → sticky `not_attempted` + `spent` без `waitingHint`/`retryIfReady`.
- ✅ Политика: `held_status_for_uncommitted_failure` — по умолчанию defer для `preflight_*` / временных `insert_*` / `permit_*` до committed Send; sticky denylist только для unsafe (`manual_delivery_unconfirmed`, document/stop). Пользовательский черновик не трогаем; после Send без квитанции auto-retry нет. MutationObserver / input по-прежнему зовут `retryIfReady` после ответа ChatGPT.
- 🧪 Offline: `test_gpt_return_protocol` + integration (кроме известного `[rebind]`) PASS; `test_extension_return.cjs` PASS (missing Send → defer → resume). Bridge не перезапускали. Main не трогали.
- ✅ Часть 1 закрыта коммитом `e59ec5f`. ⬜ Живая приёмка после reload расширения.

### UI: шире Home + страница «Задачи»

- 🎯 Home +112 DIP (`BASE_WIDTH` 338→450, clamp до 520); высота 680 без роста. `EXPANDED_SIZE` 860×680. Чипы GPT/CLI/Codex в одну строку; home без вертикального скролла на стандартном размере.
- ✅ «Задачи»: активные исполнители сверху; свободные в свёртке `Свободные · N`; активность без горизонтального скролла; безопасный Markdown (`**` / `` ` `` / переносы, HTML escape); русские ярлыки kinds.
- 🔒 Astra / dock / no-activate / STOP / лимиты / настройки без изменений контракта.
- 🧪 Offline: geometry/prefs/dispatcher 36 PASS; TransferMini + taskActivityView 57 PASS; `npm run build` + CSS isolation PASS. Bridge не перезапускали. Main не трогали.
- ⬜ Дальше: живая приёмка после штатного restart Bridge (новый UI в WebView2).

### CursorCLI ACP — периодический таймаут `session/load`

- На базе `3e44ba3` изучены истории BridgeCursor `a1c27e1d` и SubRipper `b1343906`. Оба RPC истекли через 45 с, stderr пуст, `session/prompt` отсутствует, процессы завершил Bridge. Успешная загрузка той же сессии BridgeCursor `dc114b71` заняла 6,047 с.
- Реальный CursorCLI `2026.11.22-e9042b2` проверен на локальных копиях двух отдельных SQLite-хранилищ. Подтверждены последовательная загрузка через junction, параллельная загрузка одного ID через два профиля на общей копии и параллельная загрузка разных ID из отдельных каталогов без junction. Искусственная блокировка `BEGIN IMMEDIATE` дала явный RPC-отказ примерно за 5,5 с у обоих агентов. Параллельный холодный запуск иногда задерживал `initialize`; это отдельный симптом, он возникает до `session/load`.
- Трассировка временной копии CLI показала, что Cursor сначала открывает хранилище, затем воспроизводит историю перед RPC-ответом. В проверенных успешных загрузках получили 1543 и 2848 кадров истории, `session/load` завершался за 4,0–14,7 с. Соединения TCP/443 в успешных попытках устанавливались за доли секунды, но это не измеряет время серверного RPC. Таймаут `session/load` на изолированном стенде не воспроизвёлся, его причина пока неизвестна.
- Устранён пробел в журнале Bridge: `last_setup_rpc.stdout` хранит число JSON-кадров, запросов сервера и кадров истории выбранной сессии, время первого и последнего кадра. Это позволяет различить молчание CLI, остановку во время воспроизведения истории и входящие запросы без итогового RPC-ответа. Содержимое кадров и ID сессии не сохраняются. Таймаут, STOP, модель и живые сессии не менялись. `session/prompt` не вызывался.
- Проверка изменений: 75 профильных тестов прошли. С новым журналом успешно прошли последовательная и параллельная загрузки копий обеих сессий. Счётчики будут доступны для следующего естественного сбоя после штатного применения обновления.

### Этап 4 — UI диспетчера задач Bridge

- 🎯 Цель: страница «Задачи» в TransferMini + шире expanded-пульт; счётчики активных/ожидающих; очередь, отмена, адресный STOP, `max_parallel` (default 2); автообновление `list_task_activity` с coalesce message chunks.
- ✅ Геометрия: Home `BASE_WIDTH` 450 / `EXPANDED_SIZE` 860×680 (высота Home без роста). Стиль Astra / dock / no-activate / STOP / Codex limits / автовозврат сохранены. См. блок «UI: шире Home + страница Задачи».
- ✅ Snapshot: `current_task_id`, `current_started_at_ms`, `queue[]`, `max_parallel`. API: `cancel_multi_agent_task`, `set_max_parallel`.
- ✅ UI: home counts + nav «Задачи»; карточки исполнителей; раскрываемая активность; настройка параллелизма на Tasks и в «Автоматизация».
- 🧪 Offline: `test_task_dispatcher_api` + multi_agent/activity/geometry/prefs 74 PASS; TransferMini + taskActivityView 53 PASS; `npm run build` + CSS isolation. Bridge не перезапускали. Main не трогали.
- ⬜ Дальше: живая приёмка после штатного restart Bridge (новый UI в WebView2).

### Этап 3 — внутренняя активность исполнителей

- 🎯 Цель: единый поток событий выполнения задач (Cursor ACP + Codex) для страницы «Задачи», без лишних вызовов модели и без UI в этом слое.
- ✅ `TaskActivityStore` (`multi_agent/activity`): kinds `file_read` / `file_write` / `command` / `test` / `message` / `error`, `task_id` + `at_ms` + alias; cap 200 событий/задачу и 100 задач; redact секретов.
- ✅ Источники — уже существующие протоколы: Codex JSONL → `CliEvent` → `record_cli`; ACP `session/update` tool/message → `on_activity` → `record_acp`; CursorCLI ask path тоже через `on_event`.
- ✅ API: `DesktopService.list_task_activity(alias='', task_id='', limit=50)` + proxy на `DesktopApiHost`. Параллельность / очереди / STOP / автовозврат не менялись.
- 🧪 Offline: `test_task_activity` 9 PASS; multi_agent + ACP development + cli_events 51 PASS суммарно. UI не трогали. Bridge не перезапускали. Main не трогали.
- ✅ Этап 4: UI страницы «Задачи» на этом API — см. блок выше.

### Этап 2 — очереди и параллельное исполнение

- 🎯 Цель: ChatGPT шлёт новые задания, не дожидаясь конца предыдущих; без второго диспетчера.
- ✅ На существующем `MultiAgentHub` / `AgentLane`: FIFO на alias, приём в очередь при `busy`, durable `lanes_queue.json` (без `manual_permit` и без авто-рестарта `uncertain`), `max_parallel` по умолчанию 2, mutex одного worktree (`repo_key`), `cancel_task` для очереди, `stop_agent` / STOP, независимые results / gpt_return.
- 🐛 Интеграция после `0cf5c3d`: `bridge_gate` звал `process_ready()` с `wait=True` → sync Codex/ask без `max_parallel`; inbox `receive` клинил новые команды на любом `pending`.
- ✅ Финиш: `bridge_gate` → `process_ready(wait=False)` + drain completions; оба пути claim с `limit_parallel`; NativeStore блокирует только `uncertain`, не `pending`. Интеграционный тест: два долгих Codex + третья в очереди, restore queue + `recover_pending`.
- 🧪 Offline: multi_agent + handoff mvp (bridge_gate parallel) + gpt_return_extension_integration PASS; известный baseline `…revokes_offer…[rebind]` FAIL. uncertain клинит capture. LLM не жгли. UI не меняли. Bridge не перезапускался.
- ⬜ Дальше: живая приёмка после штатного restart Bridge; UI параллельности — отдельно.

### Автовозврат: надёжный отложенный resume после конфликта с вводом (этап 1)

- 🐛 Симптом (подтверждён владельцем): при конфликте с пользовательским вводом расширение снимает собственный черновик, но результат потом не возвращается.
- 📍 Причина: часть preflight-отказов до Send (`preflight_composer_text_mismatch`, `preflight_draft_cleanup_unverified`, `preflight_send_button_disabled`) писалась как `not_attempted` без `deferred` → запись выпадала из ready/`held_*`, локальный `spent` блокировал повтор; после cleanup не вызывался `retryIfReady`.
- ✅ Фикс: эти причины входят в `_DEFER_BEFORE_SEND` → `held_draft` / `held_busy`, резерв вставки снимается, очередь и digest переживают reopen; расширение после deferred fail снова ставит `waitingHint` и в `finally` зовёт `retryIfReady` когда composer свободен. Пользовательский черновик cleanup не трогает (только точное совпадение payload). `manual_delivery_unconfirmed` и committed Send по-прежнему без auto-defer. STOP / disarm / binding без изменений.
- 🧪 Offline: `test_gpt_return_protocol` + `test_gpt_return_extension_integration` (кроме известного `…revokes_offer…[rebind]` на baseline) PASS; `test_extension_return.cjs` PASS (mismatch → keep draft → resume). Очереди исполнения и UI не менялись. Bridge не перезапускался.
- ⬜ Дальше: живая приёмка после штатного перезапуска Bridge + reload расширения; очереди исполнения / UI — отдельные этапы.

### CursorCLI ACP — сроки подготовки сессии и диагностика

- В историях заданий зафиксирован таймаут `session/load` и `session/new` при общем сроке ожидания 10 с. На установленном CursorCLI `2026.11.22-e9042b2` реальный `session/new` с окружением Bridge и обычным профилем ответил за 17,11 с. Ручной и скрытый запуск используют тот же Node и entrypoint. При успешных RPC процесс оставался жив, а `exit_code=1` наблюдался после его закрытия самим Bridge.
- Для `session/new` и `session/load` установлен отдельный срок 45 с. `update_agent … session=new` сохраняет старую привязку до подтверждения новой. В диагностике процесса есть длительность и итог последнего RPC подготовки, признак завершения по запросу Bridge и категории stderr без исходного текста. Для ошибки создания сессии эти поля доступны в событии `acp_session / setup_failed`.
- Реальная проверка изменённого клиента с изолированной конфигурацией Bridge прошла без `session/prompt`: новая сессия ответила за 2,11 с, прежняя сессия BridgeCursor загрузилась за 2,95 с. Живой реестр и работающий Bridge не менялись.
- Регрессии: 67 прошли. Два старых сбоя отдельно подтверждены на `da74f75`: ожидание поля `acp_live_armed` и устаревшее ожидание бюджета 1800 с вместо 0. Для применения нужен штатный перезапуск Bridge после доставки отчёта.

### Cursor: исследование источника лимитов (этап 2) → закрыто реализацией

- 📍 CLI/ACP по-прежнему без usage RPC (`agent status/about`, ACP `account/*` → method not found).
- ✅ Рабочий источник (probe `983ac822`): ConnectRPC `GetCurrentPeriodUsage` + CLI `auth.dpapi`. Cookies / Team Admin / TUI `/usage` не используем.
- ✅ Реализация — см. блок «Cursor + Codex: реальные лимиты в пульте» выше.

### Codex: динамические лимиты в пульте

- ✅ `CodexRateLimits`: фон 60 с, coalesce, `updated_at` / `stale`, last-known при ошибке; старт через `refresh_codex_rate_limits`.
- ✅ UI объединён с Cursor в секции «Лимиты» (см. блок выше).

### Автовозврат: восстановление файла relay

- По задаче `3ee869d8` обнаружен `discovery_missing` при живом listener. Старый код позволял конкурирующему relay писать в тот же файл, а проверка ключа при закрытии и удаление были отдельными операциями. Для данного инцидента источник удаления не установлен.
- Relay удерживает блокировку по каталогу файла обнаружения и публикует PID и ID экземпляра. Владелец с живым потоком атомарно восстанавливает отсутствующий файл и сохраняет существующие попытки и очередь. Чужой файл при восстановлении не заменяется. Пульт объясняет недоступность relay, журнал отмечает потерю и восстановление.
- Для `3ee869d8` и `86d541a5` сохранены отдельные подтверждения владельца. При запуске обновлённый Bridge архивирует эти два результата как `manually_delivered` до публикации relay. Временная копия рабочей очереди подтвердила сохранение остальных записей, текста и `sent_digests`. Рабочий процесс не перезапускался.
- Проверка: 77 профильных Python-тестов и 45 тестов TransferMini прошли. Прежний сбой `test_existing_desktop_owner_revokes_offer_before_send[rebind]` воспроизведён до этого изменения. Сборка `desktop_ui` и проверка изоляции CSS прошли. Проверено сохранение лимитов, включая 0.

### Настраиваемый лимит исполнения CursorCLI, ACP и Codex

- Ранее ACP по умолчанию останавливался через 1800 с активного времени. Codex использовал 600 с по умолчанию. Прямой CursorCLI прерывал задачу через 120 с тишины, Codex — при такой тишине до начала вывода.
- В «Настройки → Автоматизация» доступны «Без ограничения» и свой лимит в секундах. Для CursorCLI настройка общая на оба транспорта, для Codex сохраняется по исполнителю. Значение 0 — по умолчанию для новых настроек. Существующие сохранённые значения продолжают действовать. Очередь фиксирует лимит при приёме задачи.
- Тишина в stdout больше не останавливает исполнитель. STOP, проверка выхода процесса и сохранение неопределённого исхода действуют. Инициализация ACP, транспорт, квитанции доставки и бюджет отдельного `project_loop` сохраняют свои сроки.
- Проверка без живых заданий: ранняя тишина Codex на виртуальном интервале 1900 с, лимит CursorCLI, STOP и выход ACP, сохранение настроек после пересоздания реестра, 44 теста TransferMini, TypeScript и сборка в отдельную папку.
- Профильный прогон Python: 98 прошли. Прежние 4 сбоя воспроизведены на чистом `33379e0` (выбор транспорта ACP, два сценария маршрутизации CursorCLI и отзыв разрешения отправки при перепривязке).

### TransferMini: повторный вызов вкладки после скрытия

- В рабочем журнале один PID записал `mouse_leave_autohide` и `hidden`. Журнал не содержит результата последующей попытки показа вкладки.
- Воспроизведено в тестах оконного таймера. `WindowBehavior` выставлял `tab=True` перед показом и продолжал считать HWND видимым после ошибки показа, скрытия или сворачивания. Если Windows сворачивала раскрытую панель, логическое состояние оставалось `panel` и таймер не доходил до проверки края.
- Таймер сверяет фактическую видимость и сворачивание HWND. Скрытая вкладка снова доступна у края. Скрытая или свёрнутая панель возвращается в режим вызова от края с сохранением позиции дока. Перед этим повторно проверяются ревизия и видимость. Показ вкладки по-прежнему использует `SWP_NOACTIVATE` и `SW_SHOWNOACTIVATE`.
- Офлайн: 100 оконных тестов, 44 теста TransferMini и 18 смежных тестов автовозврата прошли. Тест `test_existing_desktop_owner_revokes_offer_before_send[rebind]` падает и на чистом `ade7d49`. Рабочий Bridge не перезапускался, живой сценарий смены фокуса в игре не проверялся.

### CursorCLI: разрешения через штатный unrestricted

- 🎯 Цель: автономная Agent-разработка без ручных подтверждений штатных операций; Bridge не дублирует политику исполнителя.
- ✅ Живой ACP-probe с профилем `approvalMode: unrestricted` (как `isolated_acp_model`): `permission_count=0`, read/edit/`pytest`/commit/push в bare remote без ручных ответов Bridge. Глобальный `~/.cursor/cli-config.json` переведён на `unrestricted` (резерв: `work/_cli_config_backup_20261208`).
- ✅ Удалены Bridge PowerShell AST policy (`cursor_cli_policy.py`, `cursor_cli_powershell_ast.ps1`), owner-брокер разрешений, UI/звук подтверждений и связанные тесты. Остаток ACP: Ask → reject; Agent → `allow_once` на редкие residual-запросы; STOP/сессия/anti-replay/маршрутизация сохранены.
- 📖 Правило в AGENTS.md: Bridge не копирует функции исполнителей; предпочитать штатные механизмы; перед усложнением проверять удаление.
- 🧪 Офлайн: `test_cursor_acp_development` + `test_multi_agent` + `test_gpt_agent_commands` → 37 PASS; TransferMini 44 PASS. Живой `work/_acp_autonomy_accept.py`: read/edit/pytest/commit/push, `permission_count=0`, STOP → `CursorCLI остановлен`.

### Синхронизация накопленного WIP с GitHub

- 🎯 Цель: выложить локальный код рабочей ветки `cursor/autonomous-project-loop-f69a`, чтобы GPT мог читать его через GitHub. Merge в master не делался.
- 📁 Слои коммитов: (1) CursorCLI PowerShell AST permission policy; (2) Codex exit diagnostics + stopped-queue; (3) GPT return / rebind / ProseMirror model; (4) UI click-activation + scroll; (5) AGENTS.md / plan backlog / probe tools.
- 🧪 Offline: policy+ACP 99 PASS; codex/multi-agent 52 PASS; return/bind/window 124 PASS; JS `test_extension_return` / `test_native_reliability` / `test_rebind_document` PASS. Секретов в diff не найдено.
- 👤 Для применения в живом Bridge: штатный перезапуск + перезагрузка расширения. Живые LLM/Send в этой ревизии не запускались.

### ACP: пустая сессия не переживает выход процесса

- 🐛 Симптом: `create_agent … session=new` возвращал ID, первое задание → `execution_status=unavailable`, `Session not found`. Пример SubRipper: session `00001004-0000-4000-8000-000000001004`, task `217ce56a-9846-4e33-9c9a-48914acb86f9`.
- 📍 Первопричина (живая ACP): пустой `session/new` без хода **не** сохраняется в постоянном хранилище после `close`/kill процесса. Seeded Ask-промпт до close → `session/load` в новом процессе OK; stale SubRipper ID: `files=[]`, load fail.
- ✅ Фикс: `ACP_SESSION_SEED_PROMPT` + Ask seed в `create_cursor_cli_acp_session` до bind/close; `clear_acp_session` / `clear_cursor_acp_session`; `update_agent session=new` с `replace=True` (восстановление без удаления alias). Авто-`session/new` на каждый task не добавлялся; ошибки load не скрываются.
- 🧪 Офлайн: `test_acp_session_persist`, `test_gpt_agent_commands` (seed before bind + replace stale). Смежные `test_multi_agent` / `test_cursor_acp_development` / `test_cursor_cli_agents` — 57 PASS. Живой probe `work/_acp_seed_persist_probe.py`: seed → close → load ok → второй ход ok; stale SubRipper load fail.
- 👤 Действия: штатный перезапуск Bridge; для SubRipper — `bridge: update_agent SubRipper session=new` (seed LLM один раз), затем первое и второе задание в той же сессии.

### Регрессия захвата `bridge: list_agents` после 5558412

- 🐛 Симптом: расширение видело стриминг/текст, итог `marker_missing` / «Нет оформленной команды Bridge», захват 0.
- 📍 Причина: Python `command_format.py` после 5558412 принимает управляющую однострочную `bridge: …` без `target:` (в т.ч. `@bridge`/`CURSOR_TASK`). JS `core.js` для `@bridge` по-прежнему требовал `target:` → `addressedBody` = null.
- ✅ Синхронизация: в `payload()` JS то же правило, что в Python. Общие кейсы в `command_cases.json`; DOM-регрессия параграфов GPT `@bridge` / `bridge: list_agents` / `@endbridge`; интеграция native return `list_agents` без LLM + защита от повтора `response_id`.
- 🧪 `test_handoff_command_format` PASS; `test_extension.cjs` PASS; `test_control_list_agents_capture` PASS (native return без LLM + anti-replay). Коммит `c8d2289`. Живой ChatGPT: перезагрузить расширение и повторить **новый** блок — старый ответ уже в baseline/seen.

### Управление исполнителями из ChatGPT + Cursor IDE CDP

- 🐛 Пустой список Cursor-чатов в «Добавить исполнителя → Cursor IDE»: живой Cursor `3.33.23` из LocalAppData запущен **без** `--remote-debugging-port`; `:9226` закрыт. `diagnose_cursor` → `desktop_cdp_unsupported` (action=null). Список IDE-чатов идёт только через Desktop CDP (`list_automatic_cursor_chats` → `refresh_list`); без CDP строк нет. IDE DOM-чаты ≠ CLI/ACP каталог. Cursor в этом задании не перезапускался.
- ✅ В форме Cursor IDE при пустом списке показывается причина из `cursor_recovery` и указание на CursorCLI; кнопка «Восстановить подключения» только при `offer_start` / `offer_restart`.
- ✅ GPT-команды управления (Bridge без LLM): `list_agents`, `list_projects`, `list_models`, `list_sessions`, `create_agent`, `update_agent`, `select_agent` + legacy `catalog/sessions/models/create/select`. Ответ через автовозврат `BRIDGE_AGENT_CONTROL`. CursorCLI по умолчанию Agent+Auto; `session=new` создаёт ACP **со seed-промптом** (иначе ID теряется после exit). Занятого агента не меняет. Синтаксис: [docs/parts/13-multi-agent-routing.md](docs/parts/13-multi-agent-routing.md).
- 🧪 Офлайн: `test_gpt_agent_commands` (parse/execute/create ACP mock/busy refuse/@bridge control), UI TransferMini (пустой IDE + note), handoff control regressions. Живой create_agent / задание LLM не запускались до фикса ACP seed (см. блок выше).

### CursorCLI · режим и модель по умолчанию

- Без сохранённых настроек используется Agent / Auto. Выбранные режим и модель сохраняются для alias и работают при ручной и автоматической отправке. Явное `mode: ask` переопределяет режим. При смене каталога явный `model:` сохраняет приоритет.
- Agent возобновляет подтверждённый ACP ID привязанного проекта. Для прежнего CursorCLI используется последняя завершённая ACP-сессия этой привязки. Без подходящей сессии Bridge сообщает причину. Создание новой сессии для Agent доступно только отдельным ручным действием.
- Проверка снимка коммита: 84 теста Python, 44 теста интерфейса и production-сборка. Проверены захват GPT без mode, ручной Ask, сохранение настроек и отказ при ошибке восстановления ACP. Использовался тестовый ACP без запуска Cursor.

### Проверка автономности в рабочем Bridge

- E2E `f5ca27d4` через Portfolio / CursorCLI с `deepseek-v41-flash-1017[reasoning_effort=high]`: один запрос ACP, автоматический `allow_once`, ручных подтверждений и отказов 0. Журнал подтвердил загруженную политику `powershell-ast-1-497e0d047883`.
- Результат доставлен через `native` за 2,339 с от постановки в очередь до `return_ack`. Один Send, квитанция `extension_receipt`, новый пользовательский ход подтверждён как `matched_task_id`. В диагностике попытки ошибок DOM и отклонённых квитанций нет.
- Сверка inbox, Return Queue и квитанций по четырём E2E: Codex `163f1af1` и `34d80cfb`, CursorCLI `c88b7bb0` и `f5ca27d4`. У каждой задачи одна запись захвата, один элемент очереди и уникальный ID квитанции. Дублей и зависших доставок в этой выборке нет. Задержки от очереди до подтверждения составили 6,558 / 5,855 / 4,648 / 2,339 с соответственно.

### CursorCLI: подсказка для Agent и диагностика захвата

- В `session/prompt` Agent перед началом задания передаётся памятка о нативном чтении файлов и простых командах PowerShell. Предпочтительны отдельные вызовы или последовательность независимо проверяемых команд. Подстановки и условные блоки по-прежнему требуют допуска. Режим Ask, идентичность задания и политика разрешений сохранены.
- При `marker_incomplete` журнал расширения хранит ID реплики, цепочки тегов рядом с найденным маркером и признаки текста до и после него в граничных текстовых узлах. Если маркер не найден в проверяемом хвосте, записывается только цепочка тегов хвоста. Сохраняются до 12 диагностических записей в рамках сеанса браузера. Парсер команд сохранён.
- Живой DeepSeek через штатный маршрут Bridge → ACP в отдельном временном проекте подтвердил рабочую папку, контрольный файл и ветку Git. Два запроса одобрены автоматически, ручных подтверждений не было. Прошли 160 тестов Python и четыре набора JS. Для применения перезапустить Bridge, перезагрузить расширение и обновить наблюдаемую вкладку.

### CursorCLI: чтение рабочей папки и вывод текста

- `Get-Location` без параметров разрешается для проверенной рабочей папки. `Write-Output` с пунктуацией допускается по AST для статических строк в кавычках. Для составной команды проверяется каждая операция. Динамические аргументы, скриптовые блоки, продолжения строк через обратную кавычку, запись через перенаправление и выход за рабочую папку сохраняют ручной допуск.
- В задаче Portfolio `c88b7bb0` политика `powershell-ast-1-493deb0cba57` отправила один составной запрос на ручное подтверждение. Журнал сохранил два `dynamic_argument` и один `unsupported_statement`, без текста команды. В изолированной сессии DeepSeek штатный ACP передал точную команду чтения, Bridge ответил `allow_once`, и агент увидел контрольный файл.
- E2E №3 завершился `sent / extension_receipt`. Финальный маркер в исходном отчёте и в payload записан как код Markdown. Строки с голым `BRIDGE_RETURN_TEST_03_OK` в payload нет. Это объясняет несовпадение при строгой проверке строки. Разбор `@endbridge` и транспорт не менялись.
- Финальный прогон: 118 тестов политики, обмена ACP и формата команд прошли. Для применения политики нужен штатный перезапуск backend Bridge.

### Автовозврат: изоляция неоднозначного текста

- `message_content_ambiguous` или `message_content_missing` теперь относится к одной реплике. При доказанных ID, роли и нативном состоянии реплик посторонний текст больше не блокирует первый `return_poll`. Смена чата, дубли ID, генерация и неподтверждённый или занятый редактор по-прежнему блокируют соответствующий этап. В журнал задачи попадают ID, роль и причина изоляции последней такой реплики без её текста.
- Квитанция требует нового однозначного пользовательского сообщения после Send. История до клика сверяется по ID, доступным текстам и хотя бы одной читаемой пользовательской реплике, если пользовательский префикс непуст. Неоднозначный текст самой квитанции оставляет попытку неподтверждённой с причиной в журнале.
- Полный блок результата с тем же уникальным `task_id` в ранее опубликованной реплике пользователя удерживает автоповтор с `manual_delivery_unconfirmed`. Bridge сохраняет ID реплики и отказ, оставляет запись вне готовой очереди и не пишет квитанцию или digest доставки. Безопасное ручное закрытие требует сверки владельцем закреплённого чата, ID реплики и задачи с последующей архивацией без повтора. Отдельное действие подтверждения в интерфейс не добавлено.
- Проверка: 111 профильных тестов Python и четыре JS-набора прошли. На стенде воспроизведены блокировка до первого опроса, неоднозначная квитанция и ручная публикация до попытки и во время выдачи допуска. Применение: штатно перезапустить Bridge для записи новых диагностических событий, перезагрузить расширение и обновить наблюдаемую вкладку.
- Живой E2E после согласования: перезагрузить расширение, обновить закреплённую вкладку и использовать отдельный тестовый чат. На новой безвредной задаче отследить `native → poll_started → offer_received → click → extension_receipt`, сравнить время готовности и первого опроса, проверить один новый пользовательский ID. Для второго результата заранее занять редактор тестовым черновиком и дождаться `draft_or_composition`. Заменить черновик полным блоком за одну вставку и отправить вручную. После ответа GPT проверить `manual_delivery_unconfirmed`, отсутствие клика Bridge и сохранение удержания после обновления вкладки. Если неоднозначный DOM естественно не возникнет, его проверка остаётся стендовой.

### Захват команд из ChatGPT

- В живом M3 журнал расширения показал стриминг в 01:15:31, `message_content_ambiguous` в 01:15:39 и `no_streaming_seen` в 01:18:35. При чтении DOM после сбоя у трёх смонтированных ответов было по одному верхнему контейнеру основного текста. Точное состояние контейнеров в момент отказа не сохранилось.
- На DOM с двумя контейнерами одной реплики воспроизвели отказ всего снимка. Наблюдатель сохраняет однозначно подтверждённые ID и нативные состояния при неоднозначном или отсутствующем тексте отдельной реплики. Сомнительная реплика не захватывается, соседние продолжают наблюдаться. Для захвата прежние требования к стримингу, завершению и стабильному тексту сохранены.
- Регрессия проверяет неоднозначный baseline, пропуск старой реплики, захват соседней новой команды, отложенный захват после разрешения неоднозначности и запрет дублей и повторяющихся DOM ID. Для применения перезагрузить расширение и обновить наблюдаемую вкладку. Живую тестовую команду не отправляли.

### Независимые исполнители CursorCLI

- «Агенты» → «Добавить исполнителя» → CursorCLI. Сохраните уникальный alias, рабочую папку, модель ACP и режим Ask или Agent. Cursor IDE остаётся отдельным вариантом с выбором чата. Нового исполнителя можно указать как `target: Portfolio` или выбрать в ручной отправке.
- Установленный CursorCLI теряет пустой `session/new` после выхода процесса. Bridge при явном создании ACP (`create_agent`/`update_agent session=new` или ручное создание) шлёт Ask seed, затем закрепляет ID и закрывает процесс. Дальше Agent возобновляет только этот ID в исходной папке. При отказе загрузки выдаётся ошибка без автозамены. Прежняя запись CursorCLI для Search_JF и её каталог по-прежнему читаются в прежнем формате.
- Ask использует режим чтения ACP и отклоняет запросы разрешений. Agent использует действующую политику разрешений. Адресный STOP действует на очередь выбранного alias. `bridge: catalog` показывает отдельные адресаты.
- Профильный прогон Python прошёл 90 проверок, включая раздельные папки, модели, сессии, очереди, STOP и отказ при недоступном ID без автоматического создания замены. Регистрация проверена в тесте формы. Для применения нужен штатный перезапуск Bridge. Новые задачи в рабочем CursorCLI не запускались.

### Автовозврат: событийное уведомление

- 03.12, диагностика пропавшего relay. Процесс Bridge оставался виден, но его TCP listener и `return-endpoint.json` отсутствовали. Старые журналы не сохранили причину и время остановки. Штатное закрытие удаляет только файл со своим ключом. Сам выход обслуживающего потока файл не удаляет. До диагностики Bridge проверял наличие объекта контекста, а не состояние потока или файла, поэтому повреждение активного экземпляра не вызывало повторного запуска.
- В `desktop_events.jsonl` добавлены события `relay_lifecycle` с PID и идентификатором запуска. Они отмечают запуск, исключения обработчика и потока, ожидаемость выхода, потерю или замену файла и итог очистки. Протокол сообщений и восстановление не менялись.
- Два вручную доставленных результата `2e8a5806` и `c5c8254d` под штатной блокировкой переведены в `archived / manually_delivered`. Текст и история сохранены. Сверка с резервной копией подтвердила, что остальные 92 записи и дедупликация не изменены. Bridge оставлен закрытым.
- Расширение **0.1.12** подписывается через `connectNative` на очередь подтверждённого документа. После записи результата Bridge будит подписчика. Сигнал содержит идентификатор очереди и время, текст появляется только в штатном `return_poll`. При разрыве подписка восстанавливается с ограниченной задержкой, ближайший ожидающий результат читается повторно. Дубли сигналов не дублируют Send. Минутный alarm остаётся резервом и создаётся только при отсутствии.
- Если composer занят, доступ проверяется при освобождении поля или изменении DOM. STOP, точный черновик ProseMirror, lease и одноразовый допуск Send действуют по прежним правилам. Фокус не меняется.
- Копирование диагностики включает ограниченный журнал `return_probes`. Для каждой пробы сохраняются триггер, видимость и причина, времена уведомления Bridge, получения worker и документом, начала опроса и результата. Сохраняются также существующие отметки вставки, допуска, клика и квитанции. При разрыве документ удерживает последние 16 непринятых проб до следующего тика, журнал задачи хранит до 32 проб.
- Изолированный Chrome 158 с подменённым relay подтвердил один Send в активной и фоновой вкладках. От сигнала до квитанции на стенде прошло 295 и 817 мс. Фоновая вкладка дождалась освобождения черновика без фокуса. JS-регрессии отдельно проверили разрыв порта, дубли, STOP и перепривязку. Профильный прогон Python прошёл 87 тестов с локальным relay и реальным процессом Native Messaging. Цель 3–10 с в рабочем чате пока не измерялась.
- Применение: штатно перезапустить Bridge для загрузки backend, перезагрузить расширение и обновить наблюдаемую вкладку. Живую отправку проводить отдельной новой задачей после согласования.

### Codex CLI: выпуск процесса после завершения хода

- Повторный случай `7069dfa3` (inbox №169) и предыдущий `78e4c225` (№156) в одной сессии. В журнале Codex есть `task_complete` в 23:51:01,502 и 18:24:10,947 соответственно (02.12, UTC+5). Сохранённые ответы совпадают с итоговым текстом хода. Bridge записал `uncertain` через 6,868 и 6,681 с. Оба PID уже отсутствуют. Исторический EOF, момент выхода процесса и exit code установить не удалось.
- В новых локальных отчётах Codex поле `codex_exit_diagnostics` хранит PID, полученное терминальное событие, признак итогового ответа, реально прочитанный EOF, первое наблюдение завершения процесса, exit code и начало процедуры остановки. Времена в мс от начала запроса. Для отсутствующих событий метки не записываются. Поведение STOP и дедупликация прежние. Лимит cleanup оставлен 5 с.
- №504 (19.12): `turn.completed` и ответ `BRIDGE_M05C_CODEX_OK` подтверждены, процесс PID 5188 позже вышел с кодом 0, но 5 с grace смешал cleanup с исходом хода и Bridge записал `uncertain` без автовозврата. stdout активности `phase` не содержал; журнал сессии хранит `phase: final_answer`. Минимальный фикс на диске: подтверждённые terminal + итоговый ответ можно сохранить и доставить независимо от задержки cleanup; выход процесса остаётся отдельным сторожем следующего запуска. №504 не перезапускался.
- Проверка 03.12 после очередного штатного запуска: native-host PID 22424 удерживает и обновляет long-poll соединения к relay Bridge PID 25664. В журнале есть запуск 02.12 в 23:46:50, однако последняя сохранённая квитанция датирована 23:25:09 и не подтверждает доставку уведомлений после того запуска. Новую отправку не запускали.
- Проверка установленного CLI `0.171.0-alpha.13.2` в отдельной папке и свежей тестовой сессии. Один новый ход и два `resume`, до 30 секунд ожидания после терминального события. Времена от запуска для `turn.completed` / EOF stdout / выхода процесса в секундах: **7,2034 / 9,4777 / 9,4912**, **7,1729 / 9,4324 / 9,4484**, **7,8482 / 10,0202 / 10,0402**. Все три exit code равны 0. Исходная задача `78e4c225` не запускалась.
- Выход занял 2,1920–2,2878 с после конца хода. Штатный выход позже действующего лимита не воспроизвёлся, поэтому лимит Bridge оставлен **5 с**. Исторический сбой не объяснён этим экспериментом.
- Прошли 29 профильных тестов. Регрессии проверяют немедленный возврат после быстрого выхода, задержанный выход в пределах допуска, поздний выход за пределами допуска и зависание. Сохранены ответ, запрет повтора и отдельная фиксация неподтверждённого PID. Рабочий Bridge не перезапускался.

### Подключение GPT-чата по актуальному URL документа

- После перехода M3 → M4 внутри одной вкладки Chrome может передать прежний `sender.url` при том же `documentId`. Worker сверяет URL через `webNavigation.getFrame` для вкладки, главного фрейма и конкретного активного документа. Изолированный Chrome подтвердил, что этот API выдаёт URL M4 сразу после `pushState`.
- При явной перепривязке список вкладок определяет только выбранную вкладку. Pin берётся из актуального главного документа и повторно проверяется после ответа native-host по тому же `documentId`. Возврат тоже сверяет URL этого документа. Регрессия покрывает одновременное отставание `sender.url` и снимка URL вкладки.
- Кнопка подтверждает смену только после `hello` и получения lease. Пока popup ждёт ответа, очередь worker обрабатывает `hello` и STOP. Смена чата отзывает старую привязку. Повторный выбор того же чата сохраняет `binding_id` и получает новый lease. Сообщения и результаты проверяются по своей привязке. Backend читает конфигурацию при опросе, перезапуск Bridge для переключений не нужен.
- Для применения перезагрузить расширение и обновить открытые вкладки ChatGPT. Рабочие чаты и историю во время проверки не меняли. Механизм автовозврата ProseMirror не редактировали.
- Прошли четыре набора JS и 57 профильных тестов Python. Проверены M3 → M4 → M3 в одной вкладке, смена вкладки, STOP, повторное подключение, отказ без lease и недопуск старых сообщений и результатов. Живую перепривязку рабочего чата после изменения не запускали.

### Автовозврат: проверка исходного текста ProseMirror

- В живом M3 основной composer имеет модель `pmViewDesc.node` в контексте страницы. Текущая вставка Bridge на пустом тестовом черновике сохранила все 141 символ, включая два URL, пустые строки, табуляцию и пробелы. `innerText` разошёлся. Тестовый черновик очищен после сверки, Send не вызывался.
- Расширение читает текст модели синхронно из того же редактора. Основной и изолированный скрипты привязаны к одному документу, когда Chrome возвращает его ID. Перед отправкой выполняется точное сравнение с payload. Если модель недоступна, вставка и Send не начинаются. При потере модели после вставки Send не выдаётся или не вызывается. `innerText` остаётся только в диагностике layout для ProseMirror. Для textarea используется `value`.
- Локальный Chromium подтвердил синхронное чтение из изолированного мира на фоновой вкладке без фокуса. Вставка, привязка чата, STOP, учёт ручного ввода, одноразовый допуск и подтверждение доставки не изменялись. Рабочее расширение нужно перезагрузить и обновить наблюдаемую вкладку. Живую отправку после изменения не проверяли.

### Автовозврат: чтение Markdown-ссылки из черновика

- У `113f7874` и `895a7778` сверка SHA-256 подтвердила одно отличие прочитанного текста: LF между `](` и `https://`. Для `113f7874` дополнительно записан `editor_node_unavailable`. HTML старых попыток отсутствует. В локальном Chromium воспроизведены и этот отказ на обёртке `display: contents`, и лишний LF от `innerText` при неизменном тексте узлов.
- Проверка Markdown читает исходные текстовые узлы и учитывает настоящие переносы. Видимый `span` с `display: contents` может не иметь собственного прямоугольника. Визуальный перенос принимается только перед проверенным URL при полном совпадении исходного текста. Адрес ссылки проверяется и при дословном совпадении `innerText`. Скрытые или вложенные редакторы, изменённый URL и реальные переносы в черновике не проходят.
- Набор регрессий расширения и локальная проверка Chromium не затрагивают рабочий ChatGPT. Старые результаты не переотправлялись. Для загрузки изменения достаточно перезагрузить расширение и обновить наблюдаемую вкладку.

### Автовозврат: допуск без привязки к прокрутке

- Живой журнал `e0dd6309` показал `return_commit`, отказ `send_user_scroll` без клика и очистку собственного черновика. Перед отказом поле выросло с 52 до 257 px, позиция прокрутки сместилась примерно на 205 px, а зазор до конца ленты остался около нуля.
- Позиция прокрутки, размер поля и окна, расстояние до последнего хода, фокус и видимость вкладки остаются в диагностике. Изменение видимого окна истории до клика не блокирует Send. Для квитанции берётся снимок непосредственно перед кликом. ID пользовательских ходов, известных до вставки, также исключены из кандидатов.
- Проверка закреплённого документа, точный черновик, пустое поле до вставки, завершённая генерация, STOP, разрешение на автовозврат и подтверждение по `task_id` сохранены. Если генерация или пользовательский ввод начались до допуска к Send, результат возвращается в ожидание. Перед этим Bridge проверяет очистку собственного текста либо оставляет пользовательский ввод на месте. После допуска повторная отправка запрещена.
- Задание `e0dd6309` служило только источником живой диагностики. Старый результат не переотправлялся. Для применения нужно штатно перезапустить Bridge и перезагрузить расширение с обновлением вкладки.
- Офлайн прошли 56 профильных Python-тестов и набор JavaScript для DOM и транспорта. Проверены короткий и длинный ответы, Markdown, фоновая вкладка, рост поля, автопрокрутка, фокус пустого поля, ввод и генерация до допуска, STOP и отсутствие повторного Send.

### Автовозврат: диагностика Markdown-ссылки и квитанции

- Для следующего сбоя включены локальные метки `payload`, `insert_view_before/after`, `preflight_first/last`, `send_view` и `receipt_view`. Строка задачи в копируемых технических логах содержит `task_id`, сборку и время этапов. Метки внутри попытки имеют общий `attempt_started_ms`. Снимки содержат фокус, видимость, состояние поля, счётчики наблюдавшихся мутаций, а для собственного черновика — длину и SHA-256. Счётчик истории хранит только число изменений DOM.
- `composer_mismatch`, `composer_layout_difference` и `receipt_mismatch` сохраняют позицию и длину замены, до 24 изменённых кодовых точек с каждой стороны и до 16 структурных записей о соседних DOM-узлах. Индексы diff записаны в кодовых точках, длины снимков — в единицах UTF-16. Положение узлов относительно отображённого текста приблизительное. Точный диапазон обрезанного diff остаётся в длинах, флаг обрезки выделен отдельно. Логи не содержат полного текста, HTML, атрибутов или текста старых ходов. Для несопоставимой квитанции остаётся только причина отказа. Нужны данные следующей естественной попытки после перезапуска Bridge и перезагрузки расширения с обновлением вкладки.
- `61b8707c`: после Send новый пользовательский ход `1848e683` появился через 2,630 с. В фоновой вкладке расширение записало `user_turn_text_mismatch`. Итоговый ACK не дошёл до очереди, которая по истечении срока записала `uncertain / extension_receipt_missing`. Пользователь подтвердил получение. Доставленный DOM-текст в журнале отсутствует.
- Расширение умеет подтвердить новый пользовательский ход по полному конверту результата с точным `task_id`, если меняется отображение тела. Проверка черновика перед Send остаётся самостоятельной. Занятое поле до вставки оставляет результат ожидающим, а освобождение резерва отзывает старый grant. После выдачи допуска к Send по-прежнему действует запрет повторной отправки. Проверка пока офлайн. Для применения нужны штатный перезапуск Bridge и перезагрузка расширения с обновлением вкладки. Запись `61b8707c` не переотправлять.
- Офлайн прошли 88 профильных тестов Python по очереди, протоколу, ACP и сквозной доставке, а также набор JavaScript для DOM, STOP, смены документа и защиты от повторной отправки.
- `895a7778` на расширении с хешем `3a36b6d0…`: первый poll через 33,674 с, вставка через 34,132 с, отказ через 35,740 с от создания результата. SHA-256 подтверждает ровно один лишний LF между `](` и `https://`. Разрешения на Send и клика не было. Журнал исходной попытки не сохранил форму DOM, поэтому реальный перенос и перенос от отображения ссылки по старой записи неразличимы.
- `f7c80152`: первый poll через 106,636 с, клик через 112,631 с, первый новый пользовательский ID через 3,566 с после клика при пустом редакторе. Последняя проверка видела уже другой ID и `user_prefix_changed`. Первый отказ по квитанции не сохранился. Итог этой попытки `uncertain`; повтор запрещён.
- Новая диагностика сохраняет причину первой проверки нового ID и различает изменение ID и извлечённого текста в старых ходах. Для черновика сохраняется точная причина отказа проверки DOM. Текст черновика и сообщений в метки не добавляется. Сравнение текста, проверка префикса, защита ручного черновика и запрет повтора сохранены.
- Ручная приёмка. Штатно перезапустить Bridge, перезагрузить расширение в `chrome://extensions` и обновить наблюдаемую тестовую вкладку. Убедиться, что composer пуст и обе автоматизации включены. В тестовой вкладке один раз запросить от Codex только новый отчёт со строками `BRIDGE_RETURN_DOM_67C9E2`, пустой строкой и `[Тестовая ссылка](https://example.com/bridge-return-67C9E2)`, без инструментов и правки файлов. Не вводить текст и не нажимать Send за Bridge. Успех — один новый пользовательский ход с маркером и `sent / extension_receipt` только у новой задачи. При отказе сохранить `composer_mismatch.snapshot_reason` либо `receipt_user_turn` и `receipt_rejection`. Старые результаты не трогать.
- Живая проверка установленного Cursor CLI `2026.11.22-e9042b2` в отдельной доверенной папке. Оба встроенных вызова Read получили `Permission denied` при `allow: Read(allowed.txt)` и `deny: Read(denied.txt)`. После добавления Git-корня и точных абсолютных правил результат тот же. Практическое применение проектного allow в этой конфигурации не подтверждено; рабочие профили не менялись.

### Разрешения CursorCLI ACP

- В задаче Portfolio `e16b29db-2f6d-496f-887c-a32739dbaa69` два запроса заняли 43,171 с ожидания. Из журнала ACP восстановлены пакеты `git log/diff` с `2>$null` и резервной веткой `if (-not $?)`, `gh repo view` / `gh api` с `2>&1`, а также `git branch` / `git rev-parse` / `git log` с `2>&1`. Прежний строковый разбор отклонял перенаправления до проверки безопасных операций.
- Bridge проверяет синтаксическое дерево PowerShell локальным парсером без профиля и без исполнения текста. Разрешены слияние stderr со stdout, отбрасывание stderr через `$null` и простой резервный блок `if (-not $?)`, когда все его команды проходят общую политику. Запись вывода в файл, подстановки, произвольные блоки и опасные операции требуют подтверждения. `desktop_events.jsonl` сохраняет `cursor_cli_permission_policy` с ID задачи, версией загруженного кода и причинами по номерам операций. Командная строка и её аргументы в это событие не копируются.
- Директивы, способные инициировать разрешение модулей при разборе, отсекаются до вызова парсера. Сам помощник использует только системный путь модулей Windows PowerShell.
- Финальная живая задача `f2174fd3-ae3e-472b-9677-608b95b2cbfa` прошла через штатную очередь Bridge → Portfolio → DeepSeek (`deepseek-v41-flash-1017[reasoning_effort=high]`) в отдельном состоянии Bridge. Версия `powershell-ast-1-493deb0cba57` автоматически разрешила все три запроса ACP, включая точные пакеты `e16b29db`. Ручных подтверждений не было. Bridge сохранил итог аудита, Git-статус Portfolio сохранился. Ошибка `git rev-parse --verify main` подтверждает отсутствие локальной ветки. Прошли 118 целевых тестов. Для применения в запущенном Bridge требуется штатный перезапуск.

- В задаче Portfolio `b20b1109-7ab7-4b97-b4db-a13c539eebc5` три запроса разрешения заняли 94,5 с из 121,2 с. Изолированный DeepSeek на CursorCLI `2026.11.22-e9042b2` подтвердил, что `git status -sb`, `gh repo view` и цепочка `git status; git log` запрашиваются через ACP как `execute`. Прежний классификатор не распознавал такие операции.
- Общая политика Agent для всех alias проверяет каждый сегмент PowerShell, допустимые параметры чтения Git и GitHub CLI, пути и настройки Git, способные запустить внешние программы. Нативное чтение и редактирование в пределах рабочей папки получают разовое согласование через брокер. Смешанные цепочки с неизвестной операцией, удалением или публикацией требуют подтверждения целиком. Встроенная проверка локальных Markdown-ссылок выполняется отдельным скриптом Bridge в изолированном Python. Тесты, исполняющие код проекта, остаются на ручном согласовании.
- Проверка обновлённого ACP-брокера: 90 целевых тестов прошли. Свежая задача DeepSeek `deepseek-v41-flash-1017[reasoning_effort=high]` из фактической копии Portfolio на `portfolio-showcase-draft` прочитала README, выполнила Git status/log/diff, получила публичные метаданные GitHub и проверила локальные ссылки в двух Markdown-файлах. Четыре ACP-запроса разрешены автоматически, ноль запросов владельцу, Git-статус Portfolio сохранился. Проверка проведена отдельным процессом. Для применения в запущенном Bridge требуется обычный перезапуск.
- Отдельная живая проба во временной папке подтвердила чтение и изменение `proof.txt` нативными инструментами DeepSeek. Файл изменился с `STATUS=before` на `STATUS=after` без Shell. Для этой операции CursorCLI не отправил запрос разрешения в ACP.

- Изолированный A/B с DeepSeek на CursorCLI `2026.11.22-e9042b2`: штатный Read существующего файла вернул `Permission denied` при `fs=false/false` и `fs=true/true`. В обеих сессиях Cursor выполнил вызов Read без файлового RPC к клиенту и без `session/request_permission`. Переключение capabilities не устраняет отказ в этой конфигурации. Bridge оставляет декларации и правила ACP без изменений.
- В Agent Bridge автоматически выбирает `allow_once` для проверенных вызовов `Get-ChildItem`, `Get-Item`, `Select-Object`, `Format-Table` и `Write-Output`. Поддерживаются пайплайны и последовательности из этих вызовов. Пути разрешаются внутри выбранной рабочей папки. Подстановки, скриптовые блоки, перенаправления, другие провайдеры и неизвестные поля запуска не получают автоматического разрешения. Финальный допуск по-прежнему проверяет STOP, сессию и привязку.
- Для постоянных правил разработки Cursor CLI документирует проектный файл `<проект>/.cursor/cli.json` с `permissions.allow` и `permissions.deny`. Владелец может определить точечные правила, например `Read(src/**)` и `Write(src/**/*.py)`, отдельно для доверенного проекта. Bridge не создаёт такой файл и не отвечает `allow_always`: остальные запросы ACP продолжают использовать разовое согласование. [Документация Cursor CLI](https://cursor.com/docs/cli/reference/permissions).
- Прошла 111 профильная проверка, включая обмен ACP через отдельный тестовый процесс, смешанные и опасные команды, STOP, повторное открытие inbox после отмены и Windows-хранилище ACP. Рабочий Bridge перезапущен ярлыком с выключенной автоотправкой. Тестовые задания в рабочий Cursor не отправлялись.

#### Минимальный профиль разработки CursorCLI

Файл `<проект>/.cursor/cli.json` для доверенного репозитория в режиме `allowlist`. Для чтения, поиска и правки исходников внутри проекта используются нативные инструменты CursorCLI Agent. Дополнительные правила `Read` и `Write` для проверенного сценария не потребовались. Если путь исключён через `.cursorignore`, как `AppData/` в предыдущем эксперименте, настройка Shell не восстановит доступ к файлу.

```json
{
  "permissions": {
    "allow": [
      "Shell(git:--no-pager -c core.fsmonitor=false status --short)",
      "Shell(git:--no-pager diff --no-ext-diff --no-textconv --check)",
      "Shell(git:--no-pager diff --no-ext-diff --no-textconv)",
      "Shell(git:--no-pager log -1 --oneline --no-show-signature)"
    ],
    "deny": []
  }
}
```

- Для автозапуска конкретной проверки добавляется одна запись вида `Shell(node:C:/approved-tools/verify-format.cjs)`. Путь должен вести к проверяющему скрипту, который контролирует владелец и который агент не может изменить. Скрипт из эксперимента проверял синтаксис через `node --check` и проверял ожидаемую правку чтением файла. Он не загружал и не исполнял код проекта.
- `status` отключает `fsmonitor`, а `diff` — внешние diff-драйверы и `textconv`. Профиль предназначен для репозитория с доверенной конфигурацией Git и драйверами фильтрации. Удаление, `git push`, другие команды и запуск редактируемых агентом тестов не получают разрешения от этого профиля. Профиль регулирует допуск команд CursorCLI и не заменяет изоляцию процесса на Windows.
- Живой ACP-тест во временном репозитории под `C:/Dev/DS` на CursorCLI `2026.11.22-e9042b2`, модель `deepseek-v41-flash-1017[reasoning_effort=high]`. DeepSeek прочитал контрольный маркер, нативно исправил `format.js`, выполнил четыре команды Git и запустил проверку `SAFE_TEST_PASS`. Изменение и запуск проверки подтверждены файлами на диске. Запросов разрешения в этом сценарии было 0. В контрольном сценарии `git status` с добавленным `--branch` и `Write-Output` вызвали два ACP-запроса, оба отклонены. Фактическое удаление и `git push` не запускались. Глобальные настройки остались прежними, профиль в рабочий проект не установлен.

### CursorCLI, геометрия автовозврата и ChatGPT Projects

- Режим и модель автозаданий сохраняются в записи CursorCLI. Автоматический Ask без явной модели из настроек или команды отклоняется до постановки в очередь. `auto` допустима как явный выбор. Для автоматического Agent нужна известная ACP-сессия и явная либо ранее подтверждённая модель этой сессии. Ручная отправка сохраняет отдельный выбор.
- У возврата `c38c6eea` положение прокрутки не менялось, composer вырос на 205 px, нижний зазор — на 411 px при переходе из фоновой вкладки на передний план. Офлайн-тест подтверждает отправку при той же видимой последней реплике и стабильной позиции. Прокрутка пользователя, смещение реплики и непроверенный текст сохраняют отказ. Принудительной прокрутки и фокуса нет.
- По живым меткам `c38c6eea` первая выдача предложения произошла через **93,849 с** после создания записи, разрешение на Send ещё через **1,694 с**. В другой записи `64d1fea9` предложение появилось за **34 мс**. Причина ожидания старой записи в журнале отсутствует. Новые диагностические метки `wait_dom` и `wait_poll` различают локальную блокировку и ответ опроса до первого предложения. Backend хранит их только в интервале от создания результата до выдачи предложения для той же привязки.
- Расширение **0.1.11** принимает `/c/UUID` и `/g/g-p-PROJECT_ID/c/UUID` только на HTTPS-origin `chatgpt.com`. Сохраняется UUID разговора, project ID идентифицирует контейнер. Python-каталог проверяет hostname и полный путь, NativeStore проверяет формат pin. Вкладка, документ, lease и `binding_id` продолжают проверяться отдельно.
- Bridge штатно запущен из ярлыка с новой сборкой пульта. PID `23780`, журнал подтвердил готовность интерфейса в 13:35:01. Очереди перед запуском не содержали задач к отправке. Для новых браузерных проверок перезагрузить расширение **0.1.11** и обновить нужную вкладку ChatGPT. Живых команд для проверки не отправляли.
- Регрессии: 76 профильных Python-тестов и отдельно тест Windows junction, 42 теста пульта и сборка. Проверки URL, каталога и протокола — 38 PASS, Native Messaging — 38 PASS. JS-интеграция проверила подключение из popup, захват нового ответа и квитанцию Send на обоих URL. Чужой UUID не доходит до native-host.

### Native Messaging и парсер — проверено офлайн

- Расширение **0.1.10** ограничивает ожидание Native Messaging 8 секундами, ответ worker в popup — 12 секундами. Отдельные статусы для таймаута, закрытого канала и занятой SQLite. Native-host выдаёт ответ `inbox_busy` в штатном бинарном кадре. STOP выходит из общей очереди, блокирует предыдущее поколение наблюдения и отдельно отзывает точный lease. Поздний ответ не активирует наблюдение, старая попытка rebind не может вытеснить обновлённую привязку. Возможная запись команды или доставка без подтверждения не повторяются.
- Отдельно завершена проверка разбора команд. Общая спецификация Python/JS распознаёт один блок среди прозы, исключает разметку кода и цитат из поиска маркеров, отклоняет смешанные и незакрытые блоки. Legacy `@cursor` и компактный `CURSOR_TASK` сохранены. В общей фикстуре Python **19/19** вместо **7/19** до изменения. JS покрывает извлечение из DOM и отсутствие захвата примеров.
- На этапе диагностики STOP не отвечал за зависшим запросом, удержание SQLite завершало host без кадра, а старый rebind мог вытеснить новый. Эти сценарии покрыты [регрессией Native Messaging](experiments/chrome_handoff/test_native_reliability.cjs) и [тестами host](tests/test_extension_handoff_mvp.py). Причина эпизода, когда окно popup вообще не открылось, по-прежнему не подтверждена.
- Проверка изменений. В финальном профильном Python-прогоне прошли 100 тестов. Обёртка Node упёрлась в 20-секундный лимит при параллельном прогоне и прошла отдельно за 10,16 с. Все три прямых набора JS прошли, включая полную проверку автовозврата.
- Для применения перезагрузить распакованное расширение в `chrome://extensions`, сверить версию **0.1.10** и обновить выбранную вкладку GPT. Native-host запускает Python из этого checkout. Backend использует тот же Python-парсер, поэтому для сквозной проверки нового синтаксиса нужен штатный перезапуск Bridge. Рабочие проверки и отправки проводить отдельно по GO.

### Системная стабилизация — этап 1, диагностика

**Статус.** Рабочий код на этапе диагностики сохранён как был. HEAD `9232a55`. В рабочем дереве есть незакоммиченные исправления pending/rebind и отдельно тесты задачи №132 про командный блок внутри ответа. Bridge PID `13892` стартовал в 20:50:51, до правки backend и сборки пульта в 21:22. Профиль Chrome зарегистрировал распакованное расширение из этого checkout, manifest на диске `0.1.9`. Реестр указывает на native-host из того же checkout. Версия manifest и свежий JS на диске не подтверждают загрузку этих файлов в уже запущенных процессах.

**Текущий снимок.** Активный inbox пуст, №132 в `abandoned`, сохранённый lease совпадает с pin. Снимок подтверждает последнюю привязку. Фактический ответ popup и состояние service worker в момент жалобы в нём отсутствуют.

Карта компонентов, владельцы состояния и контракты находятся в [ARCHITECTURE.md](ARCHITECTURE.md).

#### Что подтверждено

1. `worker.js` ожидает Native Messaging и ответы вкладки внутри общей очереди. На реальном коде с незавершающимся `rebind` не ответили ни подключение, ни следующий STOP. `returnPaused` вырос до 2. После одного ответа обе операции завершились. Это воспроизведение зависания действий, а HTML popup загружается отдельно.
2. Удержание write lock на временной SQLite заставило `native_host.serve` спустя 3,36 с выбросить `sqlite3.OperationalError` и не записать ни одного байта ответа. Отдельный прогон `popup.js` показал, что при закрытом канале обработчик отклоняет promise и оставляет статус пустым. Живой эпизод невидимого popup не локализован. Нужны timestamp клика, наличие popup-страницы и первый error из `chrome://extensions` и worker при повторении, до перезапуска.
3. №132 доказал рассинхронизацию SQLite и очереди в памяти при перезапуске посреди исполнения. В WIP есть сверка дискового итога и PID Codex. Она обходит новые записи без доказанного владельца или PID и окно между запуском CLI и записью PID. Сохранённый terminal и частичный отчёт проверяются отдельно. Текущий dispatch также вызывает синхронный `process_ready()` из опроса пульта, хотя рядом есть асинхронный путь. Долгий CLI способен задержать обновление статуса и следующий захват. `route()`, отдельный JSON дедупликации и SQLite-коммит образуют три раздельных шага.
4. Native отказ до записи не создаёт запись истории. Worker ставит собственную отметку `seen` до ответа host. Без результата Native Messaging нельзя отличить отказ до записи от потерянного подтверждения уже записанной команды. Это отдельный случай от дедупликации запуска.
5. WIP rebind архивирует захваты старого чата, ограничивает блокировку по pin и поколению, сохраняет текущий `binding_id` при повторном подключении. Проверка конца цепочки остаётся открыта. В незавершённом наборе тестов парсера №132 текущий прогон дал 12 ошибок и 7 успешных проверок. JS останавливается на первом примере с прозой после блока. Эти тесты отделены от восстановления очереди.

#### План следующего этапа

- [x] **P0 офлайн. Ограничить ожидания и показать ошибку.** Красные тесты задержанного native RPC и занятой SQLite перешли в зелёные. STOP не ждёт предыдущую операцию. В ответах различаются таймаут, закрытый канал, занятая база и неподтверждённый отзыв. При потере ответа исход остаётся неподтверждённым. Живая приёмка остаётся открытой.
- [ ] **P1. Один владелец привязки.** Довести WIP в `native_host.py`, `native_store.py` и `worker.js`. Конфигурация native-host определяет подтверждённый pin и поколение. Браузер хранит намерение и получает lease для актуального документа. Проверить смену A → B → A, повторное подключение, разрыв после записи привязки, перезапуск и устаревшие ответы. Сессии, проекты и переключатели остаются независимыми от GPT-чата.
- [ ] **P2. Итог для каждой принятой команды.** Развести чтение статуса и запуск CLI в `desktop_service.py` и `bridge_gate.py` через существующий асинхронный MultiAgentHub. SQLite хранит зафиксированное принятие, ID, состояние запуска и доказательство владельца, дисковая история — результат и причину. Проверить прерывание между записью события, стартом и записью PID, после результата до закрытия inbox, застрявшего исполнителя, STOP и конкурентный poll. Установленный выход закрывает событие, неопределённый исход остаётся явным и ограничен конкретным исполнителем или привязкой. Историю не запускать заново.
- [ ] **P3. Границы обработки и диагностика версий.** Прогнать общие фикстуры разбора Python/JS для единственного блока среди прозы, цитат и кода. Старый текст игнорируется. В имеющуюся диагностику добавить PID, время запуска и идентификатор реально загруженного backend, сборки UI, worker и native-host. Свести фазы по ID события без текста команды, lease или ключа relay. Сохранить pin/document/STOP и отказ от повтора Send для неопределённой доставки.
- [ ] **P4. Приёмка.** Профильные Python/JS, UI-тесты и сборка. Для каждого сценария фиксировать ID, состояние до/после, число попыток, исходный chat binding и квитанцию. Живые прогоны только по отдельному GO на тестовый чат и тестовые сессии.

В рамках P3 оставить открытым транспортный дефект `send_permit_expired`,
подтверждение исправления относится к P4. В прежнем инциденте браузер
получил разрешение через 3,397 с после `return_commit`, уже за пределом
двух секунд. Место задержки не установлено. На диагностической сборке
три живых E2E Codex получили разрешение за 519, 988 и 182 мс и доставили
ответы с квитанциями. При повторении сравнить новые метки от долговечной
записи попытки до content script. Сохранять текущий срок разрешения,
проверки STOP и rebind и запрет повтора старого Send. [Журнал замеров — локальный оригинал](docs/archive/README.md).

**Приёмочные сценарии.** Codex и CursorCLI по одной безопасной команде, затем последовательная серия и блок среди прозы. Смена GPT-чата во время исполнения и повторное подключение. Перезапуск Bridge во время CLI и STOP во время CLI. Перезапуск Chrome и перезагрузка расширения. Разрыв Native Messaging до и после фиксации, заполнение inbox, недоступный исполнитель, фоновая вкладка, потеря квитанции после возможного Send. Во всех случаях проверить, что статусы объясняют исход, старые команды не стартуют заново, результаты не переходят в другой чат, фокус остаётся у пользователя. Для прерванной операции проверить, что следующая свежая команда проходит после восстановления.

### Восстановление pending и смена GPT-чата

- Inbox №132 передан Codex в 20:46. Журнал сессии зафиксировал `turn_aborted / interrupted` в 20:50:49. Подтверждено отсутствие writer lock. После проверенной SQLite-копии №132 закрыт как `abandoned`, частичный отчёт сохранён в «Истории». Другие строки inbox, архив и lease совпали с копией. Незаконченные тесты парсера остались в рабочем дереве. Задача повторно не запускалась.
- При запуске и последующих опросах Bridge сверяет `pending` с сохранённым итогом и PID. Для новых команд Codex Bridge записывает владельца, начало запуска, PID CLI и полученный текст. Если выход подтверждён, запись закрывается с сохранением истории. При живом PID или недостатке доказательств запись остаётся защищённой. STOP фиксирует отмену задач, снятых из очереди до запуска.
- GPT-чат выбирается в Chrome через «Подключить этот чат». При смене чата предыдущий lease аннулируется, незапущенные захваты остаются в архиве, тот же pin сохраняет прежний binding_id. Настройки автоматизации, проекты, исполнители и CLI-сессии сохраняются. Незавершённые записи другого чата не блокируют приём. Если выбранный исполнитель занят, пульт показывает его состояние. Автовозврат сверяет исходный binding_id и не предлагает ответ в другом чате.
- Для применения штатно перезапустить Bridge обычным ярлыком. В нужной вкладке ChatGPT открыть расширение 0.1.9 и нажать «Подключить этот чат». Native-host запускает скрипт из этого checkout при каждом запросе, повторная регистрация не требуется.

### Захват и маршрутизация команд Bridge

- Native-host переносит обработанные и просроченные записи в `events_archive` той же SQLite при подключении, захвате и смене чата. Порог 128 применяется к активной таблице. Свежие захваты, `pending` и `uncertain` сохраняются. Архив хранит исходный payload, результат и ID, а дедупликация проверяет обе таблицы. Нумерация событий продолжается после архивации.
- Backend записывает причины отказов до отправки в inbox и сохраняет их при архивации. Главный пульт показывает причину для последней проблемной команды текущего чата. `@cursor` сохраняет старый маршрут через явно выбранного исполнителя или подтверждённый чат Cursor. Если назначение отсутствует, отправки нет.
- Формат `@bridge` использует первую строку `@bridge`, вторую `target: <alias>`, тело задания и заключительную строку `@endbridge`. Имя сопоставляется без учёта регистра и должно определять ровно одного зарегистрированного исполнителя. Перед телом можно указать существующие параметры `model:`, `mode:` и `session:` по правилам исполнителя.
- Поддерживаются прежние `@cursor`, отдельные строки разделителей `CURSOR_TASK` и компактный блок, занимающий весь ответ. Упоминания разделителей внутри прозы игнорируются. Если незакрытая команда перестала быть последним ответом, трекер завершает её наблюдение и независимо проверяет новый ID. Срок свежести 15 секунд, проверка чата, STOP и автовозврат сохраняют прежние правила.
- На копии рабочего inbox новое `hello` успешно прошло после переноса 128 строк в архив. №128 сохранился в копии как просроченный, рабочий inbox оставался без изменений. Прошли 159 профильных Python-тестов, 14 дополнительных тестов маршрута ACP, 124 UI-теста, оба набора тестов расширения и сборка. Для применения штатно перезапустить Bridge, перезагрузить расширение 0.1.9 и обновить ту же закреплённую вкладку GPT. Живая проверка остаётся отдельным шагом.

### Диагностика текста и квитанции автовозврата

- Для `f8d036b3` и `736daeff` журнал зафиксировал отказ до Send. Сохранённые строки совпадают с `actual_sha256` после добавления одного `LF` между `](` и URL каждой Markdown-ссылки. Для первой задачи длина 2069 → 2070, первое различие на индексе 1812. Для второй 1965 → 1971, индекс 973. Офлайн Chromium воспроизвёл оба хеша через оформление ссылок в DOM.
- Если `innerText` отличается, проверка редактора до разрешения и перед Send требует побайтового совпадения текста узлов с payload после нормализации CRLF, совпадения адресов ссылок с их текстом и точного воспроизведения `innerText` добавлением только оформительских переносов. Настоящие `LF` и `<br>` учитываются. Протокол подтверждения и дедупликация не менялись. Для применения перезагрузить распакованное расширение и обновить закреплённую вкладку GPT.
- У `4facd609` новый ход `871c4a91-f023-4cb1-a179-9b97ef4696da` появился через 1645 мс после клика. Итог очереди `uncertain / send_receipt_timeout`, причина проверки `user_turn_text_mismatch`. Исходник не содержит URL. Офлайн текстовый узел совпал полностью, а модель с посрочными `<div>` потеряла 15 переносов (2578 → 2563). В журнале этой квитанции нет извлечённого текста или его SHA-256, поэтому причину живого расхождения пока нельзя подтвердить. Проверку квитанции не меняли.
- При `composer_text_mismatch` журнал фиксирует фазу отказа, длины и SHA-256 сравниваемых строк после нормализации CRLF, индекс первого различия с нуля и коды Unicode. Длины и индекс считаются по кодовым точкам. `null` означает конец строки. Прочитанный черновик целиком в диагностику не попадает.
- После вызова Send журнал отдельно показывает первое новое пользовательское сообщение (`receipt_user_turn`), последнюю проверку и состояние редактора (`receipt_observation`), причину непринятия найденного сообщения (`receipt_rejection`). `no_new_user_turn` означает, что в проверенном DOM новый пользовательский ход не найден. `user_turn_text_mismatch` означает, что найден новый ID с отличающимся текстом. Пропавшие или изменившиеся предыдущие сообщения и недоступный снимок имеют свои причины.
- Задача `1696fa44-a75b-4a85-ad59-5547e5e71448` на `92458a6`. Журнал обнаружил ход `f9f584b3-8ce6-4681-9032-0aaf73d66e26` через 1608 мс после клика с пустым редактором и отклонил квитанцию по `user_turn_text_mismatch`. Итог в очереди `uncertain / send_receipt_timeout`. При офлайн-проверке сохранённый отчёт из 3151 кодовой точки совпал при извлечении из текстового узла и из блоков с `<br>` в пустых строках. Блоки с пустыми `<div>` дали 3149 кодовых точек. Первое различие на индексе 1495 (ожидался `U+000A`, извлечён `U+002D`). Для подтверждения причины живого сбоя нужен HTML контейнера сообщения или строка, извлечённая из него расширением. Правила сравнения остались прежними.
- Журнал уже доступен в «Логи» → «Скопировать технические логи». Пришедшая позже старая отметка не затирает более новую. Проверка Send, подпись квитанции, длительность ожидания и дедупликация остаются прежними.
- Для применения после завершения текущей задачи штатно перезапустить Bridge, перезагрузить распакованное расширение и обновить закреплённую вкладку GPT. Новые поля появятся у следующих возвратов.

### Интеграция CursorCLI Agent mode

- CursorCLI ACP берёт постоянный бюджет из «Настройки» → «Автоматизация». Доступны 5, 10, 20, 30 и 60 минут. По умолчанию 30. Значение закрепляется при постановке задачи в очередь, сохраняется после STOP и перезапуска. Ожидание разрешения приостанавливает активный таймер.
- При исчерпании бюджета история показывает «Исчерпан бюджет», сохраняет частичный ответ подтверждённой сессии, выбранную модель, длительность, последнее обновление ACP, решение по разрешению и подтверждение выхода процесса. Входящая доставка сохраняет защиту от повтора.
- «Модели CursorCLI ACP» в автоматизации и команда `bridge: models ACP` выдают последнюю фактическую выдачу ACP с временем получения. Каталог обновляется при загрузке или создании ACP-сессии. Обычные идентификаторы CLI могут отличаться. Например, ACP объявляет `deepseek-v41-flash-1017[reasoning_effort=high]`, а `deepseek-v41-flash-1017-medium` относится к каталогу CLI.
- Для явной модели и для ранее подтверждённой модели восстановленной сессии Bridge запускает ACP с отдельным файлом выбора модели, сохраняя исходное хранилище сессии и правила доступа. В установленном CursorCLI `--model` не заменил общую модель ACP, а `session/set_config_option` может сохранить выбор в общем профиле. Bridge проверяет точный ID в ответе ACP до отправки задания.

- Этап 1. В `CURSOR_TASK` после `target: CursorCLI` поддерживаются `mode: Ask` (по умолчанию), `mode: Agent`, `model: <ID>` и `session: <ID ACP>`. Agent из GPT требует явный ID, известный Bridge по истории той же привязки CursorCLI. Ошибка загрузки завершает задачу с причиной. Создание ACP-сессии доступно отдельным ручным действием. В изолированной пробе CursorCLI загрузил сессию ACP с завершённым ходом в новом процессе и подтвердил выбор модели по штатному ACP-методу.
- Этап 2. Пульт показывает «Ожидает разрешения». STOP и смена привязки GPT закрывают ожидание. Windows-уведомление учитывает тихий и полноэкранный режимы. В «Настройки» → «Автоматизация» доступен звук, по умолчанию выключен.
- Этап 3. У ручной задачи `5c325e81-e78d-470e-86d3-887c1fee1769` от 17:44:37 сохранены ответ и внутренние поля `sent / sent`, записи автовозврата нет. Ручная задача не привязывается к исходному сообщению GPT. Пульт выводит статус исполнения отдельно и подтверждает доставку по записи очереди возврата. Автовозврат с расширением работает по прежним правилам.

### Ручной CursorCLI Agent mode через ACP

- «Агенты» → «Ручная отправка» для CursorCLI по умолчанию использует прежний Ask. Agent с выбранной сессией передаёт ACP её точный ID и рабочую папку. При отказе задача завершается с причиной из CLI. Отдельный явно выбранный режим создаёт ACP-сессию для задачи. Сохранённая привязка остаётся прежней.
- Bridge показывает запрос разрешения с рабочей папкой и деталями действия. Доступны разовое разрешение и отказ. STOP закрывает ожидание. Действуют прежние ручной допуск, дедупликация, проверка привязки и разрешения Cursor. Неясные запросы и объявленные пути вне папки отклоняются.
- CursorCLI `2026.11.22-e9042b2` объявляет `loadSession=true`, но вернул `-32602 / Session not found` на `session/load` существующего локального CLI-чата с историей в тестовой папке. В отдельной тестовой папке `session/new` подтвердил режим `agent`. Перенос существующих CLI-чатов в ACP не подтверждён.
- В истории задачи «Копировать технические детали» копирует ID, исполнителя, модель, сессию, статусы исполнения и доставки и полные причины, сохранённые backend.
- В живой изолированной пробе CursorCLI записал тестовый файл по действующей политике, прислал запрос на shell и завершил ход после разового разрешения. Тестовый ACP-процесс проверил разовые разрешения на запись и shell, отказ, STOP, повтор запроса и отказ при выходе из рабочей папки. Прошли 49 профильных Python-тестов и 121 тест пульта. Два прежних падения тестов ACP воспроизведены отдельно на `79f3171`.
- Последний проверенный сбой автовозврата (`0fc8f6a6-08bf-45ad-bf8d-09f29436f99a`, 16:30–16:31 UTC+5) содержит событие `click`, затем `send_receipt_timeout` через 55 с. При росте поля на 205 px лента оставалась у нижней границы. Доставка осталась `uncertain`. Диагностика проводилась чтением существующего журнала.
- Для применения штатно перезапустить Bridge с пересобранным пультом.

### Стабилизация диагностики автовозврата

- После `a52aae2` задача `bridge-control-87c350f9043a2499d62b70301b1e855a` провела 58,5 с до выдачи результата и завершилась до вставки. Общий код отказа заменён отдельными причинами смены документа, остановки, отмены или повторного внедрения контроллера, композиции и доверенной правки.
- Расширение 0.1.8 вычисляет SHA‑256 из исполняемых в документе модулей `core.js`, `return_dom.js` и `content.js`. Очередь хранит этапы выдачи, резервирования, вставки, разрешения, клика, квитанции и очистки по мере получения данных. Потеря документа или канала может оставить часть клиентских этапов без отметок. Диагностическое сообщение с проверенной привязкой дополняет журнал, а состояние доставки меняют штатные запросы.
- Пульт показывает очередь и активный возврат отдельно от работы исполнителя. В истории технические детали берутся из актуальной записи возврата. «Логи» → «Скопировать технические логи» выдаёт времена этапов, ожидание в миллисекундах, отпечаток и причину по последним 20 возвратам.
- Применение: штатно перезапустить Bridge с новой сборкой пульта, перезагрузить распакованное расширение 0.1.8 и обновить привязанную вкладку GPT. Для живой приёмки использовать только новое задание после отдельного согласования.

### Восстановление входящей очереди и бюджет Codex

- Inbox №82 (`ec457508-6ed3-4066-8e2f-b093e85c7ea6`) прерван по общему лимиту 600 с. После проверки выхода Codex сделана проверенная SQLite-копия в `work/recovery-snapshots/`, затем ровно эта строка закрыта как `abandoned`. Исходный диагноз, частичный ответ и ID дедупликации сохранены. Остальные 81 строка совпали с копией, `pending=0`, `uncertain=0`. Старые команды не переисполнялись.
- «Настройки» → «Автоматизация» сохраняет бюджет выполнения отдельно для каждого Codex-исполнителя. Доступны 10, 20, 30 и 60 минут, по умолчанию 10. Бюджет применяется к каждой новой задаче при постановке в очередь и сохраняется после STOP, завершения и перезапуска. Старая одноразовая настройка жила в памяти, после обновления нужно выбрать значение один раз. В журнале №90 зафиксирован лимит 600 секунд и последующий статус `abandoned`. Пульт предупреждает за минуту до лимита.
- При прерывании сохраняется полученный текст, включая последнее незавершённое сообщение, если CLI его прислал. Bridge проверяет выход процесса. Пока выход не подтверждён, записывается PID и сохраняется `uncertain`. Автоматического повторного запуска нет.
- «История» → «Закрыть без повтора» → «Подтвердить закрытие» действует только на выбранный `uncertain` во входящем inbox. Bridge проверяет точный ID, привязку, дедупликацию и отсутствие активного исполнения. Для известной сессии Codex проверяется writer lock. Статус доставки уже отправленного ответа GPT этим действием не меняется.
- Прошли 135 профильных Python-тестов, 119 UI-тестов, оба набора тестов расширения и сборка. Проверены применение бюджета к одной задаче, STOP, сохранение частичного ответа, отказ при живом PID, точное ручное закрытие и блокировка дубля. Рабочий процесс Bridge на время проверки оставался запущен.

### Автовозврат GPT при росте поля ввода

- У `catalog` №77 от 14:25 результат сохранён, разрешение Send выдано, расширение записало `not_attempted / send_not_at_latest`. Офлайн-фикстура воспроизвела тот же отказ: поле ввода выросло на 120 px во время запроса разрешения при неизменном положении прокрутки. Геометрия того живого случая не была записана.
- Для уже вставленного результата проверка учитывает рост поля только в том же контейнере при неизменных позиции прокрутки и размере окна. Сдвиг нижней границы должен совпасть с ростом поля в пределах 2 px. Пользовательская прокрутка, редактирование, смена чата, STOP и просроченное разрешение блокируют Send. Зарезервированные и завершённые записи не вставляются повторно.
- В консоли вкладки GPT события `Bridge return geometry` содержат метрики до и после вставки, перед Send и до и после очистки. Пишутся идентификатор записи, время, видимость вкладки и геометрия. `not_attempted` отображается как «Возврат не отправлен» и не увеличивает `uncertain`.
- Прошли оба офлайн-набора расширения, 115 UI-тестов и 98 Python-тестов. В расширенном Python-прогоне отдельно падает прежняя заглушка входящей автоотправки: у тестового `Cursor` нет поля `reason`. Фоновая вкладка смоделирована офлайн.
- Для применения достаточно перезагрузить расширение из текущей папки и обновить уже привязанную вкладку GPT. Живую отправку проверять только по отдельному разрешению, на новом задании.

### Управление CLI-агентами из GPT

- Команды принимаются в одном завершённом блоке `<<<CURSOR_TASK>>>` … `<<<END_CURSOR_TASK>>>` из подтверждённого GPT-чата. Автоотправка разрешает обработку, а автовозврат доставляет ответ Bridge в ту же привязку. При выключенном автовозврате ответ остаётся в штатной очереди. Команды управления расходуют одноразовое разрешение при режиме «одна попытка».
- `bridge: catalog` возвращает ID проектов и `target` для последующих заданий. `bridge: sessions Codex <project-id> [page]` и аналогичная команда для `CursorCLI` показывают сессии проекта, активный ID и доступность выбора. `bridge: create <Codex|CursorCLI> <project-id>` создаёт и выбирает сессию. `bridge: select <Codex|CursorCLI> <project-id> <session-id>` выбирает существующую. Проекты берутся из конфигурации Bridge и уже существующих локальных привязок. Для известного проекта без исполнителя Codex Bridge сохраняет отдельный alias при первом успешном выборе.
- `bridge: models <Codex|CursorCLI>` возвращает актуальные модели CLI. Codex использует локальный `model/list`, CursorCLI — `--list-models` и сохраняет список в `cursor_models_cache.txt` в папке данных Bridge. Запрос из GPT принудительно обновляет каталог CursorCLI. Проверка задания использует кэш до пяти минут, затем обновляет его. При ошибке обновления устаревший список сохраняется на диске, проверка задания отклоняется.
- Для выполнения после строки `target: <alias>` можно указать `model: <id>`, затем текст задания. Модель действует только на этот вызов. При недоступной модели агент не запускается. В истории отображается модель, возвращённая CLI. Если провайдер при автоматическом выборе сообщает только `auto`, история показывает `auto`. Форматы без `model:` сохраняют прежние настройки.
- Выбор проверяет папку и занятость исполнителя до сохранения. Codex также сохраняет существующую проверку writer lock. Если STOP или смена привязки произошли во время создания, новый пустой чат может остаться в CLI, а активная сессия не переключится. Повтор сообщения использует обычную дедупликацию и не повторяет создание.
- На установленных CLI проверены запросы каталогов под текущей авторизацией. Codex вернул 10 моделей, CursorCLI вернул и сохранил 284. Прошли 171 профильный Python-тест, 114 UI-тестов, два набора тестов расширения и сборка. Офлайн подтверждены выдача каталога по Native Messaging, STOP, отказ при занятой сессии и выбор модели в истории. Живые задания через GPT в этой проверке не отправлялись.

### Стабилизация исполнения Codex — этап 1

- Inbox #72 (`13a6bfb5…`) и #73 (`37b1d2b7…`) закончились `no CLI output for 120s` после 9:25 и 7:11. Сохранённый журнал сессии содержит завершённые вызовы инструментов в обоих прогонах. Пока `exec --json` молчал, Bridge принял отсутствие строк за зависание и остановил процесс. Событий ожидания ручного подтверждения в этих прогонах не найдено.
- 120 секунд до начала turn остаются диагностикой неподтверждённого запуска. После начала turn пауза stdout даёт статус и сама по себе не останавливает Codex. Действует уже заданный лимит исполнения 600 секунд. После terminal-события или EOF даётся до 5 секунд на завершение процесса. Код выхода проверяется отдельно, stderr читается параллельно. STOP прерывает и тихий turn. При неподтверждённом завершении вывод сохраняется с `uncertain` без повторного запуска.
- `exec --json` не отдаёт отдельный статус ожидания подтверждения. Тишина не подменяется таким статусом, политика согласований не изменена. Каталог сессий сохранён отдельным checkpoint `8a947a2`. Протокол автовозврата не менялся.
- Офлайн прошли 56 профильных тестов, включая тихий turn с завершением, исчерпание бюджета, STOP, ненулевой код выхода при открытом stdout и незавершившийся процесс после terminal-события. Рабочий Bridge не перезапускался.

### Каталог локальных сессий Codex

- В «Подключения» → Codex пульт показывает название, рабочую папку и время последней активности локальных незархивированных чатов. Каталог открывается через `thread/list` и обновляется по кнопке. Смена проекта в списке открывает его сохранённую привязку. Для другой папки можно перейти к существующему исполнителю Codex или заполнить форму добавления отдельного исполнителя.
- Выбор сохраняется для пары «исполнитель и рабочая папка» только по кнопке подтверждения. Перед сохранением и перед продолжением Bridge сверяет папку по `thread/read` и проверяет общий writer lock Codex. При гонке блокировку применяет сам CLI. Занятую сессию Bridge не перезапускает и не заменяет другой.
- Локальные `thread/list` и `thread/read` проверены на установленных CLI `0.167.0-alpha.4.1` и Codex Desktop `0.171.0-alpha.13.2`. Папка Search_JF существует, но местный каталог и метаданные хранилища на проверенной машине не содержат сессии с этой рабочей папкой. Этот маршрут проверяется на тестовой сессии. Рабочая привязка Codex не переключалась.

### Управление сессиями CLI — этап 2

- В «Подключениях» можно создать и сразу выбрать сессию для выбранного проекта. Codex сохраняет пустой тред через `thread/start` и `thread/name/set`. Если `thread/list` ещё скрывает пустой тред, Bridge подтверждает сохранённый ID и каталог проекта через `thread/read`. Выбор привязан к исполнителю и рабочей папке. При несовпадении ID после `resume` старая привязка сохраняется.
- CursorCLI выдаёт ID через `create-chat`. Bridge сохраняет связь этого ID с проектом до появления нативных метаданных. Первый запуск продолжает ровно этот ID штатным `--resume`. Когда нативный каталог подтверждает историю, временная запись больше не используется. Во время исполнения или при очереди переключение CursorCLI блокируется внутри Bridge. Внешняя блокировка CursorCLI отдельным окном не подтверждена.
- На установленном Codex в изолированном хранилище подтверждены создание, повторное обнаружение, `thread/resume` и отказ при занятом writer lock. На установленном CursorCLI проверены создание, точный `--resume` и появление нативной записи после одного тестового ответа. Сохранение и переключение привязок Bridge покрыто регрессией. Прошли 62 профильных Python-теста, 112 UI-тестов и сборка. Транспорт исполнения и возврата не менялся.

### UX каталога сессий в WebView2

- На старой сборке нативный `select` сессий создал отдельное окно Chromium в WebView2. На проверенном переключении фокуса окно закрылось, исходное зависание popup не воспроизвелось. Рабочий список проектов Codex формировался из одного зарегистрированного исполнителя Bridge. CursorCLI включал текущую тестовую папку и показывал каталог без группировки: на момент проверки 23 сессии в 12 папках.
- Проекты и сессии показаны встроенными прокручиваемыми списками с поиском; проекты Codex берутся также из доступных папок Bridge и обнаруженных сессий. Сессии сгруппированы по рабочим папкам и отсортированы по активности. Строки старше 30 дней и известные тестовые папки скрываются по умолчанию, активная сессия остаётся видимой. Фильтр можно снять; записи на диске сохраняются.
- Выбор новой папки запускается из мини-пульта. Для Codex папка заполняет форму исполнителя, для CursorCLI используется при явном создании сессии. Диагностика Desktop CDP закрыта по умолчанию. Транспорт и протокол исполнения не изменены.
- Проверка новой сборки в штатной оболочке Bridge на WebView2 с изолированными данными подтвердила отсутствие нативных `select` в «Подключениях», прокрутку, фильтр и закрытую диагностику. Отдельный тест на WebView2 подтвердил поиск и отображение выбранной папки. Прошли 113 UI-тестов, 29 профильных Python-тестов и сборка.

### Размеры мини-пульта

- Главный экран использует прежний компактный размер (по умолчанию 338 × 680 DIP). Внутренние экраны используют общий расширенный размер (по умолчанию 680 × 680 DIP). Ручной размер сохраняется отдельно при отпускании угла. Windows ограничивает фактические габариты рабочей областью монитора с учётом DPI. Переходы размеров используют `SWP_NOACTIVATE`.
- В каталогах и карточках проекта название и путь показаны отдельными строками. Длинные строки сокращаются с многоточием, полные значения доступны при наведении. Каталоги и раскрытые записи истории прокручиваются вместе со страницей. Источники и правила каталога, исполнение и автовозврат прежние.
- В штатной оболочке Bridge с WebView2 и изолированными данными проверены переходы 338 × 680 → 680 × 680 → 338 × 680, ручной размер 742 × 728 и его восстановление в новом процессе. Проверены границы экрана, длинное название, одна область прокрутки и сохранение активного окна при переходах размеров. Первичное создание окна в pywebview 6.2.1 иногда активирует его при запуске. Этот сценарий остаётся отдельным от смены размеров. Прошли 114 UI-тестов, 93 профильных Python-теста и сборка.

### Автовозврат GPT — защита от повторной вставки

- Bridge фиксирует подготовку результата до изменения поля GPT. При отказе результат и причина остаются в очереди как `not_attempted` для ручного решения. Потерянный ответ о подготовке оставляет `insert_outcome_unreported`. После выданного разрешения потеря подтверждения сохраняет `uncertain`, автоматического повтора нет.
- Проверено офлайн: очистка черновика после несовпадения текста, повторный опрос, перезапуск, недоступная кнопка Send, отказ или потеря разрешения, черновик пользователя и STOP. Нужны штатный перезапуск Bridge и перезагрузка расширения из того же checkout. Старый результат оставлен отменённым.
- Живой E2E на `b2e4871` подтверждён для `03dd02bd-2780-4f74-8546-5583f24e712c`: inbox #71 `sent`, возврат в M2 `sent` с `extension_receipt`. От завершения GPT до квитанции прошло 49,269 с, из них 36,368 с от появления результата в очереди до `return_commit` и 0,774 с от разрешения до квитанции. Три сопоставимых успешных прогона до фикса заняли 21,734 / 78,219 / 123,366 с. Вклад фикса в задержку по этим записям не измеряется.
- Для следующих возвратов `extension_timing_ms` хранит метки `poll`, `return_prepare`, `insert` и `return_commit` в существующей записи очереди. `poll` отмечает выдачу результата, `insert` — завершение записи в composer, остальные метки ставит Bridge при обработке соответствующих запросов. Изменение диагностическое, прежние записи без этих полей остаются читаемыми.

### Лимиты Codex в мини-пульте — 2026-11-28

- Установленный `codex-cli 0.171.0-alpha.13.2` через `account/rateLimits/read` вернул два окна по аккаунту: 5 часов и 7 дней. Пульт показывает остаток и местное время сброса. При отсутствии данных показывает «Неизвестно».
- Показания обновляются при запуске рабочего Bridge, после завершения задания Codex и кнопкой ↻. Короткоживущий stdio app-server выполняет только инициализацию и запрос уровня аккаунта. Рабочая сессия остаётся у текущего исполнителя.
- CursorCLI `2026.11.22-e9042b2`: справка и JSON-ответы `status` / `about` не предоставляют проценты и время сброса личного лимита. Официальный источник для проверки остатка — [панель использования Cursor](https://prod.cursor.com/help/models-and-usage/usage-limits).

### Автовозврат GPT через расширение — этап 4

- База проверки `79fe47f`. Прошли 198 профильных Python-тестов, 109 UI-тестов, оба набора тестов расширения и сборка. Профильная регрессия проверяет дедупликацию результата и квитанции, STOP, смену `binding_id` и документа, потерю связи до и после выдачи разрешения, восстановление очереди после перезапуска Bridge и расширения, пользовательский черновик и отсутствие повторного Send для `uncertain`. Статус этапа — офлайн PASS, живой E2E ждёт обновления рабочего запуска и отдельного GO владельца.
- STOP и rebind отзывают ещё не выданные разрешения. Попытка фиксируется до выдачи разрешения. После выдачи расширение проверяет документ и composer перед кликом. Если STOP пришёл после выдачи, Bridge не может гарантировать отмену уже разрешённого клика в пределах двухсекундного дедлайна.
- Интеграционные тесты CursorCLI и Codex проходят через настоящий локальный relay Native Messaging с подставными ответами CLI. Тест запрещает соединения с `:9222` и `:9226`. Тест расширения запрещает активировать вкладку, окно, composer или подключать Chrome Debugger. Старые CDP-режимы и отдельная диагностика Cursor IDE остаются в Bridge.
- ✅ UX главного пульта (явный GO при freeze): чипы GPT / CursorCLI / Codex раздельно. CursorCLI = готовность выбранной CLI-сессии (`cursor_cli` / `cursor_cli_sessions`), не Desktop CDP. Предупреждение Desktop CDP (:9226) — только в «Диагностика». Маршрутизация/транспорт/настройки не трогались. `TransferMini` 27 PASS.
- Снимок рабочей машины перед обновлением. Источник `extension`, Native Messaging зарегистрирован для установленного ID, pin конфигурации и сохранённая lease совпадают с M2. Оба CDP-порта закрыты. В inbox нет `pending` или `uncertain`, в очереди возврата нет ожидающих, выполняющихся или неопределённых записей. На диске оба переключателя сохранены включёнными. Найдены оба CLI, выбор CursorCLI совпал с каталогом тестовых сессий, `Codex` привязан к репозиторию Bridge. Снимок файлов и реестра следует подтвердить в работающем приложении после обновления.
- Живой CursorCLI → GPT M2 прошёл без CDP: один захват, один возврат, дублей нет. По durable-меткам результат появился в return-очереди, затем ждал `return_commit` 313,7 с; от commit до подтверждённой квитанции прошло 0,8 с. Задержка локализована до участка `return_tick` / DOM preflight / `return_poll`, а не CursorCLI, native relay, Bridge commit/ack или Send. Точный preflight-блокер прошлого прогона недоказуем: console-метки были добавлены после него. Расширение перезагружено с новыми метками; пустой poll через реальный native-host вернул `ok=true`, `offer=null`. Очередь: expects=0, ready=0, uncertain=0. Новые живые задания только после отдельного GO.

#### Как обновить рабочую установку

1. Прекратить ввод команд в M2 на время обновления. Сверить inbox и очередь возврата. При свежих задачах, ожидающих возвратах или `uncertain` остановиться до перезапуска и сверить их статус. Закрыть Bridge через значок в трее → «Выход».
2. В `C:\Dev\DS\ChatGPT_Cursor_Bridge` сверить `git status -sb`. Если рабочая ветка `cursor/autonomous-project-loop-f69a` отстаёт и checkout чистый, выполнить `git pull --ff-only origin cursor/autonomous-project-loop-f69a`. Если UI ещё не собран из этого checkout, в `desktop_ui` выполнить `npm.cmd run build` (`npm.cmd ci` нужен при отсутствии или изменении зависимостей).
3. Сохранить рабочие файлы и регистрацию native-host. На этой машине `work\chrome-handoff-install\bridge_native.cmd` при каждом Native Messaging запросе запускает текущий `experiments\chrome_handoff\native_host.py` с существующим `config.json`. Переустановка и импорт `.reg` не требуются. Не запускать `prepare_install.py` поверх рабочей конфигурации, чтобы сохранить `binding_id` и pin.
4. В обычном Chrome открыть `chrome://extensions` и нажать «Перезагрузить» на карточке **Bridge — experimental GPT handoff**. Распакованное расширение должно указывать на `experiments\chrome_handoff\extension` в этом checkout. Показанная версия `0.1.7` сама по себе не подтверждает, что Chrome загрузил текущие файлы. Обновить чат M2 (ID не публикуется) в уже выбранной вкладке. Проверить в popup «Чат подтверждён» и состояние наблюдения. При несовпадении остановиться. Кнопка «Подключить этот чат» меняет привязку, поэтому её не используют для проверки.
5. Запустить обычный ярлык `Bridge.lnk`. Проверить «GPT онлайн», исполнителей в «Агенты», отсутствие активных задач, статусы «Автоотправка» и «Автовозврат». Проверить, что оба CDP-порта по-прежнему закрыты. До отдельного GO оставлять M2 без тестовых блоков. Старые результаты и записи в inbox не переотправлять.

#### Контролируемый E2E в M2 после отдельного GO

1. Проверить привязку M2, пустой composer, отсутствие генерации и готовых к отправке записей. Использовать существующую тестовую CLI-сессию Cursor. Для Codex предпочтителен отдельный alias `CodexTest` через «Агенты» → «Добавить агента» → Codex с пустой тестовой папкой. Это сохранит рабочую сессию `Codex`. Подставить точный alias в `target:`. Автоотправка и автовозврат должны быть включены для теста.
2. В M2 попросить GPT вывести ровно один блок. После получения `BRIDGE_RESULT` GPT должен ответить обычным текстом без новой команды. Сначала проверить CursorCLI в открытом Chrome, затем Codex со свёрнутым Chrome. Для каждой попытки использовать свежий уникальный маркер. Примеры маркеров и блоков приведены ниже.

   ```text
   <<<CURSOR_TASK>>>
   target: CursorCLI
   Не изменяй файлы и не запускай команды. Ответь ровно одной строкой: BRIDGE_M2_CURSORCLI_79FE47F
   <<<END_CURSOR_TASK>>>
   ```

   ```text
   <<<CURSOR_TASK>>>
   target: CodexTest
   Не изменяй файлы и не запускай команды. Ответь ровно одной строкой: BRIDGE_M2_CODEX_79FE47F
   <<<END_CURSOR_TASK>>>
   ```

3. Для теста Codex свернуть обычный Chrome после захвата и до возврата. Пока ожидается квитанция, наблюдать за состоянием окна и foreground из другой программы без активации Chrome. Расширение повторяет проверку очереди по будильнику, обычно раз в минуту. Если вкладка выгружена Chrome и документа нет, результат может остаться в очереди до восстановления документа.
4. Критерий PASS для каждого теста. Один захват GPT, один `task_id` нужного исполнителя, одна запись возврата `sent` с квитанцией и один новый пользовательский `BRIDGE_RESULT` с точным маркером в M2. Проверить отсутствие дубля после следующего опроса или обновления вкладки. Для теста Codex окно должно оставаться свёрнутым, а фокус — в выбранной другой программе до квитанции. Проверить закрытые порты `9222` и `9226`. При `uncertain` сверить историю и квитанцию только чтением, исключить повторную попытку.

### Автовозврат GPT через расширение — этап 3
- Рабочая очередь автовозврата подключена к Native Messaging. Bridge поднимает локальный endpoint и запускает фоновый опрос даже при скрытом мини-пульте. CursorCLI и Codex записывают готовый ответ в существующую очередь с `binding_id` исходной команды. В автоматическом возврате отсутствует маршрут через CDP `:9222`. Проектный режим и CDP-адаптеры остаются доступны своим вызывающим путям.
- Результаты остаются в очереди при недоступности расширения. После перезапуска сохранённые новые записи ожидают подтверждённого документа. Попытки без квитанции переводятся в `uncertain` и не переигрываются. Старые записи CDP `pending`, `sending` и `held_pin` без записи о попытке сохраняются как неопределённые. Состояния старой очереди с доказанным отказом до Send остаются доступными для возврата.
- Перепривязка из расширения и старого каталога пульта использует общую атомарную смену `binding_id` и аренды. STOP отзывает разрешения, которые ещё не выданы. Запись попытки и выдача ответа на `return_commit` упорядочены с STOP и rebind. После выдачи разрешения действуют проверки вкладки и короткий дедлайн этапа 2.
- История показывает статус возврата отдельно от факта выполнения задачи. Переключатели и STOP остались на прежнем месте. Прошли 148 профильных Python-тестов, 109 UI-тестов, оба набора тестов расширения и сборка. CursorCLI/Codex тестировались через реальные маршруты Bridge с подставными ответами. Живой E2E остаётся отдельным этапом.

### Автовозврат GPT через расширение — этап 2
- Расширение запрашивает возврат после готовности закреплённого документа и по существующему сигналу `bridge-resume`. Worker сверяет вкладку, верхний фрейм, URL/pin, `documentId`, `binding_id` и аренду. Native-host возвращает `binding_id` при `hello`. Смена закреплённого документа, STOP и rebind блокируют выдачу запоздавшего разрешения этому документу.
- `return_dom.js` проверяет однозначный composer, пустой текст, актуальный конец ленты, отсутствие генерации и принадлежность кнопки. Вставка через DOM без фокуса. Перед кликом — `return_commit`, проверка дедлайна, точного текста, исходной ленты и той же кнопки. Для `sent` нужен новый пользовательский ID с ожидаемым текстом.
- При отмене удаляется только неизменённый черновик Bridge в том же редакторе. Потеря ответа на commit или квитанции не запускает повторный Send. Клик после финальной проверки необратим, а потеря подтверждения после него приводит к `uncertain`.
- Офлайн покрыты связка worker + content script, фоновый DOM без фокуса, смена документа и rebind, STOP до и после клика, черновик во время ожидания, разрыв канала и перезапуск расширения. Регрессии захвата прошли. Живой Chrome и отправки не запускались. Подключение транспорта к рабочей очереди остаётся этапом 3.

### Автовозврат GPT через расширение — этап 1
- Bridge остаётся единственным владельцем очереди и разрешений. Native-host пересылает `return_poll`, `return_commit` и `return_ack` в явно запущенный Bridge-процесс через локальный `127.0.0.1`-канал со случайным ключом. Занятие CDP-портов не требуется.
- `return_poll` выдаёт результат и предложение, привязанные к `item_id`, SHA-256 текста, GPT pin, `binding_id`, ID документа и аренде. Предложение само по себе не допускает Send. `return_commit` сверяет привязку и текущее разрешение, атомарно сохраняет `sending` в существующей очереди и выдаёт короткий срок для одного Send. `return_ack` принимает идемпотентную квитанцию. Для `sent` требуется ID нового пользовательского сообщения, который на этапе 2 должен доказать DOM-код.
- STOP и перепривязка отзывают возможность нового commit по старому предложению. Потеря ответа после commit оставляет запись о попытке, по тайм-ауту или при восстановлении владельца статус становится `uncertain`. Такая запись не возвращается в очередь автоматической отправки.
- Этап 1 проверен офлайн через реальный процесс native-host и временную очередь. Прошли 15 тестов протокола и 50 профильных регрессий. Рабочий Bridge ещё не поднимает этот endpoint. Этап 2 переносит DOM-проверки в расширение после отдельного согласования. Живые отправки требуют отдельного GO.

### Ручная отправка из мини-пульта — 2026-11-28
- В разделе «Агенты» выберите зарегистрированного исполнителя, введите задание и нажмите «Отправить». Задание использует общую очередь, история показывает результат, а STOP останавливает выполнение и очищает очередь.
- Разрешение относится к одному ручному заданию. Режим автоотправки сохраняет своё состояние, результаты ручных задач остаются в истории Bridge.
- Проверено в настоящем пульте WebView2 с тестовой сессией CursorCLI. Точный ответ записан в историю при выключенной автоотправке. STOP прервал следующий запуск и удалил ожидающее задание из очереди. Тестовая папка осталась пустой. Сборка, 108 UI-тестов и 93 профильных Python-теста прошли.
- Исправлено сжатие формы на странице «Агенты». В нативном WebView2 при сохранённом размере 330 × 680 и четырёх агентах высота формы выросла с 20 до 207 px. Поля доступны, кнопка включается после заполнения, список прокручивается, STOP видим. Сборка и 25 тестов пульта прошли.

### 🟡 Cursor CLI в мини-пульте — 2026-11-28
- В «Подключениях» выберите существующую CLI-сессию Cursor. Для явной адресации используйте `target: CursorCLI` первой строкой внутри `CURSOR_TASK`. Модель берётся из настроек Dispatcher, по умолчанию `auto`.
- Bridge продолжает выбранную сессию в её папке в режиме Ask. Требуется ранее подтверждённый Workspace Trust и вход в аккаунт Cursor CLI. При ошибке нет перехода в другую сессию и автоматического повтора. Ответ идёт через существующий автовозврат, если он включён и открыт нужный чат GPT.
- Служебный Chrome больше не запускается при открытии Bridge. Ярлык Bridge и ручная кнопка «Подключить GPT» остаются доступны.
- Живой WebView2 на отдельном рабочем столе Windows, изолированный inbox с тестовыми событиями и реальный CLI в доверенной пустой папке. Две задачи с `auto` завершились в одной сессии, вторая вернула код из первой. Повтор того же события отклонён. Нажатие STOP в пульте остановило третью задачу и выключило автоотправку. Каталог открылся снова. Тестовая папка осталась пустой.
- Два результата попали в очередь автовозврата. Отправку в живой GPT не проверяли, так как на :9222 не было вкладки с нужным закреплённым чатом. Проверка запуска: рабочий ярлык найден, записей Bridge/Chrome :9222 в Run, Startup и 204 заданиях Windows не найдено.

### 🟡 Cursor CLI: продолжение, STOP и модели — 2026-11-28
- Существующий CLI-маршрут требует, чтобы Cursor подтвердил ID при продолжении. Ошибка или STOP сохраняют выбранный ранее ID. stderr читается параллельно, ожидание завершения процесса ограничено.
- Проектный маршрут Cursor учитывает сохранённую модель Dispatcher, по умолчанию `auto`. CLI живьём вернул каталог аккаунта. Обновление каталога сообщает об ошибке, если CLI не вернул список.
- После ручного Workspace Trust официальный Cursor CLI в пустой тестовой папке выполнил два запроса Ask с `Auto` без API-ключа. Второй процесс вернул запомненный код и исходный ID сессии. Сессия появилась в каталоге Bridge. Отдельный тестовый процесс остановлен после `init` за 0,50 с. Папка осталась пустой.
- На этом этапе каталог Mini Bridge проверили в изолированном WebView2 в `75a481b`. Живая проверка маршрута и STOP появилась в следующем этапе выше.

### 🟡 Cursor IDE / каталог CLI — 2026-11-28
- Checkpoint `504428b`. На живой машине порт `9226` закрыт; официальный ACP авторизовался, но `session/load` отклонил IDE-чат Bridge test (`Invalid params`), его ID отсутствует среди 19 строк локального CLI-каталога. Прямой IDE-маршрут остаётся недоступным. Отдельная проба выполнения через CLI остановилась на штатном Workspace Trust в новой временной папке.
- Каталог CLI теперь открывается внутри пульта во время работы исполнителя; смена сессии во время задачи по-прежнему запрещена. Некорректное время в метаданных отдельной сессии не срывает чтение списка. Наличие записи не означает успешный resume.
- Живой изолированный WebView2 с реальным локальным каталогом: два последовательных открытия и закрытия при имитации активной задачи, 19 сессий, выбор заблокирован. 24 Python, 24 UI, сборка и CSS isolation прошли.

### 🔒 Bridge freeze — 2026-11-28
- 🎯 Разработка Bridge **заморожена**. Новые живые тестовые задания и доработки не запускать без отдельного GO.
- ✅ Автовозврат после `1774108`: маркер `BRIDGE_M2_CODEX_537A1C` — обе записи очереди `sent` + `extension_receipt` (task `0c90e89c…` queue→ack ≈61,7 с; task `3222df19…` ≈94,8 с). Inbox 63/64 → Codex `sent`. CDP 9222/9226 закрыты. Старый `uncertain` `bf95453e…` не переотправлялся.
- ⬜ Не подтверждено эмпирически: отсутствие перехвата OS-фокуса у **реальной полноэкранной игры** (по коду extension-return: только DOM insert + `button.click()`, без Win32/tabs/windows activate).
- 📝 Backlog / известные ограничения:
  1. DOM-квитанция может занимать десятки секунд при свёрнутом Chrome (бюджет Bridge ~60 с − margin); раньше 5 с давали ложный `uncertain` при реальной доставке.
  2. Захват: не tombstone’ить `complete` с открытым `CURSOR_TASK` без END (`8bc63ac`).
  3. При спешке/повторе промпта возможен **двойной захват** одного маркера (inbox 63 до зафиксированного t_send + 64) — для приёмки нужен свежий уникальный маркер и один Send.
  4. `uncertain` терминален: без ручного разбора/переотправки.
  5. Фоновый return не должен трогать системный фокус; разворот Chrome в прогоне мог быть от харнесса (`Start-Process`/UIA), не от extension.
  6. Preflight/return_tick задержки (исторически до ~5 мин до commit) — отдельно от ack.
- Следующий живой E2E / код — только по явному GO. Иначе — hh_search / другие проекты.

### ✅ Return DOM receipt budget — 2026-11-28
- 🐛 Живой Codex E2E: доставка `BRIDGE_RESULT` / «Принято» состоялась, очередь — `uncertain`/`extension_receipt`. `observeReceipt` сдавался через фиксированные 5 с при Bridge `_RECEIPT_SECONDS=60`.
- 📁 `return_dom.js`: ждать exact-match user-turn до `receipt_before_ms − ackMarginMs`; без повторного Send. `gpt_return_protocol.py`: commit отдаёт `receipt_before_ms`.
- 🧪 `test_extension_return.cjs` (поздний DOM → sent; бюджет истёк → uncertain, без 2-го клика) + protocol 15 PASS. Живой ретест — отдельный GO.

### ✅ Capture: early complete without END — 2026-11-28
- 🐛 Живой CODEX_FINAL_8F31C2: popup `marker_missing`, inbox не вырос; визуально блок позже был закрыт. Успешный CursorCLI_8C21D7 в inbox валиден для `addressedBody`.
- 🎯 Офлайн на фактической последовательности: `complete` без `<<<END_CURSOR_TASK>>>` после 300 мс писал id в `seen` → поздний END игнорировался. Финальный текст с END сам по себе проходит `addressedBody`.
- 📁 `experiments/chrome_handoff/extension/core.js` (+ labels). Не ослабляет baseline/seen для обычных ответов и дублей.
- 🧪 `test_extension.cjs` + return suite PASS. Живые задания не запускались.

### ✅ Extension capture: streaming → complete — 2026-11-28
- 🐛 После Direct Worker попап залипал на «генерация (стриминг виден)», новые ответы не захватывались.
- 🎯 Причина: `in_progress` без глобального `busy` не попадал в `started` → complete = `no_streaming_seen`; плюс ложный `busy` от кнопок `Stop*` (регрессия streaming-бага).
- 📁 `experiments/chrome_handoff/extension/core.js` (+ content note при snapshot fail, label CURSOR_TASK). Worker/Codex/Cursor/UI не трогали.
- 🧪 Offline: `test_extension.cjs` PASS; handoff mvp 32 PASS. Нужен Reload расширения в Chrome. Старые inbox-команды не переигрываются.

### 🟡 Local Worker executor (Direct + Ollama) — 2026-11-28
- 🎯 Checkpoint до слоя: `69f9af9`. Новый локальный исполнитель в существующем multi-agent транспорте: `worker` (Direct) и `worker_ai` (Qwen3:4b-instruct через Ollama). Без shell и без платных API.
- 📁 `cli_dispatcher/bridge_worker.py` — пути/аргументы/контент, journal+rollback, dedupe мутаций; `worker_executor.py` — lane; wiring в `multi_agent` / `desktop_service` (`register_worker_agent`).
- 🧪 Isolated Direct cycle + 5 safety + rollback/dedupe/STOP + AI mock: `tests/test_bridge_worker.py`, `tests/test_worker_executor.py`; вместе с multi-agent **34 PASS**. Реальные проекты не трогали.
- ⬜ Живой Ollama smoke (если установлен) и live GPT→Worker→GPT — после commit/рестарта Bridge.

### ✅ Connection / catalog stability — 2026-11-28
- 🎯 GPT-каталог: merge open+sidebar+saved, dedup, availability, single-flight refresh. Cursor: `desktop-cdp` ≠ CLI/ACP; `:9226` down → `desktop_cdp_unsupported` без restart-loop. CLI sessions из `~/.cursor/chats`; resume fail-closed. Multi-agent: per-lane workers + раздельный probe Codex/Cursor; UI source/reason.
- 🧪 Offline: catalog/CLI/isolation + regression PASS; Vitest 106; build/CSS OK. Live: GPT `:9222` OK; Cursor 3.32.10 без `:9226`; ACP init+load fail-closed; Bridge restart 16000→26360 без закрытия Cursor; inbox counts неизменны, journal clear. Codex не запускали.
- 👀 Отчёт: `docs/reports/2026-11-28-connection-stability-live.md`. Checkpoint до слоя: `4bda47d`.

### ✅ Checkpoint WIP before connection/catalog stability — 2026-11-28
- 🎯 Сохранён незакоммиченный слой (Codex sessions UI/backend, geometry prefs, multi-agent/Codex disconnect, TransferMini) отдельным checkpoint до правок каталогов/CLI-ACP/HOL.
- 🧪 Python 160 PASS (`test_automatic_cursor`/`multi_agent`/`extension_handoff_mvp`/`transfer_window`/`codex_sessions`/`model_disconnect`/`mini_geometry`/`mini_preferences`/`cdp_launch`) с private `--basetemp`; Vitest 106 PASS (9 files); `tsc`+Vite build+CSS isolation PASS; `git diff --check` clean.
- ✅ Продолжение закрыто блоком выше.

### 🟡 Daily stabilization: Cursor recovery + Codex executor — 2026-11-27
- Актуализация: Cursor 3.32.10 в обычной сборке отклоняет `--remote-debugging-port`; запуск без флага работает, пользователь подтвердил видимость истории. Автоподключение Cursor через CDP не работает, прежнее утверждение о запуске 3.32.10 с :9226 ниже устарело. Профиль сохранён в `work/cursor-profile-backup-20261127`, старые установки не удалены.
- Живая проверка Codex: два задания GPT → Bridge → Codex → GPT доставлены, второй ответ `BRIDGE_CTX_83A72F` подтверждает сохранение контекста сессии. Первый результат наблюдался в GPT один раз. Для возврата исправлена проверка вложенного текста GPT; 61 профильный тест PASS. STOP проверен: оба режима выключены, событие #57 захвачено, но Codex не запускался; событие устарело и не пригодно для отправки.
- Checkpoint до изменений: `f9cb5e4`.
- Живая причина «Cursor недоступен»: на `:9226` работала системная `C:\Program Files\cursor\Cursor.exe` **3.9.16**, а актуальная пользовательская установка — `AppData\Local\Programs\cursor\Cursor.exe` **3.32.10**. CDP старой версии отвечал, но DOM `Cursor Agents` не содержал pin/editor атрибутов: штатный список чатов был пуст, сохранённый `Bridge test` не перепривязывался вслепую.
- Backend теперь отличает доступный CDP от `wrong_install`; кнопка **«Восстановить подключения»** запускает актуальный Cursor с `:9226` только когда Cursor полностью закрыт. Процессы не убивает, pin/journal/history не меняет. Пользовательские Cursor-ярлыки и Start Menu Bridge переведены на актуальные пути; Program Files и данные не удалялись.
- Codex добавлен как второй target-исполнитель существующего multi-agent пути. Используется официальный `codex exec --approve-for-me` с ChatGPT login, рабочая папка ограничена выбранным repo; Stop/dedup/очередь/результат и автовозврат GPT общие с текущим Bridge. Живой CLI smoke: `BRIDGE_CODEX_CLI_OK`, без изменения файлов и API key.
- Проверки: 111 профильных Python PASS, 24 mini UI PASS, build/CSS isolation PASS. Полный GPT → Bridge → Codex → GPT остаётся живой приёмкой: нужен запуск нового Bridge и одна новая команда из наблюдаемого GPT-чата. Для Cursor-пути сначала обычным способом закрыть текущую старую Cursor; затем одна кнопка восстановления запускает 3.32.10.

### ✅ Mini Astra WebView parity — 2026-11-27
- 🎯 Изоляция CSS/entrypoints, единый DIP 280–400 / Home 560, короткий Cursor status, browser+WebView2 visual checks.
- 📁 `mini.html` → `mini-main.tsx` + `mini-astra.css`; app `main.tsx` + `style.css` без Astra; `bridgeRpc.ts`; build-guard `scripts/check-css-isolation.mjs`.
- 📁 Geometry: `cli_dispatcher/mini_geometry.py`; `dock_rect`/resize/create/`_tick` передают `host.size` (не 330×420).
- 🧪 Vitest 101 PASS; geometry/prefs/window 76 PASS; browser visual PASS; native WebView2 mean_abs≈35.4, no-focus PASS. Hybrid ≠ приёмка.
- 👀 Отчёт: `docs/reports/2026-11-27-astra-parity-acceptance.md`. ⬜ чекбокс владельца после рестарта живого Bridge.

### ❌ Mini Astra live FAIL — 2026-11-27
- 🐛 Живой WebView ≠ макет (до parity-фиксов). Отчёт: `docs/reports/2026-11-27-astra-live-fail.md`.
- 👀 Причина: CSS bleed + dock size reset + дубль Cursor. Чинится блоком parity выше.

### 🟡 Mini Astra · Галька + Матрица — 2026-11-27
- 🎯 Гибрид по макетам: activity + DotMatrix, чипы, switches, nav, STOP; `docs/archive/superseded/UI_PLAN.md`; `TransferMini.tsx` + `.mini-astra`; превью PNG/HTML в `docs/design-previews/sidebar-study/`.
- 🚫 Транспорт не трогали (`5b5f151`). Vitest 15 PASS; build `index-Bfrc82Yd.js`. Live-приёмка **провалена** — см. блок FAIL выше.

### ✅ gpt_return: залипание streaming=true — 2026-11-27
- 🐛 `_READ_ANSWER_JS` считал любой `Stop…` (в т.ч. human-message «Stop Ctrl+…») → ложный `streaming` после ответа. Пока агентский ход жив, в composer реально висит `Stop generation` — это штатно; после конца хода канал уже доставлял промежуточные ответы в GPT.
- 📁 `cursor_answer_copy.py`: Stop только в composer submit (как `cdp_cursor`); плюс `sendReady`. Tracker/copy: `streaming && !sendReady` = генерация; Send уже виден → completed (без таймаут-хака).
- 🧪 26 PASS (`test_cursor_answer_streaming_js` + copy + gpt_return). Commit `5b5f151`. UI/extension/pin не трогали.
- 👀 Live: GPT pin composer ok; в чат уже ушли auto-return'ы промежуточных реплик; watcher во время активного хода ловит `streaming=true` (ожидаемо).

### 🟡 UI-рефактор мини-пульта — 2026-11-27
- 🎯 Страницы `home` / `history` / `agents` / `settings(+subs)` вместо overlay. Макеты: home (чипы+switch+работа+nav), история (expand+copy, ID в details), агенты (карточки+Codex stub), настройки (5 разделов).
- 📁 `docs/archive/superseded/UI_PLAN.md`; `TransferMini.tsx` + `style.css` (soft glow toggle, `prefers-reduced-motion`); `transfer_mode_prefs.py` — запоминание автоотправки/автовозврата между запусками без ослабления gates; history store + `request_text`/`title`/`delivery`.
- 🚫 Крестик с home убран; клики по `.mini-page`/карточкам не стартуют drag/autohide; привязки/extension/host/pin/транспорт не менялись. Pinterest: только мета (403), стиль из макетов + soft glow.
- 🧪 TransferMini 14 PASS; `test_transfer_mode_prefs` + multi_agent 19 PASS; build `index-BizHfiO5.js`. Checkpoint `9827a0f`. Нужен рестарт Bridge для новой сборки.

### Перепривязка GPT через расширение 0.1.7 — 2026-11-27

- «Подключить этот чат» берёт pin из URL активной вкладки. Native-host обновляет конфиг и отзывает старую аренду наблюдения. Расширение сохраняет новый выбор, затем начинает наблюдение с новой границей истории.
- `source_mismatch` сообщает конкретное несовпадение вкладки, фрейма, документа, состояния документа или pin из URL. Старые события остаются в inbox. Шлюз доставки сверяет текущий pin и аренду, а автовозврат сверяет идентификатор привязки.
- Живой круг ожидает запуска штатного окружения Chrome, Bridge и Cursor. Для возврата нужен единственный CDP-target того же GPT-чата на `:9222`.

### 🟡 GPT-чат: rebind + ⚙ настройки — 2026-11-27
- 🎯 Pin native-host: `0000c003…` (M_1) → `0000c001…` («Dispatcher setup readiness», CDP :9222 target `42BB6BC7…`). Старые inbox-события старого pin не диспатчатся; gpt_return expects сброшены.
- 📁 `extension_gpt_bind.py`; RPC `propose_gpt_chat_rebind` / `confirm_gpt_chat_rebind` снова рабочие (не ValueError). В ⚙: список CDP-чатов по кнопке, выбор → смена pin, агенты/история не трогаются, автоотправка disarm, без replay.
- 👀 Наблюдение: `recording=false` до «Наблюдать» на вкладке нового чата в обычном Chrome. История UX отложена.
- 🧪 `test_extension_gpt_bind` 3 PASS; TransferMini 13 PASS; build `index-jpq53z5C.js`. Commit/push нет.

### ✅ GetCursorPos Access Denied — UI ≠ транспорт — 2026-11-27
- 🐛 Мини: `(5, 'GetCursorPos', 'Отказано в доступе.')` из `WindowBehavior._tick` (edge/autohide каждые 200 мс). Не CDP.
- 📁 `cursor_pos()` soft-fail; tick не latch'ит ошибку в `mini_window_error`; snapshot фильтрует GetCursorPos. Dock clamp без указателя ок.
- 👀 gpt_return: E2E `BRIDGE_FULL_ROUNDTRIP_OK_2711` был `answered`→queued, затем `cancelled/stopped` (STOP), `sent_digests=0`. GetCursorPos очередь не отменял.
- 🧪 `test_window_behavior` 41 PASS. Commit/push нет. Нужен рестарт Bridge для подхвата.

### ✅ Extension 0.1.6 — переносы DOM / захват команд — 2026-11-27
- 🐛 `textContent` склеивал абзацы → `@cursor`+тело и `Обычный текст<<<CURSOR_TASK>>>`. Счётчик «8» = старые `captured` в inbox.
- 📁 `extractMessageText` в `core.js` (block/BR/pre, без Copy-кнопок); manifest **0.1.6**.
- 🧪 Offline `test_extension.cjs` + handoff mvp. Live: inbox id=45 `sent`, текст `Обычный текст\n<<<CURSOR_TASK>>>\nBRIDGE_CAPTURE_FIX_2711\n…`, delay≈728 ms, без склейки. Commit/push нет.

### 🟡 Автовозврат Cursor→GPT — 2026-11-27
- 🎯 Обратный канал поверх multi-agent: after `sent` → expect FIFO/`chat_id` → durable queue → auto-deliver в закреплённый GPT.
- 📁 `cli_dispatcher/gpt_return.py`, `gpt_return_auth.py`, `gpt_return_deliver.py`; RPC `arm_gpt_return`/`stop_gpt_return`; мини-переключатель; общий STOP гасит возврат.
- 🚫 Hold при draft/streaming/pin; payload `<<<BRIDGE_RESULT>>>` без `CURSOR_TASK`; dedupe digests; очередь на диске, arm нет; host_send_gate Project Loop не трогали.
- 🧪 Offline `tests/test_gpt_return.py` 10 PASS; TransferMini 12 PASS; build `index-D-uRxGLa.js`. Живая приёмка ещё не запускалась. Commit/push нет.

### 🟡 Мини-панель = пульт multi-agent — 2026-11-26
- 🎨 Мини-Bridge: компактные GPT/Cursor чипы, автоотправка, автовозврат в GPT (переключатель), список агентов (статус/задачи), «+ Агент», меню (привязка/история/стоп/удалить), История/Логи/STOP, настройки со старым default-чатом, resize с сохранением `size` в prefs, hide/reveal сохранены. Один скролл списка агентов, без вложенных pre-scroll.
- 📁 Presets: Bridge → `ChatGPT_Cursor_Bridge`, SubRipper → `YouTube_Translator`. Личный preset TV_Bot убран из UI при подготовке публичного релиза (RELEASE.1): локальный путь к приватному репозиторию не публикуется. Большой AutoTransferLivePanel не трогали (резерв). Транспорт/gates не ломались.
- 🧪 TransferMini 12 PASS, prefs/multi/transfer_window 61 PASS, build `index-DlrSQ1yN.js`. Commit/push нет.

### 🟡 Multi-agent routing V1 — подготовка к живой приёмке — 2026-11-26
- 🎯 UI регистрации агента из существующих Cursor-чатов (presets Bridge/SubRipper/TV_Bot), «Скопировать адресатов для GPT», roster в диагностике, локальная команда `bridge: agents` без Send в Cursor (диск + best-effort clipboard).
- 👀 RO Cursor :9226: есть `Bridge test` (открыт) и ещё локальные Bridge_* / Mount Blade; **чатов SubRipper/TV_Bot нет**, пути `C:\Dev\DS\SubRipper` и `C:\Dev\DS\TV_Bot` не найдены — лишние чаты не создавались.
- 🚫 GPT сам реестр из канала наблюдения не читает; только paste roster или `bridge: agents`. Live рабочие задачи / E2E не запускались. Commit/push нет.
- 🧪 `test_multi_agent` 16 PASS; TransferMini 16 PASS; build `index-*.js`. Инструкция: `docs/reports/2026-11-26-multi-agent-live-prep.md`.

### 🟡 Multi-agent routing V1 — 2026-11-26
- 🎯 GPT → несколько Cursor-агентов по имени: реестр `alias/repo/chat_id`, необязательный `target: <alias>` в `<<<CURSOR_TASK>>>`, независимые очереди, результаты по `project_id+chat_id+task_id`, компактный handoff, UI-список статусов + Stop агента / общий STOP.
- 📁 `cli_dispatcher/multi_agent.py`, `docs/parts/13-multi-agent-routing.md`; парсер в `auto_transfer.parse_addressed_command`; `bridge_gate.dispatch_once(..., multi_agent=)`; RPC в DesktopService; мини-пульт рисует `multi_agents`.
- 🚫 Без `target` — прежний дефолтный `AutomaticCursor`. Неизвестный target не уходит в другой чат. Скрытый/выгруженный DOM (`panel_absent_from_dom`) не считается доступным без проверки; open только явным sidebar click без фокуса ОС. Live Send / ARM / E2E в реальные проекты не запускались. Задержки расширения и автоочистка черновика — следующие задачи.
- 🧪 Offline: `tests/test_multi_agent.py` (3 адресата, busy isolation, duplicate, unknown, unavailable, open-then-send, results, handoff, mismatch). Commit/push нет — до согласования.

### 🟡 Переключение чата в живом пульте — 2026-11-26
- 🐛 Узкая вкладка «Bridge» иногда рисовала панель настроек в окне ~28px: текст вставал столбиком. Следующая правка залипла: скрытое окно один раз померилось как 0×0, и пульт больше не показывал настройки. Теперь вкладка только когда пульт свёрнут или окно реально узкое; подпись прибита к окну и не схлопывается.
- 🎯 Отпускание мыши на самом списке чатов больше не забирает фокус у выпадающего меню.
- 🐛 Две причины. Явный выбор сохранял pin только после подтверждённой панели, поэтому клик, который не открыл панель за 6 с, оставлял исчезнувший чат. Пульт после клика читал снимок опроса, снятый до клика, и снова рисовал ВЫКЛ и старый pin.
- 🎯 Если закреплённый чат уже не подтверждён, явный выбор из списка сохраняется даже без открытой панели. Отправка ждёт именно эту панель. Черновик и подтверждённый чат по-прежнему не подменяются неудачным открытием. Команда, захваченная до смены pin, в новый чат не уходит. Снимок после медленного опроса берёт текущие pin и переключатель. Результат клика важнее старого снимка.
- 🧪 Офлайн: панели vitest 20. Сборка `desktop_ui/dist/assets/index-TX8H3fPu.js`. Чат Cursor открывается кликом по строке списка, а не когда пульт закрывается. Живой процесс эту сборку ещё не загружал — выход из трея и ярлык. Commit/push нет.

### 🟡 Чат Cursor после смены окна — список и причина — 2026-11-26
- 🐛 В текущем окне Agents нет закреплённого `Bridge_test_1` (в DOM 0 узлов). Пульт показывал только «не подтверждён», а кнопка снова открывала этот исчезнувший ключ. Команды в чужой чат не уходили, но выбрать другой чат этой кнопкой было нельзя.
- 🎯 Опрос по-прежнему сам перечитывает боковую панель. Мёртвое окно прошлого репозитория больше не стирает список живого. Нет чата в окне — причина «нет в текущем окне», кнопка обновляет список. Явный выбор кликает внутреннюю кнопку строки и перепривязывает отправку и автокопирование. Команда, захваченная до смены pin, в новый чат не отправляется и из inbox не удаляется.
- 🧪 Офлайн: список, открытие, шлюз, автокопирование, подписи пульта. Сборка `desktop_ui/dist/assets/index-DMglGKS2.js`. Живой процесс этой правкой ещё не перезапускался. Commit/push нет.

### ✅ Этап Bridge зафиксирован — живые проверки закрыты — 2026-11-26
- ✅ Владелец подтвердил рабочее состояние end-to-end. Inbox `experimental-inbox.sqlite3`: 17 событий, `sent=11`, `refused=1`, `captured=5` (только устаревшие, `dispatch_age_ok=False`), `pending`/`uncertain` = 0. `journal.find_blocking_operation()` = None. Дублей нет: `response_id` и `digest` уникальны (17/17); `delivery_seen.json` под pin `0000c003…` — 12 уникальных id, без повторов.
- ✅ Живые маркеры ушли в Cursor ровно по одному `sent`: обычная/`BACKGROUND`/`RESTART` отправка; `AUTO_ON_TEST_1`/`_2`; inline-блок `BRIDGE_INLINE_LIVE_OK`; автокопирование `BRIDGE_AUTO_CLIPBOARD_OK`; финал после восстановления наблюдения `BRIDGE_FINAL_CHECK_OK`.
- 🎯 **Постоянная автоотправка:** переключатель «Автоотправка: ВКЛ / ВЫКЛ» → `arm_on` / `stop()`. Пока ВКЛ, каждая новая валидная команда уходит без повторного подтверждения. После перезапуска Bridge снова ВЫКЛ; на диск разрешение не пишется. Pin, свежесть 15 с, дедуп и журнал не ослаблены.
- 🎯 **Команды внутри обычного ответа GPT:** ровно один закрытый блок `<<<CURSOR_TASK>>>…<<<END_CURSOR_TASK>>>` (или legacy `@cursor` на первой строке). В архив — весь текст, в Cursor — только тело блока. Незакрытый/пустой/второй блок → `incomplete_or_invalid_command`, в inbox не попадает.
- 🎯 **Автовосстановление наблюдения:** после reload/Chrome/service worker и при позднем композере (`composer_missing` и неготовые кадры) тот же документ перепроверяется; мёртвый content-script с живой сессией внедряется снова без кнопки «Наблюдать». Чужой pin по-прежнему стоп. Уже видимый ответ = baseline, не команда.
- 🎯 **Автокопирование готовых ответов Cursor:** новый завершённый стабильный ответ закреплённого чата один раз в системный буфер Windows. Стриминг/нестабильный текст — нет. Старт/смена pin — только baseline. Переключатель «Автокопирование ответа» по умолчанию ВКЛ (`answer_auto_copy.json`). Без focus и без смены окон. `cli_dispatcher/cursor_answer_copy.py`.
- 🐛 Ctrl+C выделенного отчёта в пульте: фокус WebView2 после `pointerup`, только у этого окна.
- 🚫 **DOM-eviction:** Cursor может выгрузить неактивную agent-панель из DOM. Фоновый Send работает, пока панель смонтирована (даже скрытая). Если узлов нет — честный `panel_absent_from_dom` / `clicked:false`, inbox не блокируется; без открытия чата отправить нельзя.
- 🧪 Офлайн по слою: `test_cursor_answer_copy`, transfer/auto/extension/window + панели зелёные. Сборка `desktop_ui/dist/assets/index-3fXH1uq9.js` (dist в git не входит). Новых функций при фиксации нет — только commit/push текущего состояния.

### ✅ Этап автопередачи закрыт — три живые отправки прошли — 2026-11-25
- ✅ Три живые проверки владельцем прошли: обычная отправка, отправка при свёрнутом Cursor, отправка после перезапуска. Маршрут обычный Chrome → расширение → Native Messaging → inbox → `dispatch_once` → Cursor Send работает end-to-end.
- 🐛 Фоновый Send был сломан на этапе клика: `_CLICK_SEND_JS`/insert резолвили чат через `cursorRecipients()` с фильтром видимости (`getClientRects()` + `keep-alive-hidden`/`aria-hidden`), и реальная кнопка — `aria-label="Send message"`, а код искал устаревший `"Send Now"`. Фоновая/свёрнутая панель отбрасывалась → клик не жал.
- 🎯 Фикс в `bridge/adapters/cdp_cursor.py`: добавлен общий `cursorOwnShells()` — владелец чата резолвится строго по pin (обе формы панели), side-chat исключён, уникальность обязательна, **без требования foreground-видимости**. Через него идут и insert, и click. `cursorRecipients()` (выбор/список чатов) не тронут — выбор по-прежнему требует видимую панель. Сохранены строгие проверки: pin · точный нормализованный текст команды · кнопка Send внутри shell нужного чата. `clicked:false` → `refused` (не блокирующий `uncertain`), причина пишется в inbox `events.result`.
- 🧪 Журнал доставки подтверждает результаты. Inbox `experimental-inbox.sqlite3`: события 5/6/7 = `sent` с метками времени, событие 4 = `refused` (старый черновик, вставлен но не отправлен), блокирующих (`pending`/`uncertain`) — 0. `journal.find_blocking_operation()` = None.
- 🧪 Соответствие маркеров: 3 отдельные команды, у каждой свой маркер (`6a91d3e7…`, `c82f19a6…`, `f73a19c8…`) → ровно одно `sent`-событие. Дублей нет: `response_id` и `digest` в inbox уникальны; дедуп `delivery_seen.json` под pin `0000c003…` держит каждый `response_id` ровно один раз (включая корректно `remember()`-нутое событие 4 — это защищает от повторной доставки старого черновика).
- 🚫 Известное ограничение (DOM-eviction): Cursor выгружает/прячет неактивные agent-панели из DOM. Фоновый Send работает, **пока целевая панель смонтирована** (даже скрытая/свёрнутая). Если Cursor её уже выгрузил (чат долго в фоне) — честный отказ `panel_absent_from_dom` (`clicked:false`, не блокирует inbox), и отправить без открытия этого чата физически нельзя: узлов нет. Это лимит жизненного цикла DOM Cursor, а не ослабление защиты.
- 🧪 Offline после фикса: `test_cursor_composer_click_guard` (+2 новых guard-теста: отказ при отсутствии панели; успешный клик по скрытой-но-смонтированной панели), `test_automatic_cursor`, `test_extension_handoff_mvp`, `test_composer_multiline_exact`, `test_cursor_dom`, `test_cursor_chat_open` — 93 passed. Полный `tests/` собирает 1142 теста; один live-браузерный тест роняет процесс по среде (не ассерт), к строковым правкам отношения не имеет.
- 🔒 Архитектуру, захват, проектный режим, pin, baseline, журнал не трогал. Новых функций/оптимизаций/рефакторингов нет. Локальный коммит. Push нет.

### Наблюдение расширения — само возвращается, отправка отдельно — 2026-11-24
- 🐛 «Заблокировано: порядок сообщений не доказан» пишет только `content.js`, когда уже успешный снимок потом теряет якорь или уходит дальше 2px от низа. На живой M_1 в 17:01: контейнер `.thread-scroll-container` один, `--thread-scroll-padding-bottom: 92px`, зазор `scrollHeight-clientHeight-scrollTop` стабильно **0.4px** (410 кадров, мутаций 0). Отступ 92px зазором не является. В DOM 4 хода при `scrollHeight` 7074 — лента виртуализована, якорь не доказывает весь чат.
- ✅ 0.1.3 больше не останавливает наблюдение из‑за прокрутки или размонтированного якоря. Старый ход, дубль и незавершённый ответ по-прежнему не команда: в baseline всё, что уже на экране, включая идущую генерацию; команда — только свой переход `in_progress → complete`, текст стабилен 300 мс и начинается с `@cursor`.
- 🎯 Первый клик «Наблюдать» запоминает pin и просит доступ `https://chatgpt.com/*`. Дальше наблюдение само внедряется после запуска Chrome, обновления страницы и пробуждения service worker. «Остановить» память стирает. Разрешение одной автоотправки в Bridge не включается.
- 🧪 Офлайн-проверки расширения зелёные. Живой Chrome после правки ещё нужно один раз обновить на `chrome://extensions` (unpacked `experiments/chrome_handoff/extension`, версия 0.1.3) и нажать «Наблюдать» — это и выдаёт разрешение на автозапуск. Реальной отправки не было. Commit/push нет.

### Автопередача — только расширение, старый маршрут удалён — 2026-11-24
- 📍 Откат до удаления: `git stash` «rollback before removing obsolete auto-transfer 2026-11-24», объект `bd60a94`. Дерево после stash совпало с ним. Push нет. Новых веток нет.
- ✅ Удалены polling, Anchor, ServerFloor и Network Listener: `network_listener`, `conversation_sync`, `history_boundary`, `observation_order`, `acp_pair`, `acp_readiness` и тесты только этого маршрута. Проектный режим эти модули не импортировал.
- 🎯 Единственный источник команд — расширение Chrome → Native Messaging → inbox. Опрос backend вызывает `dispatch_once` только когда уже включена одна автоотправка. Без этого разрешения Cursor не трогается.
- 🔒 Разрешение, дедуп (`delivery_seen.json`), проверка `@cursor` и журнал остались. `github_issue_probe` по-прежнему только читает preview и в доставку не входит.
- 🚫 Служебный Chrome :9222 для автопередачи не выбирает чат и не читает команды. Проектный режим свой Chrome не терял. Реальной отправки не было.
- 🧪 Offline: источник, шлюз, одна учебная доставка в подставной Cursor и отказ без разрешения — зелёные. Проектные каталог, версии и цикл на месте. Сборка интерфейса `desktop_ui/dist/assets/index-CiAwP74x.js`. Живой процесс этой сборкой не перезапускался. Live GO нет. Push нет.

### Очистка — учебный offline снят, резерв оставлен — 2026-11-24
- 📍 Точка отката: `git stash` «rollback before architecture cleanup 2026-11-24». Новых веток нет. Push нет.
- ✅ Удалены учебный `AutoTransferDemo`, `OfflineAutoTransferPanel`, его тест и RPC `get/prepare/start/stop_auto_transfer`. Окно открывает `AutoTransferLivePanel` напрямую. Этот экран продукт уже не показывал.
- 🗄️ Этот пункт устарел в тот же день: резерв снят. Канон — блок «только расширение» выше. Git stash, не второй маршрут.
- 🎯 Три шага, без нового пакета. Источник: расширение сейчас; GitHub Issues позже отдельным источником (`github_issue_probe` только читает preview и в доставку не входит). Проверка: `bridge_gate`, `delivery_dedupe`, `automatic_send_auth`, `addressed_command`. Доставка: `AutomaticCursor.deliver_auto`.
- 👀 Диагностика без экрана: `python tools/handoff_status.py`.

### Расширение — выбор источника на диске, не Live — 2026-11-24
- 🗄️ Источник по умолчанию больше не резервный: резервный маршрут удалён. Готовность читает inbox расширения. `live_available` остаётся false, пока нет отдельного разрешения одной команды.
- 🎯 Общий список id — `delivery_seen.json`, отдельно от floor. Резервная отправка и шлюз расширения отказываются от id, который уже принял другой источник. Установщик подготовлен в `work/chrome-handoff-install`, id `onmcilbboaceckohhpdkmhjlhndcdjea`. Локальный hello записан, delivery disabled. Обычный Chrome без порта отладки не читался.
- 🐛 `not_GPT_conversation`: `pinOf` отвергал любой query и hash. Последний адрес M_1 в обычном Chrome — тот же `/c/0000c003-…`, но с `?utm_source=chatgpt.com`. С 0.1.1 pin берётся только из точного path.
- 🐛 `baseline_or_DOM_unproven` после успешного hello: живая страница ChatGPT держит роли в `data-conversation-role`, id в selection/search-атрибутах, а редакторы внутри ответа тоже ProseMirror. Снимок 0.1.2 отличает композер от этих редакторов и называет конкретную проверку. Старый и незавершённый ответ по-прежнему не команда.
- ✅ 0.1.2 в обычном Chrome: hello в inbox, pin M_1, документ Chrome, событий 0. Исторические ответы не записаны. Native host отвечает `delivery disabled` и не остаётся процессом.
- 📍 Bridge перезапущен штатно, PID после 03:13, источник `extension`. Опрос: observing false, baseline не нужен, anchor null, live_available false. Floor 1826 и старый state не переписывались. Пока выбран этот источник, список чатов не ходит в служебный Chrome.
- 🧪 Локальный тест новой команды: запись `captured`, доставка выключена, без Live GO шлюз `offline_only` и Cursor не вызывается.
- 🚫 В Cursor ничего не отправлялось. Commit/push нет. Live GO нет.

### Очередь — расширение, старое наблюдение остановлено — 2026-11-24
- ⏸ Дальше не чинить DOM-якорь `811bad87-…`, не удлинять прокрутку истории и не сверять/переписывать `network_floor.json`. Серверные 1826 id и старый Anchor остаются как есть.
- 🎯 Источник автопередачи — `experiments/chrome_handoff`: обычный Chrome → Native Messaging → `dispatch_once` → Cursor. Опрос вызывает доставку только при уже включённой одной автоотправке. Без неё `dispatch_once` не вызывается. Live GO нет.
- 🚫 Проектную задачу не менять. Отправок, ARM, commit/push нет.

### Stop только в выбранном чате — 2026-11-24
- 📍 `cursor_open_script` больше не считает занятым всё окно Cursor. `busy` только если Stop / «Остановить» внутри панели выбранного pin.
- 🎯 Чужой Stop не блокирует открытие «Bridge test». Stop в самом выбранном чате по-прежнему запрещает клик. Черновик в любом Prompt по-прежнему запрещает переключение.
- 🧪 `tests/test_cursor_chat_open.py`, `tests/test_automatic_cursor.py`: 36 passed. Процесс, запущенный в 02:07, новее файла правки. Живое чтение после этого дало `panel_not_found`, не `busy`. Floor, разрешение и отправки не менялись. Commit/push нет.

### M_1 — адресное восстановление по GO, без отправок — 2026-11-23
- Перед восстановлением /json/list: 0 page targets; service_tab=unconfirmed с 14:08:49, сохранённый GPT pin/URL M_1 неизменны. Chrome PID 16444 работает с 14:08:51; teardown Bridge в 16:05:22 записал skip/not-owned. Почему исчез прежний target, исторические данные не доказывают; повторное успешное восстановление с последующим закрытием тоже не доказано.
- Существующая recover_missing_service_tab(consent=True) после проверки пустоты создала ровно 1 target 04BCB0FD13B6A9FD3DD7157675745CBB; точные URL/pin проверены до сохранения service_tab=owned. selection (включая прежний target), pin/floor/baseline/операции/Cursor binding/send journal не менялись. Контрольные суммы защищённых файлов совпали. Checkpoint: work/checkpoints/m1-recovery-20261123/.
- Прямой production DOM probe: ok=true, pin=0000c003-0000-4000-8000-00000000c003, auth_required=false, unavailable=false, streaming=false, navigation_idle=true, draft пуст. Cursor: 1 открытая Bridge test с точным pin 0000c011-0000-4000-8000-00000000c011. Listener/автоотправка не активировались агентом; готовность живого backend после внешнего восстановления не доказана, его каталог может оставаться в памяти до переподключения/рестарта.
- Журнал mini_window PID2076: created/opened/loaded, затем mouse_leave_autohide/hidden; повторного создания/загрузки в этом эпизоде нет. GUI-проверка остановлена: после прежнего Esc auto-review запросил отдельное разрешение, владелец ответил «Пока без управления экраном». Прокрутка/ошибка/кнопка новой сборки на экране не проверены. Код ради недоказанного исчезновения вкладки не менялся; unconfirmed остаётся fail-closed до адресного GO, автоматический повтор не добавлялся.

### UI/стабильность автопередачи — адресные исправления, НЕ Live — 2026-11-23
- Подтверждены: ошибки находились ниже прокручиваемого содержимого; длительные действия блокировали кнопки без пояснения; mini после RPC ждала 1-секундного чтения кэша и могла применить запоздалый снимок collapsed. Ошибки/статус вынесены наверх; добавлена обратная связь с длительностью; mini немедленно читает общий кэш после RPC и отвергает снимки до действия. Observer/передача не дублируются.
- Cursor picker: stale выбранный target мог давать дополнительный option при том же native pin. Общая функция отображения использует единственное совпадение pin; разные ID и неоднозначные окна не объединяет, подписывает ID/target. Живое read-only чтение 9226: одна Bridge test, pin 0000c011-0000-4000-8000-00000000c011, target 756ED00E45CA46AB57CF7326DBD38A76, available=true. Историческое происхождение дубля не доказано.
- Mini ограничена высотой viewport, прокручивается только содержимое; ошибки остаются сверху. Есть штатный mouse-leave auto-hide через 1 с; исторический restart backend/WebView2 не доказан. Добавлены mini_window create/load/open/hide/autohide + PID/revision в существующий desktop_events, не send journal; counters в read-only snapshot.
- Проверки: 173 Python PASS (142 route/window/diagnostics + 31 preferences/lifetime), 123 React PASS (mini/main/selector/App), tsc + Vite PASS; dist index-aNnGh7V3.js. Настоящая Windows/WebView2-приёмка новой сборки ещё не проводилась; read-only CDP-проверка Cursor выполнена без открытия/вставки/Send.
- Последняя сохранённая ошибка подключения catalog_open/ValueError заняла 0.046 с: это отказ, не доказательство долгого подключения или ускорения. Реальные GUI-исчезновения/геометрия после обновления и длительные подключения ещё требуют пользовательской проверки; живой процесс НЕ перезапускался. Checkpoint: work/checkpoints/ui-stability-20261123-153825/. Защищённые файлы, расширение, проектный маршрут не менялись; Live/ARM/commit/push нет.

### Экспериментальное MV3-расширение — офлайн-прототип, НЕ Live — 2026-11-23
- По новому GO владельца adaptive polling поставлен на паузу. Его полный текущий WIP сохранён в work/checkpoints/adaptive-paused-20261123-142713/. Основные файлы и затронутые регрессии возвращены к рабочему состоянию до adaptive по checkpoint work/checkpoints/adaptive-poll-20261123-142244/; другие WIP не сбрасывались. Adaptive не принят/не закончен. Живой процесс не перезапускался.
- Изолированный пакет experiments/chrome_handoff/: Manifest V3, activeTab + scripting + storage + nativeMessaging, без broad host permissions, автоматических content scripts, HTTP/API клиента или внешнего сервера. Явный выбор только конкретного GPT /c/pin; MutationObserver, seed всех старых native IDs, anchor continuity, лично наблюдаемый in_progress → complete + 300 мс стабильного текста. Нет этих DOM-признаков/порядка — блокировка, не догадка. Popup Stop останавливает observer/отзывает lease; reload/новый документ требуют новой lease и baseline.
- Worker проверяет sender extension ID, URL/pin, tab, frame=0, documentId и active lifecycle. SHA-256 точного UTF-8, persistent native dedupe по pin/response ID, одноразовая IPC-доставка без повторов. Native host stdio ограничен точным allowed_origin/фиксированным pin/lease; только capture в отдельный experimental-inbox.sqlite3, 128 событий/20KB текст/128KB кадр. Не умеет ARM, Cursor или произвольные команды. Native Messaging не является защитой от вредоносного ПО того же Windows-пользователя; это явно описано.
- bridge_gate.py НЕ зарегистрирован в DesktopService/RPC/observer. По умолчанию offline_only. В тестируемой границе требуются отдельный Live GO и точное одобрение event ID, existing one-shot claim/redeem/Stop, подтверждённый GPT pin/floor (ID не был увиден резервным маршрутом), отсутствие основного journal pending/uncertain и существующего polling/Anchor observer, актуальная source lease и Cursor verify. До внешнего действия durable pending; после ошибки/restart повтор не допускается. Главные pin/floor/baseline/journal/Cursor bindings не пишутся.
- Метки: observed DOM complete (НЕ серверное время GPT), extension detected, native received, Bridge consume, delivery returned; существующий Cursor sender может писать Send ACK. Нет утверждения об измерении реальной задержки до Live.
- 129 offline PASS: 26 новых extension/native/gate + 103 прежних sender/server/observer/window/diagnostics. Последний полный прогон PASS; один предшествующий общий прогон упал на старой 60-мс thread timing-проверке окна (127 PASS), оконный код ради этого не менялся. Python native host дополнительно проверен как реальный framed subprocess; JS Tracker/DOM/worker — фикстуры/jsdom/mock Chrome, не настоящая установка браузера.
- Инструкция: experiments/chrome_handoff/README.md. prepare_install.py лишь создаёт host manifest/.cmd/config/.reg в выбранном work-каталоге; расширение/реестр агентом НЕ устанавливались. Обычный Chrome не читался. До Live: реальная DOM/read-only приёмка, проверка запуска native host браузером, явное подключение источника в существующем backend и согласованный dedupe-переход обратно на резерв. Сейчас новый источник не отправляет ничего, старый маршрут остаётся единственным рабочим исполнителем. Live/E2E/ARM/commit/push нет.

### Задержка двух успешных автопередач — измеримость и адресная оптимизация — 2026-11-23
- Проверены маркеры 7caa6d79b58242ffa1ba73b8d83e69ac и e4c9082a71d64b6fa518c3029d7eb054. В desktop_events/state/result-файлах Bridge маркеров и времён этапов нет; автоматический CDP-путь не добавлял попытки в старый send journal (там 14 записей, последние от 16 ноября). Очереди задач на этом пути нет: dispatch синхронный; Cursor-чат при доставке не открывается заново, открытие — этап явного выбора. Точную длительность GPT finish → server seen → stable → Send задним числом установить нельзя.
- Оба user/assistant-маркера подтверждены в Cursor transcript выбранного Bridge test (строки 22/23 и 25/26). Hook-журнал Cursor: готовый первый ответ уже передан afterAgentResponse в 2026-11-23 01:48:02.393 +05, второй — 01:53:50.070 +05. До завершения stop-хука затем прошло 7.091 с и 5.352 с. Исполнение самих TTS-хуков: 6.046+0.994 с / 4.402+0.896 с; остаток — межэтапный overhead. Это ПОСЛЕ готового ответа, не доставка Bridge и не время генерации модели. Hooks не менялись. Логи: AppData/Roaming/Cursor/logs/20261123T004940/window1_wb1/output_20261123T005114/cursor.hooks.workspaceId-f48869d227ad0d2432bbde0e8b7d79aa.log.
- Константы кода, не реальные замеры двух прогонов: server cadence 5 с после завершения fetch + ожидание очередного poll; host wait 1.5 с после poll; Cursor settle 0.55 с. Задержки HTTP, двух проверок стабильности, CDP и генерации Cursor отдельно ещё не измерены. Частота HTTP, Retry-After/backoff и stable-правила не менялись.
- Исправлен доказанный порядок работы: периодический каталог/sidebars пульта читался ПЕРЕД observer; теперь observer идёт первым, каталог продолжает обновляться с прежней частотой. Offline clock-test: при задержке каталога 4 с проверка нового задания происходит на t=0 вместо t=4. Это искусственный замер, реальный выигрыш не объявляется; в collapsed-режиме каталожного ожидания и раньше не было.
- Добавлены узкие automatic_timing в существующий DesktopEvents, UTC timestamp + monotonic + native message ID, без текста/токенов: server_seen(fetch/dom duration), stable_ready(floor duration), dispatch_begin, cursor_verified, cursor_connected, cursor_inserted, cursor_settled, cursor_send_ack, cursor_delivery_end. При 429 — server_rate_limited. Ошибка telemetry sink не влияет на доставку и не вызывает повтор; источник/исполнитель/согласие/дубликаты не менялись. Время завершения GPT честно остаётся неизвестным, пока нет достоверной отметки источника.
- 103 адресных Python-теста PASS, включая порядок observer/catalog, redaction/correlation, отказ diagnostic sink, Stop/повторы/429/stable. Frontend не менялся, сборка не требуется. Откат: work/checkpoints/delivery-timing-20261123-015819/. Живой процесс не перезапускался, HTTP/CDP live-запросов и отправок в этом аудите не было, разрешения не включались, commit/push нет. Следующий шаг — отдельно разрешённый запуск на новом коде и один замер с этими метками; ускорение реального E2E пока НЕ доказано.

### Адресное восстановление M_1 — выполнено без Listener/Send — 2026-11-23
- Перед восстановлением /json/list пуст; CDP принадлежит .chrome-bridge, service_tab=unconfirmed. Код сохранял unconfirmed до createTarget и затем блокировал повтор; первоначальная ошибка самого RPC в доступных логах не сохранена. Путь каталога также не учитывал браузер без окон, в отличие от уже существующего windowless launcher.
- _create_service_tab использует тот же Target.createTarget, при отсутствии page — newWindow=true/windowState=minimized/background=true/focus=false. owned записывается только после появления точного target/URL/pin в /json/list. Потеря ACK/неверный URL не дают owned или автоматический повтор.
- recover_missing_service_tab требует отдельный consent=True, проверенный Bridge-профиль, сохранённый pin и отсутствие ЛЮБЫХ page targets перед созданием; при изменении каталога за время операции запись запрещена. Старые unconfirmed автоматически не сбрасываются. Метод не включён в observer/poll и не запускает Listener.
- Выполнен один createTarget с разрешения владельца. Target 13DCAF2EC83131BFFE6E8EC722CE97E2, URL выбранного чата (ID не публикуется). Подтверждена ровно одна page; browser_ui/service_worker не считаются дублями. Сохранён только service_tab. Каталог кроме service_tab, floor/state/journal/Cursor selection проверены на неизменность. Резервная копия каталога: work/checkpoints/m1-recovery-20261123/.
- Офлайн-регрессии: успешное восстановление, запрет повторного создания, отсутствие consent, существующая about:blank, потеря ACK и отказ при неверном URL. Живой Bridge не перезапускался; старый каталог может оставаться в его памяти. Network Listener не запускался, его готовность НЕ подтверждена. После восстановления никаких следующих этапов или Live E2E. Commit/push нет.

### Открытие выбранного Cursor-чата — код + реальный CDP без Send — 2026-11-22
- Причина: choose_cursor/AutomaticCursor проверяли уже смонтированные панели, но не открывали строку сайдбара. Реальный Prompt был empty-state-draft, Bridge test присутствовал только в списке; этот отказ был правильным.
- В AutomaticCursor явный select открывает неактивный локальный чат одним DOM click по точному data-sidebar-file-drop-agent-id; затем bounded polling подтверждает ровно один Prompt с точным editor-agent-id через существующий cursorRecipients. Общий poll/verify/delivery сами чаты не переключают. Несколько панелей выбранного pin, чужой ID, пустая панель, busy и сохранённый черновик дают отказ без вставки/Send. При таймауте ответа на click — только read-only сверка, не повторный click.
- selectable отделён от available: существующий список в основном UI и пульте позволяет выбрать неоткрытый локальный чат; прежняя кнопка обновления для неподтверждённого сохранённого выбора предлагает «Открыть выбранный чат Cursor» через тот же RPC. Устаревший target разрешается только по единственному точному сохранённому pin. Сбой не сохраняет новый выбор и не оставляет прежнюю готовность. _busy защищает этап открытия от доставки.
- Реальная проверка: единственная строка Bridge test, pin 0000c011-0000-4000-8000-00000000c011. Первый click открыл чат, но ACK Runtime.evaluate превысил 3 с; следующий read без клика подтвердил пустой Prompt/его shell. После адресного исправления таймаута финальные production roster/probe: active=1, ok=true, точный pin. Foreground не менялся. Контрольные хеши saved selection, GPT catalog, network_floor, state и journal не изменились. Вставок, Send, разрешений, CLI и перезапуска Bridge не было.
- Offline: 87 Python passed (cursor_chat_open/automatic_cursor/auto_transfer_chats), 67 React passed (TransferMini/AutoTransferLivePanel). Build PASS: index-D0QKpDkT.js. Полный повтор открытия из empty-state после последнего исправления ACK не проводился; ветка lost ACK проверена offline и реальным последующим read. Код/UI попадут в основной процесс после отдельно разрешённого перезапуска. E2E не запускался, commit/push нет.

### HTTP 429 conversation_sync — offline, замер интервалов ожидает GO — 2026-11-22
- HTTP-статус и Retry-After больше не теряются при чтении auth/session или conversation. После 429 дальнейшие чтения приостановлены по monotonic: Retry-After (секунды / HTTP-дата), иначе 10/20/40/80/160/300 секунд с потолком 300. Серверная задержка не ограничивается этим потолком. После успешного проверенного чтения обычный режим возвращается.
- Диагностика Network Listener показывает rate_limited и следующую разрешённую попытку (UTC). Пауза сохраняется при восстановлении listener в том же pair; floor, pin, journal и защита дублей не сбрасываются. Отдельных запросов или сессий нет. Текущий процесс не перезапускался.
- Offline: conversation_sync + network_listener + auto_transfer_diagnostics — 63 passed; в том числе JS fetch с fake 429 на обоих endpoints, Retry-After, потолок, восстановление, отсутствие чтений во время паузы и повторного кандидата после release. Расширенный прогон с acp_pair/network_stream прерван после остановки прогресса, PASS ему не присваивается.
- Для нового запроса о скорости: 256 desktop_events.jsonl не содержат HTTP-опросов/429/Retry-After. connection_diagnostic.json и auto_transfer_cdp/state.json не содержат заголовков и длительности fetch. Старый код задавал 5 секунд между началами чтений; теперь обычная пауза отсчитывается после окончания чтения. Фактические успехи/ошибки, длительности и минимальный устойчивый интервал НЕ измерены.
- Живые интервалы 10/7/5/3 с НЕ проверялись: нужен отдельный GO и отсутствие конкурирующего опроса. Начать с 10 с как эксперимента, не как доказанно безопасного режима; при первом 429 остановиться. Адаптация вниз допустима только по будущим измерениям. Никаких отправок, разрешений, commit/push.

### Разбор @cursor — одна обёртка `<escape>` — 2026-11-22
- 📍 Короткий ответ в дереве начинается ровно с `<escape>@cursor` и перевода строки. Видимый узел заканчивается одним `</escape>`. Из-за префикса команда не считалась командой, опрос оставался `synced`.
- 🎯 Снимается только эта пара тегов, и только если внутри канонический заголовок `@cursor`. Закрывающий тег в текст для Cursor не входит. Чужой префикс и `@cursor` внутри длинного ответа не команда.
- 🧪 `tests/test_conversation_sync.py`, `tests/test_network_listener.py`. Live E2E нет. Floor, разрешение и процесс не менялись. Commit/push нет.

### Серверный опрос — повторный fetch больше не стирает стабильность — 2026-11-22
- 📍 `_server_candidate` обнулял `_server_stable` перед `note_server` на каждом новом чтении. Медленный fetch длиннее 5 с делал каждый опрос первым, ворота оставались `unstable`, `dispatch_automatic` не вызывался.
- 🎯 Сброс убран. Первый свежий опрос нового `@cursor` по-прежнему `unstable`. Второй такой же отчёт даёт кандидата. Другой id или текст начинают проверку заново. Ошибка чтения, чужой pin и нецелое дерево кандидата не дают.
- 🧪 `tests/test_network_listener.py` и `tests/test_conversation_sync.py`: 32 passed. Живой процесс не перезапускался. Разрешение не включалось. Commit/push нет.
- ⬜ Чтобы проверка попала в работающий Bridge, нужен штатный перезапуск. До него текущий процесс ведёт себя по-старому.

### Опрос пульта — Cursor не ждёт чтение GPT — 2026-11-21
- 📍 `poll_once` публиковал Cursor только после `get_auto_transfer_live_state`. Тот вызов держит чтение GPT в `CdpEndpoint.read`: фокус страницы шёл с дефолтом CDP 20 с.
- 🎯 Статус Cursor пишется в снимок до чтения GPT. Опрос статуса передаёт в это чтение тот же бюджет 2 с, что уже есть у восстановления истории. `read()` без бюджета, отправка и подключение остаются на 20 с. Нового потока нет.
- 🧪 `tests/test_transfer_window.py`: медленный GPT не мешает `same_chat`; таймаут чтения не стирает его. Live E2E нет. Commit/push нет.

### Диагностика автоматического пути — снимок, не новая подсистема — 2026-11-21
- 📍 Тот же текст `copy_auto_transfer_diagnostics`. Блок «Автоматический путь» читает живые объекты: listener, floor, последний успешный опрос сервера, Cursor (`reason` / `verified` / `available` / `pin_confirmed`), режим автоотправки, этап и результат доставки.
- 🎯 Нет объекта — `unknown`. Увиденные `false` и `none` не подменяются. TCP-сокеты в снимок не входят. `on` в снимке подписан `continuous`; само разрешение не меняется.
- 🧪 Offline: `tests/test_auto_transfer_diagnostics.py`. Отправка, pin, floor, baseline и journal не менялись. Live E2E нет. Commit/push нет.
- 👀 Готовность по одному снимку: `active=true`, `ready=true`, `error=none`, `floor=true`, метка времени опроса, `ошибка=none`, `reason=same_chat`, `verified=true`, `available=true`, `pin_confirmed=true`, mode известен, этап и результат не `unknown`. Любой `unknown` — не доказано.

### Пульт — один M_1 и ширина списка Cursor — 2026-11-21
- ✅ Один pin GPT больше не рисуется второй строкой «ожидает проверки», когда сохранённый target вкладки уже другой. Кнопка привязки по-прежнему шлёт сохранённый ключ.
- 👀 Список «Чат Cursor для автоотправки» читает только видимые строки сайдбара Cursor (`[data-sidebar-file-drop-agent-id]`). Свёрнутые группы, строки вне экрана и side-chat в него не попадают. Облачные `bc-*` видны, но выключены. Полный каталог проектов не доделывался.
- ✅ `<select>` больше не растягивает пульт по самой длинной строке. Размер панели 330×420, сетка 256px и диалог 90vw не менялись.
- 🧪 `TransferMini` и `AutoTransferLivePanel`: 66 passed. Сборка `dist/assets/index-Dw49PENc.js`. Открытое окно подхватит её после следующего запуска. Commit/push нет.

### Сервер чата — ответы из обычного Chrome, offline — 2026-11-21
- 📍 Служебная вкладка `:9222` читает тот же `/backend-api/conversation/{pin}` своей сессией. Токен остаётся в странице. В Python приходят id и только готовые ответы assistant, которые начинаются с `@`.
- 🎯 Первый целый снимок — старые сообщения. Дальше уходит один стабильный завершённый `@cursor`, которого не было в снимке. Повтор после refresh, reconnect и рестарта закрыт файлом `network_floor.json` (только id). Pin, baseline и journal не пишутся.
- 🧪 Offline: `tests/test_conversation_sync.py` и серверные проверки в `tests/test_network_listener.py`. Живой E2E не запускался. Автоотправка не включалась. Commit/push нет.
- ⬜ Для одного Live E2E: перезапуск Bridge на этом коде, слушатель M_1, в Cursor выбрать живой «Bridge test · Доступен в Cursor», затем отдельное одно разрешение. Пока target в `automatic_cursor.json` старый, отправка в Cursor не подтверждена.

### Network Listener — SSE/CDP исправления, offline — 2026-11-21
- Подтверждение Network.enable обязательно до feed_ready; команды streamResourceContent сопоставляются по command ID с requestId. bufferedData проходит перед накопленными dataReceived. Ошибки настройки потока закрывают feed, без повторной отправки.
- SSE собирается по requestId с incremental UTF-8. Native ID извлекается из разобранного message_marker/first, не из произвольного UUID в тексте. Буфер 1 MiB, до 16 активных потоков; до 256 marker ID на запрос и 4096 на listening session. Завершение/ошибка освобождает буфер, переполнение блокирует запрос.
- Диагностика содержит числа POST/SSE/marker/DOM/dispatch/delivery, DOM gate и результат доставки; текст, headers, tokens не записываются. ERR_ABORTED сам не доказывает завершение: уже подтверждённый marker требует прежних двух стабильных completed assistant DOM-чтений.
- Offline 225 PASS на полном выбранном наборе, затем 140 адресных PASS после последних ограничений и диагностики (наборы пересекаются). Fake WebSocket проверяет реальные команды feed, bufferedData, ранние chunks, enable/stream errors; разрезы каждого байта включают UTF-8 и CRLF.
- GO только на отдельно разрешённый контролируемый Live E2E со свежим runtime. Реальная SSE-схема текущего ChatGPT и CDP streaming в установленном Chrome пока не подтверждены этим прогоном. Текущее живое одноразовое разрешение не использовалось; Anchor/UI не менялись, commit/push нет.

### Подготовка авто-E2E — готова, разрешение не включено, 2026-11-21 02:11 +05

- ✅ Новый процесс pythonw PID 2748, `launch_react_r2.py`, без `--live-send-confirm`. Live Send DISARMED.
- ✅ Слушатель M_1: две ESTABLISHED от PID 2748 к `:9222`, порты `52595` и `61746`. Вкладка одна, target `57A9503167BDC3EEB92231717109D651`, pin `0000c003-0000-4000-8000-00000000c003`. Диагностика `outcome=connected`, `pin_confirmed`. DOM-граница не доказана, автопуть на неё не опирается.
- ✅ «Bridge test» подтверждён в пульте: pin `0000c011-0000-4000-8000-00000000c011`, target `A91AB3BA5DD4DCA7D43EA5E7692ECE57`, в списке одно совпадение. Файл выбора тот же, хеш `88055817979DF6BD`.
- ✅ В пульте «Автоотправка выключена» и кнопка «Разрешить одну автоотправку». Кнопку не нажимали.
- 🟡 `auto_transfer_chats.json` хеш `B5C671990A1646D4`: selection смотрит на живую вкладку. Pin тот же. Baseline `63A02117CFA11AE6` и journal 36864 байт / 2026-11-16 18:46 не менялись.
- 🚫 Сообщений не было. Одноразовое разрешение не включалось. E2E не запускался. Commit/push нет.

### Автоотправка закрыта разрешением — код, живой процесс ещё старый, 2026-11-21 00:25 +05

- ✅ `deliver_auto` берёт разрешение до CDP-вставки. По умолчанию DISARMED: вставки нет. Одна явная попытка сгорает до Send и снова выключает отправку. Повтор того же id и второй новый `@cursor` не уходят. Stop гасит и разовое, и постоянное разрешение. Неизвестный CDP не повторяет попытку. Перезапуск начинает с выключенной отправки. Preview на этом пути нет. Live Send флаг не включается.
- ✅ Постоянный режим есть только как явный вызов `arm_automatic_send` на сервисе, в JavaScript его нет. В пульте кнопка «Разрешить одну автоотправку» и Stop.
- 🧪 Offline: пять Python-наборов 127 passed. UI vitest 142 passed. Сборка `dist/assets/index-DGXu18Ct.js`. Живые chats `F0F62A40C55E73C0`, cursor choice `88055817979DF6BD`, baseline `63A02117CFA11AE6`, journal 36864 байт / 2026-11-16 18:46 не менялись.
- 🚫 Живой pythonw PID 17660 этот код не загрузил. Пока он работает, новый `@cursor` в M_1 всё ещё может уйти в «Bridge test». E2E не запускался. К одному безопасному E2E нужен перезапуск, затем отдельное разрешение одной попытки.

### Подготовка авто-E2E — передача не начата, 2026-11-21 00:09 +05

- ✅ Процесс pythonw PID 17660, `launch_react_r2.py`, без `--live-send-confirm`. Live Send DISARMED.
- ✅ Слушатель M_1: две ESTABLISHED от PID 17660 к `:9222`, порты `51206` и `59046`, держатся. Вкладка одна: `6200FC107FFCE77F7C817758228DC2DC`, pin `0000c003-0000-4000-8000-00000000c003`. Диагностика `outcome=connected`, `pin_confirmed`. DOM-граница по-прежнему `boundary_not_found` — автопуть на неё не опирается.
- ✅ Чат Cursor «Bridge test»: pin `0000c011-0000-4000-8000-00000000c011`, target `A91AB3BA5DD4DCA7D43EA5E7692ECE57`. В живом списке `:9226` такое совпадение ровно одно, статус «Доступен в Cursor». Файл `automatic_cursor.json` записан в 00:08:21, хеш `88055817979DF6BD`.
- 🟡 `auto_transfer_chats.json` хеш `F0F62A40C55E73C0`: selection и `service_tab` смотрят на живую вкладку `6200FC10…`. Pin тот же. Baseline `63A02117CFA11AE6` и journal 36864 байт / 2026-11-16 18:46 не менялись.
- 🚫 Сообщений не было. На тот момент код разрешения ещё не стоял: следующий `@cursor` ушёл бы в «Bridge test».

### Подготовка авто-E2E — ещё не была готова, 2026-11-20 20:54 +05

- ✅ Bridge перезапущен ярлыком: pythonw PID 4644, `launch_react_r2.py`, без `--live-send-confirm`. Live Send DISARMED. Служебный Chrome `:9222` поднялся сам, одна вкладка M_1, pin `0000c003-0000-4000-8000-00000000c003`, тогдашний target `CEC0DE1A67AFA2073C8750951814FA9A`.
- 🟡 `auto_transfer_chats.json` тогда сменил хеш на `19FDF6DC7CAB0066`. Pin тот же. Старый `gpt_target` в selection был `BDE92B23…`.
- ⬜ На тот момент слушатель не был поднят, чат Cursor смотрел на старый target `B110FC26…`.

### Автоотправка в выбранный чат Cursor — offline, 2026-11-20 20:10 +05

- ✅ В пульте и в окне автопередачи есть выбор существующего чата Cursor. Выбор пишется в `automatic_cursor.json` (pin + target + название). GPT pin, baseline и journal этим путём не пишутся.
- ✅ При старте пары и при первом показе состояния сохранённый pin+target сверяется со списком Cursor. Тот же чат ровно один — можно отправлять. Нет чата, другой target или два совпадения — никуда.
- ✅ `deliver_auto` вставляет текст в composer и жмёт Send через CDP `:9226` внутри `background_page`. Один `@cursor` — одна попытка. Неизвестный результат и Stop после вставки не повторяют отправку. Preview на этом пути не создаётся.
- 🧪 Offline: `tests/test_automatic_cursor.py`, `tests/test_network_listener.py`, `tests/test_auto_transfer_cdp.py`, `tests/test_acp_pair.py`, `tests/test_gpt_rebind.py` — 118 passed. UI vitest: мини-пульт 17 и окно автопередачи 47, все зелёные. Сборка `dist/assets/index-CgLE9r0v.js` содержит «Чат Cursor для автоотправки». Живые chats `E4A3FECD8AA2941F`, state `63A02117CFA11AE6`, journal 36864 байт / 2026-11-16 18:46 не менялись. `automatic_cursor.json` в живом state нет. CDP, Live Send и E2E не запускались.
- ⬜ До одного живого E2E: отдельный GO, перезапуск Bridge со свежим кодом, выбранный чат всё ещё открыт в Cursor `:9226`. Сейчас Live Send DISARMED, процесс со старым кодом не перезапускался.

### Автоматическая передача GPT → Cursor — offline, 2026-11-20 18:55 +05

- ✅ Основной Network-путь больше не создаёт Preview и не ждёт разрешение. Новый завершённый `@cursor` один раз отдаёт текст после метки в `deliver_auto` выбранного фонового чата. Повтор того же id не отправляется. Нет чата, пустой pin или `available` не True — никуда не отправляется, и этот id потом не всплывает. Stop (`cancel`) до стабильного чтения отправку не делает и снимает observing.
- ✅ Старый Preview остаётся за `preview_test_mode` и на DOM-anchor, когда Network Listener выключен. Живой процесс его не включает.
- 🧪 `tests/test_network_listener.py`: 24 passed. Pin, `state.json` и journal в этих прогонах временные; живые файлы не писались. Реальной отправки, Cursor и ACP не было.
- ⬜ Мешает живому автомату: чат Cursor выбирается только в памяти процесса (`select_automatic_cursor`), UI и перезапуск его не сохраняют. Реального фонового отправителя в composer Cursor нет: `deliver_auto` — шов для теста, не `agent -p` и не CDP paste. Живой Bridge всё ещё старый процесс и эту ветку не загрузил.

### Сборка UI и штатный перезапуск — 2026-11-20 16:35 +05

- ✅ Сборка `desktop_ui`: `npm run build` и vitest, 9 файлов / 140 тестов. В `dist/assets/index-DhCS6GTz.js` строка «Отменить Preview» есть (мини-пульт и окно автопередачи). Кнопка рисуется только пока есть Preview.
- ✅ Старый процесс закрыт треем → «Выход», без taskkill. Служебный Chrome `:9222` PID 4544 не закрывался. Новый процесс — ярлык `Bridge.lnk`, pythonw PID 1848, `launch_react_r2.py`. Live Send DISARMED. Cursor/ACP и grant не запускались.
- ✅ Pin M_1 `0000c003-0000-4000-8000-00000000c003`, target `BDE92B232982EBCA6A33EE2910743A16`. Хеши те же: chats `E4A3FECD8AA2941F`, state `63A02117CFA11AE6`, journal `C78DCF3DFD855064`. В пульте: CDP доступен, pin подтверждён, M_1 открыт, «Новой задачи нет». Старого `preview-only` нет, нового Preview нет. Слот свободен.
- ✅ Network Listener поднят одним нажатием «Подключить наблюдение» в 17:35 +05. Это `auto_connect` того же pin/target, не новая граница. Две ESTABLISHED CDP от PID 1848 к `:9222` держатся: локальные порты `64833` и `53034`. Старый anchor `811bad87-…` на диске тот же и Network-режим не закрывает: при живом listener опрос идёт в `_observe_network` и anchor-окно не читает.
- 👀 Сам при запуске listener не встаёт: ярлык не создаёт ACP-пару. Кнопка «Автопередача» при живом мини-окне только показывает пульт. Пульт опрашивает состояние и сам `auto_connect` не вызывает. Пара и `Network.enable` появляются только после этого нажатия.
- 🟡 На основном окне бейдж «Подключение требует внимания» — это неготовый planning при DISARMED, рядом пилюля «GPT: подключён». Ошибки подключения M_1 нет.
- 🚫 E2E, commit и push не делались.

### Отмена ожидающего Preview — код на диске, 2026-11-20 15:10 +05

- ✅ RPC `cancel_acp_pair_preview(operation_id)` снимает только `engine.preview` с тем же id. Идущая передача, grant, Stop пары, Listener, pin, baseline, journal и `state.json` не трогаются. Id отменённого сообщения не создаёт Preview снова; следующая новая генерация — новый `operation_id`.
- ✅ Кнопка «Отменить Preview» рядом с «Разрешить одну передачу» в мини-пульте и в окне автопередачи. «Разрешить» по-прежнему не шлёт само.
- ✅ Живой процесс перезапущен штатно (см. блок выше). Старый Preview из памяти процесса ушёл вместе с ним. Кнопку «Отменить Preview» на экране не нажимали: слот уже пуст, кнопки нет.

### Дальше: новый diagnostic Preview → одна передача Cursor — план, 2026-11-20 14:37 +05

- 🎯 Не слать текущий Preview `preview-only, не выполнять`. Сначала снять его: пока `engine.preview` занят, Network новый Preview не создаёт. В мини-пульте кнопки отмены нет; «Подключить наблюдение» не трогать.
- 🎯 Новый assistant `@cursor` только в `:9222` / M_1. Тело — канон `diagnostic_expected`: `Ответь ровно одной строкой: BRIDGE_OK 7b3e9c1a4d6f2085e0a19b74c8d2f356` (не `BRIDGE_E2E_OK`: код сверяет только `BRIDGE_OK` + 32 hex).
- ⬜ После нового `operation_id` — отдельный GO на ровно одну `start_acp_pair_live`. Ответ остаётся в Bridge (`local_result_delivery`), в GPT не возвращается.
- 🟡 Кнопка «Разрешить» в пульте сейчас завязана на DOM-границу (`observer_ready` / `live_available` при `ordering_status==ready`). RPC `authorize()` границу не требует. До клика решить: серая кнопка vs точечно разрешить Network-preview без «наблюдения с конца».
- 🔒 Пока ничего не нажато и не отправлено.

### GPT → Network → Preview после restore — PASS, 2026-11-20 14:35 +05

- ✅ Новая генерация assistant `@cursor` / тело `preview-only, не выполнять` в служебном Chrome `:9222`, вкладка M_1 pin `0000c003-…c003`, target `BDE92B23…`. Listener: два CDP. DOM-id assistant `6a8c1c2b-c213-4c9f-b63a-41d04358bba7`.
- ✅ Мини-пульт: pin подтверждён, CDP доступен, в задаче тело Preview, кнопка «Разрешить одну передачу» есть. Это объект `preview`, не старый DOM.
- 🟡 Строка статуса всё ещё «Граница пока не найдена · Bridge повторит проверку» (`boundary_retry_pending`) — DOM-граница unproven, Network Preview от этого не зависит.
- 🚫 Live Send / Cursor / «Подключить наблюдение» не трогались. Обычный Chrome с тем же URL M_1 Preview не даёт.

### Штатное подключение M_1 — PASS, 2026-11-20 14:17 +05

- ✅ Служебный Chrome `:9222` запущен `open_gpt(auto_start)` / `start_bridge_chrome`. Одна вкладка M_1, conversation ID = pin `0000c003-0000-4000-8000-00000000c003`. Чужой Chrome не закрывался.
- ✅ Ярлык `Bridge.lnk`. Привязка target `BDE92B232982EBCA6A33EE2910743A16`. Pin, `state.json` и journal побайтно те же. Network Listener: два ESTABLISHED CDP от Bridge PID 23776 к `:9222`. Live Send DISARMED. Отправок не было.
- 🟡 В пульте граница в DOM `не найдена` / порядок unproven. Наблюдение с конца не нажималось.

### Привязка M_1 после перезапуска Chrome — FAIL, 2026-11-20 14:10 +05

- 🚫 Служебный Chrome `:9222` не слушает порт. Запущен только обычный Chrome без `--remote-debugging-port`. Процесса Bridge нет. Новую вкладку и conversation ID прочитать нельзя, штатный `rebind_source` не вызывался.
- 👀 На диске pin M_1 `0000c003-0000-4000-8000-00000000c003` и target `9B218518E1D5A86D25A8B452455127C2`. Target из GO (`CE682338…`, `7592D414…`) в выборе нет. Pin, baseline и journal не менялись. Network Listener не подключён. Live Send DISARMED.

### Network Listener — разбор FAIL E2E — 2026-11-20

- 🎯 Цепочка: `POST /backend-api/f/conversation` → chunk с `message_marker` и `first` → id остаётся в наборе → снимок DOM → один stable assistant `@cursor` → Preview.
- ❌ Живой ответ `19f103ff-d9c5-440b-a422-0eb8edf2607e` Preview не дал. Код не стирает id, если строки ещё нет в DOM: сбрасывается только пара одинаковых чтений. На каком затворе остановился тот опрос, процесс не записал.
- 🟡 Снимок и отчёт теперь показывают затвор без текста: `no_marker`, `absent`, `streaming`, `not_one`, `incomplete`, `not_assistant`, `not_addressed`, `unstable`, `preview`, и `source_error`, если опрос не дошёл до DOM. Старый ответ новой генерацией не считается. Роль, complete и стабильность текста прежние.
- 🟡 Привязка M_1 после смены вкладки: pin `0000c003-0000-4000-8000-00000000c003` и target `9B218518E1D5A86D25A8B452455127C2` совпадают с единственной вкладкой, URL тот же. Старые target `CE682338…` и `7592D414…` уже не выбраны. Baseline и журнал не менялись. Граница в текущем DOM `unproven`, поэтому штатный `rebind_source` не переносит наблюдение и новую границу не пишет. Network Listener не подключён. Live Send выключен. Live Preview не запускался.

### Изолированная очередь GitHub Issues — 2026-11-19

- Эксперимент `python -m cli_dispatcher.github_issue_probe --repo OWNER/REPO --wait 120` проверяет приватность репозитория и доступность Issues, затем печатает свежий диагностический заголовок и тело. Bridge опрашивает GitHub REST только методом GET. Открытый Issue с точным маркером и командой `@cursor` создаёт локальный JSON-preview с задержкой от `created_at` до обнаружения. Pull request и любое другое тело отбрасываются.
- В `data/github_issue_probe.sqlite3` запись создаётся один раз по ID репозитория и Issue. Повторный запуск с `--marker <маркер>` проверяет тот же Issue с тем же хранилищем. Консольный preview использует общий разбор команды, но у него нет допуска на передачу. Модуль не запускает исполнителя и не подключается к CDP.
- Офлайн прошли 50 адресных Python-тестов, включая 10 проверок эксперимента. Для одной живой проверки нужны приватный `OWNER/REPO` с Issues, fine-grained токен Bridge только для этого репозитория с `Issues: Read` и `Metadata: Read`, а также согласие на создание одного диагностического Issue. Если его публикует инструмент GPT, ему нужен отдельный доступ `Issues: Write`. Токен Bridge вводится в скрытом приглашении терминала или передаётся процессу через `BRIDGE_GITHUB_ISSUES_TOKEN`. Живых обращений экспериментом не было.

### К2.1 — проверка сигнала начала нового ответа — 2026-11-19

- Согласовано наблюдение через CDP в рамках непрерывного подключения. При подключении видимые сообщения считаются историей. Полностью завершённый ответ ассистента с отдельной первой строкой `@cursor` даёт один preview по паре pin и native ID, если начало замечено в текущем подключении. После разрыва Bridge начинает наблюдение заново и пропускает задания, начало которых пришлось на разрыв. Запуск через `agent -p` требует штатного согласия на конкретную передачу.
- Проверка на JSDOM с `snapshot_js('chatgpt')` сравнила создание нового узла и монтирование существовавшего до запуска узла с теми же native ID. В трёх моделях совпали DOM, снимки и события `MutationObserver`: готовый узел при появлении, переход `streaming` → `complete`, появление и исчезновение глобального Stop. В обоих случаях конец ленты мог быть подтверждён (`at_latest=true`) без флага подгрузки. Это контрпримеры для имеющихся DOM-признаков, а не замер живой генерации ChatGPT.
- Реализация остановлена до получения проверяемого события начала ответа, связанного с конкретным assistant ID и отличимого от повторного монтирования. Сохранён код прежнего наблюдения с baseline, Stop, pin, журналом и защитой от повторов. Новый режим к живой проверке не готов.
- Офлайн прошли 40 адресных Python-тестов и 139 UI-тестов. Текущий UI собран во временную папку, рабочая сборка сохранена. Live Send не включался, отправок и Live E2E не было.

### Явное восстановление наблюдения с конца M_1 — 2026-11-19

- После исчерпания фонового поиска мини-пульт и основное окно предлагают «Начать наблюдение с текущего конца». Подтверждение означает пропуск старых непрочитанных заданий. Штатный RPC проверяет `DISARMED`, точные pin, target и старую границу, владение вкладкой Bridge и отсутствие незавершённой передачи.
- После подтверждения Bridge сам прокручивает служебную вкладку к концу. Перед записью новой границы нужны два совпадающих чтения последнего завершённого сообщения. Предыдущий `state.json` сохраняется побайтно в `auto_transfer_cdp/backups/<новый arm ID>.json`. Старые ID продолжают блокировать повторы, а доказательство порядка начинается с нового конца.
- Офлайн проверены отказ без подтверждения, чужая вкладка, незавершённый ответ, ошибочная позиция ленты, снова читаемая старая граница и сбой резервной копии. Старые задания пропускаются, следующее assistant-сообщение с отдельной первой строкой `@cursor` создаёт один preview. 172 адресных Python-теста, 3 проверки DOM конца ленты, 139 UI-тестов и production build `index-CFDFPKSd.js`.
- Живой pin и граница M_1 сохранены. Восстановление в живом M_1 начнётся только после подтверждения владельца в новой сборке. Cursor, отправки и Live E2E не запускались.

### Согласованные статусы и восстановление границы M_1 — 2026-11-19
- Старый пульт рисовал «Подключён · pin ✓» по совпадению pin и «M_1 · недоступен» по отсутствию точного ключа в отдельном кэше списка. Новый снимок пульта согласует выбранную строку по подтверждённому pin/target и отдельно показывает CDP, pin, сохранённую границу и готовность наблюдения. Просроченный снимок снимает готовность.
- Одна попытка поиска раньше исчерпывала бюджет и закрывала повтор до переподключения. Теперь фоновый поиск сначала проверяет конец ленты, переиспользует одну CDP-сессию эмуляции фокуса и повторяется до трёх раз с паузами. Для готовности нужна заново прочитанная строгим парсером прежняя граница. При восстановлении React получает новый снимок без ручного обновления.
- Реальный старый запуск M_1 имел `budget` и 12,34 с наблюдения. В новом процессе со сборкой `index-Oy8u5KsI.js` подтверждены CDP и точный pin, первая попытка заняла 7,14 с и дала `boundary_not_found`. После подгрузки лента выросла до 13,5 тыс. пикселей. Ни сохранённый anchor, ни известное перекрытие в просмотренных фрагментах не появились. Итог живого M_1 — `observer_ready=false`, pin и файл состояния побайтно сохранены, блокировок журнала нет.
- Офлайн: 201 Python в основном прогоне, 77 адресных Python после финальных правок, 61 UI и production build. Живого запуска передачи не было.

### Обнаружение @cursor в M_1 — 2026-11-19
- В привязанной вкладке M_1 сохранённая граница видна. Парсер DOM читает 6 сообщений, три из них от assistant. Маркер `c5ee7361d1ab4a88b09f4f59f540fb74` отсутствовал и при проверке конца доступной ленты. Исходная прокрутка возвращена. Повторное чтение во временной вкладке не подтвердило загрузку сообщений, вкладка закрыта.
- Исправлен регистр заголовка в общем парсере. Отдельная первая строка принимает `@cursor`, `@Cursor` и `@CURSOR` с сохранением точного тела. Офлайн-регрессия проверяет preview нового assistant-сообщения при ненайденном CLI, игнорирование user и сохранение уже прочитанного задания.
- `acp` обозначает режим наблюдения и автопередачи. Выбранная рабочая копия использует `agent -p`. Статусы обнаружения и разрешения передачи раздельны. Pin и граница не менялись, живой Bridge пока работает со старым Python-процессом, реальных отправок не было.
- Прошли 167 адресных Python-тестов и 60 UI-тестов.

### Подготовка одной контролируемой проверки M_1 — 2026-11-19
- Рабочая копия использует `agent -p`. Пульт показывает наличие CLI, готовность конкретного задания к ручному разрешению и подтверждённый результат отдельно.
- Отметка о проверенной передаче требует локально сохранённого результата текущей операции, подтверждённого событием Cursor CLI с кодом выхода 0, и совпадения GPT pin и проекта. Старые результаты без этих данных доступны для просмотра.
- Офлайн проверены точный pin M_1 на имитации CDP, штатный RPC и запуск `agent -p` с подменой процесса, результат, защита от повтора, Stop и восстановление. В живом M_1 граница видна, новых заданий и блокировок журнала нет. Pin, история и выбор проекта совпали побайтно.
- Сборка `index-BgfapzPZ.js` готова. Для одной живой проверки нужен полный перезапуск, подтверждённое наблюдение M_1 и отдельное согласие на свежую диагностическую команду в рабочей копии. Live E2E и отправка пока не выполнялись.
- Прошли 156 адресных Python-тестов, 137 UI-тестов и production build.

### Перепривязка GPT-чата без ремонта — 2026-11-18
- 🎯 Кнопка «Сменить GPT-чат» в пульте автопередачи. Список берётся из уже открытых `/c/…` служебного Chrome `:9222`. Один чат — вопрос «Перейти на …?». Несколько — явный выбор, без случайного. Нет чата — инструкция открыть его в профиле Bridge. Старый список «Сменить чат» остаётся.
- 🔒 Pin пишется только после подтверждения. Проект и cursor-привязка сохраняются. Незавершённая операция и живой worker блокируют смену; черновик в новый чат не копируется. После смены Live Send выключен, пара закрыта, автоподключение само не стартует.
- ✅ Сборка `desktop_ui/dist/assets/index-BuFnAFx2.js`. Bridge запущен ярлыком, процесс `launch_react_r2.py`, Live Send не вооружался. Сохранённый pin не менялся. Панель поверх чужого окна не открывалась. Send и Live E2E нет.

### Последний GPT-чат и повторная проверка истории — 2026-11-18
- «Автопередача» автоматически подхватывает сохранённый GPT-чат и показывает его имя при подключении. Список открывается по кнопке «Сменить чат». При недоказанной границе доступны «Показать Chrome» и «Повторить проверку истории».
- Startup и ACP могут подтвердить точную служебную вкладку во время подгрузки истории при доказанном pin, пустом composer и отсутствии генерации. Готовность наблюдения всё ещё требует прежней проверки порядка. Фоновый поиск учитывает движение прокрутки даже при неизменном списке смонтированных сообщений.
- При проверке живого Main открыта одна вкладка, pin и текст подтверждены. Видны 10 сообщений, история подгружается, сохранённая граница не доказана. Файл состояния побайтно тот же. Приёмка сборки `index-LEdhTbBM.js` после перезапуска ожидается.
- Проверки прошли: 220 Python, 130 React, production build и `git diff --check`.

### Фоновый поиск сохранённой границы — 2026-11-18
- 👀 Зависание: служебный список Main стоит в середине (scrollTop около 3718 из 7543). Строгий снимок обрывается на `message_content_missing`, поэтому ID не доходят до проверки порядка. В DOM 4 native ID, пересечения с 160 сохранёнными нет, tip не виден.
- 🟡 Поиск: не больше 6 шагов и 8 секунд, только своя вкладка, только `scrollTop`, без активации окна. Если текст не смонтирован, читаются одни ID. Стабильный сохранённый ID снова проходит прежнюю проверку порядка. Одна передача из этого не включается.
- 🚫 Новый baseline, journal, tip и отметки не сбрасываются. Send и CLI не запускаются. Если список не догрузился — BLOCKED и «Показать Chrome». Живой процесс этот код ещё не исполняет. Локальная проверка только сдвинула и вернула scrollTop; state и journal побайтно те же. Итог текущего Main: BLOCKED.

### Владение вкладкой при восстановлении Chrome — 2026-11-18
- Launcher сохраняет подтверждение Target.createTarget, привязанное к browser websocket, profile и port. Каталог принимает только target из этого подтверждения и сохраняет собственную запись владения.
- Присвоение вкладки после restart исключительно по URL удалено. Старый target, одна вкладка и совпадение имени не являются доказательством. Без подтверждения — остановка без дубликата.
- Проверка Windows ещё не выполнена. Для неё требуется штатный запуск обновлённого backend/Chrome, созданная старой версией вкладка без подтверждения остаётся недоказанной. После запуска проверить точный Main, одну управляемую вкладку и повторное открытие без дубля; journal/state сверить до/после. READY только по прежней доказанной границе.
- Baseline/pin/journal/согласия не сбрасывались. Реальная навигация/CLI/Send не запускались.

### Восстановление выбранного Main при запуске — 2026-11-18
- Startup теперь использует сохранённый selection.gpt_pin через каталог автопередачи, вместо запуска старого DEFAULT_PIN_HINT при наличии выбора. Только восстановление вкладки, без запуска observer/нового arm/согласия.
- Каталог повторно использует управляемый target; при смене browser websocket допускает уникальное восстановление прежнего управляемого URL с проверкой pin/DOM и отсутствия draft/streaming. Неоднозначность и unconfirmed navigation блокируют повтор.
- Offline: 74 теста startup/catalog/recovery/Chrome connection PASS до дополнительного запрета unconfirmed restart; последний проверяется повторно. Реальная навигация не выполнялась. GO только на отдельно разрешённую проверку восстановления; отсутствие пересечения с baseline остаётся BLOCKED.
- Автоматическое восстановление после аварии Chrome в уже работающем Bridge без повторного запуска ещё требует отдельной проверки контроллера. Изменение startup не доказывает этот сценарий.

### Диагностика Main и Cursor — 2026-11-18
- Read-only чтение настоящего Main: pin совпал, 4 видимых сообщения, 160 известных ID, history_loading=true, order=unproven; DOM 2.234 с. state.json побайтно сохранён. Это отдельный замер, прежние 17.592 с не объясняет.
- connection_metrics сохраняет connection_diagnostic.json отдельно от состояния наблюдения: ID попытки, UTC, monotonic интервалы, счётчики стадий, этап и тип исключения, код причины и признаки готовности. Произвольный текст исключений/чата не сохраняется. Диагностика читает последний файл после restart.
- Пульт показывает обнаружение CLI независимо от engine; при отсутствии подтверждения CLI кнопка передачи закрыта. Source readiness при unproven ложна. Прежние baseline/pin/journal не менялись.
- Offline: 38 Python восстановления/таймингов, затем 18 таймингов/диагностики (наборы пересекаются); 129 React PASS. Build index-DRMJ_5AQ.js. Подготовлен tools/probe_main_readonly.py --state <state.json>: один DOM read, без навигации/observer/CLI, свежий observer_ready не утверждает. Новый helper на production не запускался.
- Следующая read-only проверка допустима. ACP session/load требует отдельного разрешения на запуск runtime: initialize -> load существующего sessionId в прежнем cwd -> проверить ответ -> закрыть. Без session/new/prompt и записи рабочей сессии. Успех load сам по себе не доказывает выполнение задачи.

### Подключение ACP: Cursor и GPT больше не один статус — 2026-11-18
- 🐛 Пульт в фоне писал только «окно не нужно» и мог показать «Готов», не проверив Cursor. Диагностика всегда печатала «режим не вооружает отправку», хотя это штатный запрет, а не причина BLOCKED. `outcome=blocked` у попытки подключения означает другое: вернулся результат без подтверждённого GPT pin или с ошибкой.
- ✅ Строка Cursor теперь: CLI не проверен / не найден / найден, сессия не доказана. Общий «Готов» только если наблюдение GPT готово и живой `session/load` доказан. Файл сессии и `find_agent_cmd` процесс не запускают. Старый receipt baseline не подменяет текущий tip наблюдения.
- 🚫 Live, CLI, Chrome, journal, baseline и pin не трогались. Dist не пересобирался: открытое окно остаётся на прежней сборке.

### Уточнение владельца: справа сразу, вызов по ВСЕМУ выбранному краю
- Пользователь отклонил необходимость искать сохранённый hotspot. По умолчанию пульт docked-right, без кнопки закрепления. Подход к любому месту выбранного края показывает ручку рядом с курсором; курсор не должен попадать в старую маленькую зону. Сам пульт не раскрывается от hover, только от клика.
- mini_window_prefs layout_version=2: старый floating-default переводится в docked-right при загрузке, сохранённые явные docked-left/top/right остаются. Будущее сознательное floating-положение после drag сохраняется как раньше. Ручка transient и не изменяет сохранённое положение панели; уход скрывает её с задержкой.
- Дополнительно закрыт доказанный кодовый пропуск: раскрытая dock-панель ранее никогда не auto-hide при leave. Теперь после ухода — 1s задержка; floating скрывается явно X/⌃. Оконная view_revision запрещает устаревшим hover/auto-hide действиям отменять новый open/hide. Раскрытие ручкой учитывается даже если курсор успел уйти до первого timer tick. Передача/observer/CDP/journal/baseline не менялись.
- Рабочий процесс на read-only проверке: PID 25688 из основной папки, стартовал после dist/module mtimes; mini HWND 527276 был уже hidden, main minimized. Точный загруженный JS-хеш без вмешательства не извлекался. UI-prefs до новой миграции были floating/top/hidden. Рабочий экземпляр не перезапускался и его prefs вручную не правились.
- Предшествующие физические прогоны OS input: floating ⌃/X и docked ⌃ подтверждены до abort внешнего смещения курсора; затем `work/physical-hide-native-44fb8d30/report.json` PASS для оставшегося docked X и leave/hide/reveal/click по 3 краям. Это автоматизированный Win32 input, не ручная приёмка владельца.
- По просьбе владельца запущена ручная приёмка без injected input: `work/manual-hide-63a4a6e3/report.json`. Зафиксированы реальные owner fold, отсутствие окна/ручки вдали, hover, hide ручки после ухода, click reopen и auto-hide панели. Итог NOT_COMPLETED: X не выполнен; сессию прервало новое уточнение UX. Полный PASS ручной приёмки НЕ объявляется.
- Новое поведение «весь край + default right + ручка под курсором» пока проверено offline: 72 адресных теста PASS, React build PASS. Новых GUI-прогонов после уточнения не было. Нужен перезапуск рабочего Bridge для применения; push/Live/CLI/Chrome не запускались. Остальные наработки сохранены.

### Hidden edge handle вместо постоянной плашки — текущая реализация
- Новое требование заменяет persistent tab из предыдущего этапа. Существующий drag-to-edge сохранён; SNAP_DISTANCE_DIP=24. На время полного native drag + завершения snap отключено idle-подтягивание окна к старому dock (UI-only dragging flag), иначе timer мог вернуть окно к прежнему краю до вычисления нового.
- X и collapse сохраняют floating/docked без принудительной пристыковки и немедленно скрывают HWND. Старый UI mode=tab при загрузке трактуется как hidden. Скрытый пульт не материализуется при restart до hover/кнопки/трея; панельное состояние восстанавливается прежним путём. Рабочие prefs не редактировались вручную.
- Hover проверяет только выбранный монитор и небольшой span у сохранённой проекции дока, а не всю длину края. 2 DIP для входа, margin=12 DIP, коридор к ручке, hide delay=0.6s. Hover не раскрывает панель и не пишет prefs; уход скрывает ручку полностью. Один HWND/worker/backend сохраняется. Floating возвращается в исходную позицию; ручка вызова проецируется на последний выбранный край (по умолчанию top).
- Хранение прежнее: mini_window_prefs.json, position=[x,y] физических пикселей (включает смещение вдоль выбранного края), side, docked, mode(panel/hidden). Геометрия ограничивается workarea. Resize не добавлен: 330×420 DIP. Snapshot добавляет только производную UI-подпись mini_placement. React — компактная подпись размещения и tooltip возврата, без side/topmost/move buttons и без анимации.
- Откат до этой задачи: `work/checkpoints/hidden-edge-20261118-001937/`. Изменены только window_behavior.py, transfer_window.py, TransferMini.tsx/style.css, оконные тесты и native harness, MAP/plan. Передача, GPT/CDP/CLI, journal/baseline/observer/согласия/доставка не менялись.
- Offline: 111 Python PASS (включая existing ACP/result-delivery regressions), 129 React PASS, build PASS (`index-BkX76fU-.js`). Покрыты 3 края/4 DPI, отрицательные координаты монитора, ограниченный hotspot, corridor/delay, floating hide, legacy tab migration, восстановление состояния и drag transaction.
- После отдельного разрешения real Win32/WebView2 PASS: `work/hidden-edge-native-0d8acc91/report.json` — top/left/right hotspot, отсутствие ручки вдали, удержание под курсором, задержка и скрытие, React-click раскрывает тот же HWND; main X/minimize независим. Новый процесс PASS в `restart-report.json`: скрытый старт без HWND/ручки, hover восстанавливает сохранённый right-dock без записи prefs. Курсор подавался искусственно в пределах тестового процесса; физическую мышь не двигали.
- Повторный real lifetime smoke PASS: `work/window-lifetime-native-da0e489b/report.json`, оба X/оба minimize, оба скрыты→tray, bounds main, явный Exit; backend.close ровно 1. Ограничения: новый физический drag и физический edge-hover, реальные разные мониторы/DPI не проверялись; backend искусственный. Старый persistent-tab native smoke не является приёмкой нового сценария.
- GO к пользовательской приёмке edge-UX после перезапуска, НЕ разрешение на Live. Chrome/Live/Cursor CLI не запускались, push/commit нет.

### Dock/auto-hide: три края и независимые окна — Windows-проверка пройдена
- После закрытия P0 lifecycle переиспользованы TransferWindowHost/WindowBehavior. Доступны top/left/right: обычный drag корпуса, штатный HTCAPTION, выбор ближайшего края только при окончании drag в пределах 24 logical px; вне зоны остаётся свободное положение. Отдельных move/topmost-кнопок нет.
- Collapse оставляет постоянный компактный tab на выбранном краю; pointer leave только снимает временный topmost, НЕ скрывает persistent tab. Клик раскрывает панель к центру экрана, сама панель всегда обычная (не topmost). X скрывает view с возможностью вызова через трей. Ответ агента окна не раскрывает.
- UI-prefs сохраняют position/side/mode/docked (hidden/tab/panel). Однократный restore после main.loaded восстанавливает view в том же процессе/backend; сохранённая позиция ограничивается Win32 workarea. Изменения workarea/DPI перепроверяются существующим оконным timer, не observer. Все screen/pointer/native rect операции в физическом DPI context.
- Откат до dock: `work/checkpoints/dock-three-edges-20261117-235241/`. Подготовлены `tests/test_window_lifetime.py`, расширены window_behavior/mini_preferences/transfer_window тесты, native harness требует актуального разрешения владельца.
- Реальный Windows/WebView2 PASS: `work/dock-native-3f6939d1/report.json`: 3 края, native snap/end-drag path, стабильный tab, React-click раскрывает к центру, независимость main X/minimize, TOOLWINDOW/no APPWINDOW, одна пара HWND/один worker; также разрешённый физический drag корпуса и сохранение позиции. Мышь возвращена. Foreground до физического ввода не менялся.
- Отдельный новый процесс PASS: `work/dock-native-3f6939d1/restart-report.json` — восстановлены right/tab, position и один worker, проверен реально отрисованный `.edge-right`, выход процесса 0. Первую слишком раннюю пробу до загрузки WebView2 нельзя считать полным PASS: завершение дало pythonnet teardown error; исправлена готовность native harness перед Exit.
- Повторная real Windows lifecycle-регрессия после dock PASS: `work/window-lifetime-native-dd5b0694/report.json` — оба порядка X, оба скрыты → настоящий NotifyIcon/menu actions, независимый minimize, main возвращён в workarea, явный Exit и backend.close ровно 1.
- Ограничения доказательств: реальный тест использовал искусственный backend; никаких GPT/CDP/CLI/Live. Snap к трём краям проверен на настоящих HWND через production end-drag path; физически проверен свободный drag, а не длинный drag к каждому краю. Несколько мониторов/разный DPI и все 3 сохранённых режима покрыты offline; физическое отключение монитора не выполнялось. Shell-tray physical right-click не выполнялся, использованы настоящие WinForms menu handlers.
- React build PASS. GO к пользовательской приёмке окон после перезапуска Bridge; GO на Live отсюда не следует. Рабочие state/journal/baseline/согласия/механизм передачи не менялись, push/commit нет.

### P0 — независимое закрытие и системный трей, 2026-11-17
- Причина: main X возвращал True, реальный destroy main вызывал shutdown пульта в closed и завершал приложение. Теперь WindowLifetime отделяет hide обоих view от finish_exit; X main/panel отменяет destroy и скрывает только свой view. При отсутствующем tray main остаётся доступен.
- Один NotifyIcon в существующем UI-thread: «Показать Bridge», «Автопередача», «Выход». Только явный Exit использует прежнее подтверждение/Stop при busy; авария startup по-прежнему очищает процесс. Backend/observer не создаются повторно, механизмы передачи не менялись.
- Откат: `work/checkpoints/window-lifetime-20261117-234734/`. 20 offline PASS. После отдельного разрешения реальный Windows/WebView2/NotifyIcon PASS: `work/window-lifetime-native-39bdcd75/report.json` — main-first, panel-first, оба скрыты → восстановление реальными menu handlers трея, независимый minimize, восстановление main в workarea, явный Exit уничтожил 2 HWND и tray, backend.close ровно 1. Foreground прежний, мышь не трогалась.
- Физический клик по значку в shell-tray не выполнялся: проверены настоящий NotifyIcon.Visible и PerformClick его настоящих WinForms menu items. Рабочие данные/приложение не затрагивались, CDP/CLI/Live/commit/push нет. GO к пользовательской приёмке независимого закрытия. Следом разрешено заняться тремя краями dock/auto-hide.

### P0 — кнопка «Автопередача» не показывает существующий пульт — исправлено, 2026-11-17
- На момент read-only проверки процессов Python/окон Bridge не было: ранее загруженную пользовательскую сборку подтвердить невозможно. В dist находился `index-BCBHXa8v.js`; frontend для этого исправления не менялся, новая сборка не требуется.
- Настоящий React → RPC → WebView2 воспроизвёл дефект: существующий пульт после main click оставался за главным HWND. `HWND_NOTOPMOST` не поднимает уже обычное окно. Теперь после показа выполняется отдельный `HWND_TOP | SWP_NOACTIVATE` без изменения позиции/размера. Постоянный topmost не включается.
- Отдельно воспроизведён захват фокуса при восстановлении минимизированного WinForms HWND через SW_SHOWNOACTIVATE. Теперь сначала скрывается и нормализуется WindowState, затем показывается без активации. Никакого SetForegroundWindow/pywebview.show()/restore() для пульта.
- Резервная копия до исправления: `work/checkpoints/panel-open-p0-20261117-212649/window_behavior.py.before`. Всё остальное WIP сохранено.
- 16 адресных offline-тестов PASS, включая обычный/минимизированный пульт и запрет активации. Реальный Windows/WebView2 PASS: `work/panel-open-native-48b5e9ad/report.json`. Проверены кнопка главного React, подъём из-за main, close/reopen того же HWND/worker, восстановление iconic, main minimize без скрытия пульта. Foreground на всех этапах остался прежним.
- GUI запущен после отдельного разрешения владельца; только изолированные окна и искусственный backend. Мышь не двигалась. Main/CDP/CLI/journal/baseline/согласия/доставка не затрагивались; рабочее приложение не запускалось. Push/commit нет. GO по открытию пульта; остальная приёмка auto-hide/drag и Live остаётся отдельно.

### Верхний auto-hide пульт: код изменён, Windows-приёмка НЕ завершена — 2026-11-17
- Новое требование заменяет постоянный боковой язычок и pin/topmost. Предыдущие native PASS не являются приёмкой нового поведения. Точка отката всего прежнего WIP: `work/checkpoints/autohide-20261117-191529/wip.zip`.
- Причины в архитектуре: прежний host принудительно dock-ил окно; edge recall отсутствовал; pywebview.show() вызывает Activate(); main создавался 1100×780 без ограничения рабочей областью. Причина совместного minimize именно в запущенной пользовательской версии не доказана: рабочий backend не перезапускался.
- `window_behavior.py`: UI-thread timer 200ms только для окон (не observer), верхний край → временный маленький tool tab, только клик → панель. Панель не topmost; tab временно topmost без активации и скрывается после выхода мыши с допуском 600ms. Native show использует SW_SHOWNOACTIVATE; на каждом показе снимается owner и сохраняются TOOLWINDOW/no APPWINDOW.
- Свободный pointer drag корпуса запускает штатный Windows HTCAPTION, интерактивные элементы исключены. Только UI position сохраняется в mini_window_prefs.json; старый topmost игнорируется. Collapse/close скрывает пульт, worker/backend остаются одни и те же. Main geometry и восстановление после смены workarea используют физические Win32-пиксели с явным DPI context, без изменения настроек монитора.
- Реальный Windows/WebView2: верхний край действительно показал только маленький tab без смены foreground. Последний GUI-smoke `work/autohide-native-78a31a60/report.json` остановился: tab исчез до клика; причина после исправления смешанных DPI-координат не подтверждена. Пользователь сообщил, что играет; ВСЕ дальнейшие перемещения мыши/GUI-прогоны остановлены. Последняя поправка задержки скрытия проверена только offline.
- Новые click/collapse, physical drag/persistence, независимость от main minimize в этой сборке, отсутствие taskbar-кнопки и main resize/display-change на настоящем окне пока НЕ приняты. Для полного smoke после игры нужен повтор `python tools/smoke_autohide_native.py --owner-allows-input` с актуальным разрешением владельца на ввод; обычный запуск скрипта без флага запрещён.
- Offline: 88 Python PASS, 125 React PASS, адресные 6 тестов окон после задержки скрытия PASS, React build PASS. GUI-ошибки показываются отдельно; журнал/граница/согласия/CLI/доставка не изменялись. Рабочий Bridge не перезапускался, CDP не трогался; Live/commit/push нет.

### Read-only разбор unproven после restart — 2026-11-17
- Проверен только тот же Main `0000c002-0000-4000-8000-00000000c002`, без переключения/прокрутки/Send. Текущий target `65B96FB8737D29CF6D59E83691FF77DF`, сохранённый старый target `F93A3D76F4B43800C2FC63123591B252`.
- Сохранённый arm `3e48970e66c74f19845fdc4f5305c462`, tip `ad85b124-ffd4-4871-98ed-fe07acddcc0f`. В state 160 известных ID. В настоящем DOM только 6 других ID; проверены ВСЕ поддерживаемые ID-атрибуты, включая search-message-ids и DIL source. Пересечение пустое; два последовательных production-read дают те же ID, `history_loading=true`, composer пуст, streaming=false.
- Это отсутствие загруженного участка истории с доказанным порядком, не расхождение pin и не ошибка выбора ID. Восстановление наблюдения уже сохраняет arm: подменять его новым запрещено. Доказанного безопасного автоматического восстановления на текущем DOM нет; production-код/UI не менялись.
- Адресная offline-регрессия проверяет: unproven не меняет state; возвращение реально известного native ID восстанавливает observer_ready; следующая новая команда даёт один preview, без grant, journal или CLI. Живые state/catalog/journal не менялись (hash check). Подробности: `work/boundary-readonly-20261117.json`.
- Проверка READY следующего запуска: точный Main pin → реальное пересечение текущих native IDs с сохранённой границей → ordering idle/ready + свежий observer_ready + нет блокировок. При пустом пересечении оставить BLOCKED, ничего не re-arm и не разрешать Live. UI не менялся, повторная сборка не требуется.

### Боковой пульт: реализация есть, полная приёмка НЕ закрыта — 2026-11-17
- Предыдущий мини-UI отклонён владельцем. Теперь: узкий независимый tool HWND, левый/правый край, сворачивание в язычок, сохранение topmost; без обычной кнопки панели задач. Один backend/worker, закрытие скрывает пульт.
- Точка отката всего прежнего WIP: `work/checkpoints/side-console-20261117-163704/` (wip.zip, diff.patch, head.txt). Ничего не откатывалось и не публиковалось.
- На настоящем Windows/WebView2: независимость от minimize/hide основного окна, отсутствие caption/APPWINDOW, TOOLWINDOW, topmost, оба края, язычок, повторное открытие того же HWND и отсутствие фокуса при искусственном завершении — PASS. Отчёт: `work/side-console-native-400c760a/report.json`, panel.png, tab.png. Backend/чаты в этом тесте искусственные; это НЕ проверка реального подключения чатов.
- Реальный Bridge Chrome 9222: Win32 SW_HIDE, затем production probe Main с точным pin/composer — PASS, видимых окон 0. `work/chrome-background-probe.json`: hashes state/catalog/journal не изменились. Обычные браузеры не затрагивались.
- Встроенный dropdown вызывает существующий backend по точному key, восстановление без главного окна; смена при незавершённой передаче запрещена. Реальное переключение между беседами ещё НЕ проверено.
- Read-only Main сейчас: pin подтверждён, 6 DOM-сообщений, сохранённая граница `unproven`. Это настоящий блокер наблюдения, а не ошибка CDP. Рабочий observer-процесс не инспектировался/не перезапускался. Нельзя заявлять READY или разрешать новые задания.
- Свежесть observer_ready отделена от подключения; idle с недавней проверкой корректно отражается в диагностике. Восстановление того же pin после restart сохраняет прежнюю границу, не re-arm и не добавляет непрочитанные команды в ignored.
- Проверки: 91 Python + 125 React PASS; React собран (актуальный hash смотреть в desktop_ui/dist/index.html). Финальный native smoke PASS. Никаких Send/CLI/ARM; пользовательские journal/baseline/согласия не изменялись.
- Следующая приёмка: открыть обновлённый Bridge, read-only проверить dropdown на реальных чатах и видимость сохранённой границы. Старую границу не сбрасывать, неизвестные команды не переигрывать. Общий статус пока NO-GO для Live.

### Этап 1 исправлен по замечаниям; проверен настоящий HWND — 2026-11-17
- Прежний вариант владельцем НЕ принят. Новый мини-view: frameless 380×420, одна draggable-панель 📌/minimize/hide, easy_drag=False (только выделенный handle), клавиатурное перемещение. Компактные стили изолированы от карточек большого окна; основные действия видны без прокрутки.
- Важный дефект динамического pywebview: create_window после start уже создаёт HWND, поэтому поздний before_show не выполнял настройку. Теперь создаётся hidden blank form, UI-thread guard+TopLevel/Owner=None+отдельный AppUserModelID применяются до load_url React, затем окно показывается только по explicit open.
- 📌: SetWindowPos с NOACTIVATE, default false, сохранение только в mini_window_prefs.json. Окно имеет отдельную taskbar-группу Yan.DS.BridgeMain.TransferMini. Native WM_CLOSE отменяется и скрытие ставится в отдельный поток, чтобы FormClosing не ждал собственного Invoke. Main hide/minimize не вызывает shutdown; полное закрытие приложения остаётся прежним.
- Выбранный GPT: название только по точному pin, отдельный статус. Сменить чат поднимает существующий selector в главном окне по explicit request; selector читает тот же host cache, не запускает второй observer. Recovery передаёт только exact selected key существующему backend. При потере target/неподтверждённом pin согласие выключено. Baseline/journal/доставка/clipboard не мигрировались.
- Реальный Windows/WebView2 smoke PASS: work/mini-native-83c20578/report.json и mini.png. Проверены owner=0/no WS_CHILD/no WS_CAPTION, одна группа custom controls, отдельный AUMID, native TOPMOST on/off и prefs, main minimize/hide, собственное minimize/restore, тот же HWND после hide/WM_CLOSE, движение через WebView handlers, отсутствие автоактивации при synthetic completion/poll, видимость действий без scroll. Селектор Main→Second действительно работал в WebView2, НО чаты/backend искусственные; настоящие GPT-чаты и игра не проверялись.
- Offline: 115 Python, 123 React PASS; build index-DyaKlNFR.js PASS. CUA node_repl недоступен; native smoke использовал собственные HWND/WebView2, без глобального ввода. Sandbox блокировал localhost (ERR_NETWORK_ACCESS_DENIED), native smoke успешно выполнен с разрешённым выходом из sandbox на изолированной папке. Рабочее приложение/Chrome/CLI не запускались; Live/commit/push нет.
- GO к пользовательской приёмке исправленного этапа 1. Это не принятие владельцем и не PASS реального E2E. Следующие этапы не реализовывались.

### Подключение: быстрый путь и monotonic-диагностика — 2026-11-17
- Hot ACP watch сохраняет существующий endpoint/CDP: один свежий snapshot на readiness+observe в пределах одного запроса, без probe endpoint-конструктора и второго DOM-чтения. Два независимых settle-прохода и свежие проверки authorize/execute сохранены.
- Catalog open повторно использует уже открытую принадлежащую Bridge вкладку с точными URL/pin/browser identity. Без sidebar/refresh/navigate/create при готовом DOM. Чужие вкладки не присваиваются. Уже работавший request-scoped CDP reuse не переписывался.
- Сигнатура React учитывает GPT/Cursor target_id. Same-pin recovery не вызывает arm, включая baseline_required. Новый target допускается только без preview/grant/worker/pregrant и при доказанном старом observation window. При другом pin/недоказуемом порядке — отказ, прежние границы сохранены.
- Метрики в памяти и копируемом отчёте: lock_wait, profile_cdp, cdp_connect, find_main, navigate, dom_ready/dom_wait, pin, observe, backend_seconds, ui_ready_seconds. Вложенные этапы не суммировать. UI ACK привязан к trace ID/pin/target; мини-представление не менялось, только общий RPC фиксирует ACK после двух кадров. Скрытый UI может задержать ACK; null означает «не подтверждено», не ноль.
- Offline: 121 разных Python-тестов в пересекающихся прогонах PASS; 120 React PASS; build `index-CSIjPoBR.js` PASS. Контролируемый fake-clock отличает lock wait от DOM, fake CDP подтверждает отсутствие навигации/sidebar/нового target; recovery сохраняет новое задание и один preview.
- Живое время до/после НЕ измерялось. Архивные 10.445s/9.661s и 3.685s — входные данные владельца от 14 ноября, не новый benchmark. Ускорение в секундах/процентах не объявлено. GO к отдельно разрешённому read-only сравнению Main → второй → Main в одинаковых условиях. Live/Send/CLI/push/commit здесь не запускались. Мини-окно, доставка, clipboard и этап 2 не менялись функционально.

### Отдельное мини-окно «Автопередача», этап 1 — 2026-11-17
- `desktop_fixture_main.launch` создаёт мини-WebView2 по явному RPC, с тем же DesktopApi/DesktopService, без второго backend/engine. `TransferWindowHost` хранит один HWND/view и один poll-thread. Повторный open показывает существующее окно; X скрывает, minimize не останавливает опрос/worker. Закрытие всего приложения штатно уничтожает скрытое мини-окно.
- Главное окно при native capability не монтирует прежнюю панель-контроллер. Мини-React получает только кэш хоста, согласие/Stop используют прежние RPC и guards. Один подтверждённый preview не кликается повторно до следующего poll. В браузерном/offline preview сохранён старый inline fallback, R1 fixture не переключается на native mini.
- Две HTML-точки входа: `index.html` / `mini.html`, общий `index-Dbpv0R2r.js`. Мини показывает GPT/Cursor, закреплённую копию/исполнителя, задачу, состояние, согласие, ответ и копирование диагностики. Не создаёт новые grants и не выполняет delivery; completion/poll никогда не вызывает show/restore/focus. `focus=False`, `on_top=False`.
- Offline: 81 различный Python-тест (пересекающиеся прогоны + 4 адресных window-теста), 118 React PASS; после изменения блокировки повторного клика повторно 51 React PASS. Build PASS. Реальный HWND/WebView2, OS focus и работа поверх игры НЕ проверялись. GO к одной отдельно разрешённой контролируемой приёмке, не к объявлению живого PASS.
- Никаких настоящих CDP probes/Chrome 9222/Live/commit/push. Пользовательские journal, baseline, рабочее состояние и доставка не изменялись. Настройка проектов/чатов, история и диагностика остаются в основном Bridge. Следующие этапы не реализовывались.

### Результат → локальная история + Windows clipboard/notification — 2026-11-17
- Production ACP/CDP Auto Transfer сохраняет полный ответ и завершение до OS side effects. Автоматической GPT-ноги больше нет: ни insert, ни Send, ни нового return journal. Project Loop/GPT Analysis и старые journal-записи не менялись.
- `result_delivery.py`: точное копирование через существующий clipboard helper с read-back; нативное tray-уведомление Windows через скрытый PowerShell/NotifyIcon. Ошибки независимы, ответ сохраняется. Windows может подавить показ; `submitted` означает передачу системе, не доказанный показ.
- Сначала durable `complete` + `attempted`, затем одна попытка доставки вне engine lock. Crash/restart/poll не повторяет clipboard/notification или CLI. История содержит полный ответ; readiness восстанавливает статусы доставки при потере GPT target.
- UI «Ответ агента» открывает карточку, ручное «Копировать результат» копирует только ответ. Явно предупреждает о замене буфера; ошибки буфера/уведомления отдельные. Старые результаты автоматически не доставляются.
- Offline: 150 различных Python-тестов прошли в двух пересекающихся прогонах (104 + 74, включая 2 добавленных проверки clipboard); 115 React PASS. React dist `index-D9YsA9xx.js`, build PASS. Нативный показ/реальный буфер не вызывались, Live/commit/push нет.

### Сохранённый ответ после перезапуска ACP — 2026-11-16
- Read-only `source_state` восстанавливает из `auto_transfer_cdp/state.json` только поля результата до проверки target/pin/journal. Потеря GPT target, отсутствие выбора и ранний readiness-отказ больше не скрывают `return_text`; допуск/готовность этим не восстанавливаются.
- UI помечает «Сохранённый результат операции», показывает ID, отдельные итоги Cursor/черновика и копирование. Исторический ответ не объявляется новой успешной передачей. Отсутствующая историческая длительность не выдумывается.
- React dist: `index-BmD-Ljnc.js`, build PASS; 114 React-тестов PASS, после уточнения подписи повторно 40 тестов панели PASS. Python readiness/recovery/draft + ACP pair/diagnostics: 73 PASS. Тест перезапуска проверяет неизменность временного state и отсутствие создания journal; старые пользовательские операции, baseline/pin не менялись. Live/commit/push не выполнялись.

### Завершение Cursor и отдельный итог черновика — 2026-11-16
- Исправлен TypeError после insert: `_page_state()` передавался целиком в URL-парсер вместо `href`; реальный ключ ID — `conversationId`. Проверка точного строкового draft сохраняет переносы, dict отклоняется без преобразования в текст.
- Только новые draft-only попытки: неподтверждённая вставка завершается `resolved/draft_unconfirmed`, не `ok`, с постоянным запретом повтора. Cursor-результат сохраняется локально; Send/CLI автоматически не повторяются. Старые journal-записи не исправлялись.
- Новое согласие очищает старые причины завершения только текущего engine-итога; диагностика не наследует `abandoned` от другой операции. UI отдельно показывает выполнение Cursor, готовность/ошибку черновика, длительность и «Копировать результат».
- React dist пересобран: `index-nDqCBD_c.js`. Применится после перезапуска Bridge; живое окно и отправки этим исправлением не проверялись.
- Проверки: **133 Python + 113 React PASS**, production build PASS; точный многострочный draft, отказ на dict/TypeError, отсутствие Send, tombstone после restart и отсутствие старого `abandoned`. Первый параллельный React-прогон дал таймауты; последовательный полный прогон прошёл. Пользовательские journal/baseline/pin не менялись; Live/commit/push не выполнялись.

- **Концепции, внутренние этапы и активная продуктовая очередь — в [plan.md](plan.md).** Владелец выбрал отдельный документ; полный план здесь не дублировать.
- **Текущий фокус:** автопередатчик, К2.3 из plan.md. Выбранный сценарий: ограниченное разрешение → новое @Cursor запускается автоматически → локальный отчёт. Доставка результата Auto Transfer: буфер + Windows-уведомление, без вставки в GPT. Предварительные допуски и компактное окно остаются отдельными этапами.
- Этот файл хранит технические факты, найденные ошибки, коммиты, ограничения и историю проверок. Подробные контракты — docs/TZ.md и docs/parts/.
- Исторические очереди и PASS ниже относятся к своим версиям/режимам. Они не переопределяют актуальные решения владельца в plan.md и не разрешают повторные Live Send или закрытие uncertain.

## 🗄 История проекта и подтверждений

### Восстановление ACP observer без повторного arm — 2026-11-16
- Обычный recheck существующего наблюдения того же pin/target переиспользует AcpAutoTransfer и прежнюю границу, не вызывает catalog.open_gpt/close/connect/_arm_watching. Изменённый target не подменяется; возвращается безопасный отказ. Stop и завершение прежнего watch не считаются временным восстановлением.
- UnreadableTurn для доказанного того же pin приостанавливает готовность, сбрасывает только settle-сигнатуру; после полного чтения observer сверяет новое задание по старому порядку. Ранний content-отказ source-readiness также сбрасывает settle, без изменения seen/arms/ignored. Неизвестный порядок или другой pin не разрешают передачу.
- Адресные тесты: новая команда → message_content_missing → повторное подключение → два свежих чтения → один и тот же preview при последующих poll/recheck; старые сообщения/неизвестное окно/смена pin-target и Popen=0. Пользовательские journal/baseline, Send/черновик не менялись; Live/push не выполнялись.
- Финальный прогон recovery + ACP pair/readiness + diagnostics: 57 PASS; diff-check без ошибок. Проверка офлайн, не живая приёмка. Для загрузки исправления в работающий backend нужен перезапуск Bridge; ранее проигнорированные команды автоматически не возвращаются в очередь.

### UI+backend готовы к перезапуску — 2026-11-16
- Dist пересобран: `desktop_ui/dist/assets/index-Bzr4HmW6.js` (кнопка «Закрыть незавершённую попытку», `unsent_close_kind=gpt_return_ack`). Старый `index-CZzId8_Z.js` больше не в index.html.
- Backend на диске: `f525e9a` + текущие модули `py_compile` ок. Живой процесс не останавливал. `c0b81727…` остаётся `inflight/uncertain`. Новое окно подхватит код только после ручного перезапуска ярлыка.

### Подготовлено закрытие GPT-ACK `c0b81727…` — 2026-11-16, НЕ применено
- 📍 Journal `work/send_journal.sqlite3`: attempt `c0b8172775a8469288630be3be5680ca` `inflight/uncertain`, recipient GPT pin `0000c002…`, payload `BRIDGE_OK c47e29b801f64aa5b3d09c728ef1456a`, ошибка `ChatGPT phase=ack` CDP 2s Uncaught. Других unresolved нет.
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
- Реальный production CdpEndpoint.read(): Main pin 0000c002-0000-4000-8000-00000000c002 подтверждён, target CB0A6992DF70F1A859E7B464F4332E6B, 2 строки, draft=0, streaming=false. ACP text-test state=complete (это ранее выполненная владельцем операция, здесь не запускалась). Сохранённая граница сейчас отсутствует в загруженном фрагменте: **NO-GO к объявлению готовности обнаружения**, без сброса baseline. Journal и все пользовательские JSON SHA неизменны. Артефакт work/acp-readiness-check/result.json.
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
- Сбой воспроизведён на живом выбранном target 610F7FBD2D4FD0580A44213335FF4403 / pin 0000c011-0000-4000-8000-00000000c011: две completed tool cards (data-message-kind=tool, role=ai) без собственного message-id наследовали общий work-group ID. Поэтому turn_ids_missing_or_ambiguous был настоящим дублем в результате неверной классификации metadata, не отсутствием native chat ID.
- Known tool cards с native tool-call ID исключены только из диалоговых Cursor rows. Unknown tool ID/status сохраняет блокировку/busy. Настоящие duplicate human/assistant IDs по-прежнему fail closed. UI connecting отделён от dirty/unconfirmed selection: после ошибки spinner гаснет, старый preview остаётся скрытым.
- **Настоящие production CdpEndpoint.read() PASS для обоих чатов**, без mock/runner/authorize/deliver: GPT Main pin точный, 2 строки; Cursor Bridge Test pin точный, **10 уникальных native сообщений**. У обоих draft=0, streaming=false, grant отсутствует. Legacy Main unblocked, journal unresolved=0; старая попытка остаётся abandoned. Journal/lane SHA не изменились. Артефакты work/cursor-turn-check/, отчёт docs/reports/2026-11-15-cursor-native-turns.md.
- Запущенный backend PID 36180 из основной папки стартовал 00:39:33, после предыдущего panel fix 00:27–00:28: прошлое исправление действительно загружено. Новая tool-card правка проверена отдельным read-only production endpoint process; GUI-процесс не hot-patched/не перезапускался. Для загрузки нового кода в окно требуется переоткрыть только Bridge.
- **77 backend/DOM PASS, 19 React PASS, build PASS**. Нативный GUI-click-through не заявляется. Проверка подключения настоящими CDP-адаптерами выполнена, Live Send/ARM/E2E/commit/push не выполнялись. Следующий шаг: переоткрытие Bridge → read-only «Проверить чаты для нового задания»; новая передача только по отдельному разрешению владельца.

### Подключение Cursor Bridge Test — 2026-11-15
- Живая read-only причина: Cursor target 610F7FBD2D4FD0580A44213335FF4403 содержит 3 видимые main Agent Chat panels, включая выбранный native ID 0000c011-0000-4000-8000-00000000c011. Global snapshot требовал единственный Prompt → cursor_prompt_ambiguous. Выбранный ID/target не устарел. Main target 8DB0B695455A9455782283629F9BD016 в той же проверке ok/pin точный. Cursor-exception ошибочно стирал подтверждённый GPT pin в service.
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
- Read-only обнаружен workbench target 610F7FBD2D4FD0580A44213335FF4403 и 12 локальных native Agent Chat IDs, включая Bridge repository audit 0000c012-0000-4000-8000-00000000c012. На момент проверки active_ids=[], snapshot cursor_main_chat_missing: активная Agent Chat панель не открыта, сохранённого Cursor pin в picker нет. Transport ready ≠ подтверждённый chat pin; нужен выбор/открытие конкретного Agent Chat владельцем. Никаких кликов панелей, ввода, Send/ARM/E2E.
- По дополнительной просьбе владельца исправлены 4 существующих пользовательских Cursor.lnk на действующий LocalAppData Cursor.exe: Desktop, два пункта user Start Menu, pinned TaskBar. Добавлен только --remote-debugging-port=9226, сохранены Target/WorkingDirectory/Icon/прочие аргументы, сделано повторное чтение .lnk. Обычные запускы по этим ссылкам теперь передают флаг; новый cold-start из исправленного ярлыка ещё не проверялся. Текущий процесс уже работает с CDP после helper.
- Backup/manifest: work/cursor-shortcuts-20261114-195659/. Общесистемная ссылка ProgramData на отдельный C:/Program Files/cursor/Cursor.exe не менялась; прямые запуски exe, сторонние команды и переустановка могут обходить/пересоздавать ярлыки. Не заявляется глобальная гарантия CDP при любом запуске. Пользовательские проекты, Bridge WIP, journals и permissions не менялись; без commit/push.

### Ускорение переключения GPT — 2026-11-14
- Узкий профиль доказал повторные page CDP и background emulation: 11–12 соединений / 22–24 emulation calls на переход. Scope внутри open_gpt теперь переиспользует один connection/lease для fresh checks → navigate → fresh validation, закрывает всё в finally/ExitStack. DOM и pin не кэшируются; таймауты/шаг ожидания не сокращались. React сразу показывает «Подключается…», не ставит get_state в очередь во время подключения и не переподключает готовый source-only чат.
- Уточнена старая блокировка «Помощь с фильтром GitHub»: скриншот владельца и live DOM доказали отсутствие Stop/busy и пустой composer. in_progress был lifecycle user-контейнера, не доказанная текущая генерация. Отдельный fresh navigation_idle допускает только read-only ВЫХОД из такого source; готовность destination/Send по неполному snapshot остаётся запрещена. Никаких user turns/journal/pending/uncertain не меняли.
- Живой RO Main→readiness→Main PASS в том же owned target. Сопоставимые времена: 16.285→10.170 s и 17.703→10.445 s. Проверка после нового экземпляра каталога: 6.856→3.685 s. Это не benchmark большого размера: network/cache/нагрузка влияют; мгновенность не заявляется. Около 9 s после navigate ещё уходит на загрузку/гидратацию/validation ChatGPT. Выбран Main; hidden legacy «проверка-2» остаётся скрытой.
- 147 backend / 84 React PASS, build PASS, journal/tasks/sessions SHA неизменны. Отчёт этапов и ограничения: docs/reports/2026-11-14-chat-switch-speed.md; исходные JSON — work/chat-speed-*.json. WIP checkpoint work/chat-speed-checkpoint-bd7e13f6/ (52 файла). Без сообщений/ARM/E2E/commit/push. После переоткрытия основного Bridge загрузится обновление.

### Устаревшая «проверка-2» скрыта из picker — 2026-11-14
- Происхождение подтверждено историей MAP «Dispatcher ACK при виртуализации DOM — 2026-10-21»: точный ID `0000c004-0000-4000-8000-00000000c004` связан с реальным ACK-тестом и прежней uncertain-операцией. Legacy sessions содержит то же имя/ID, created_at=2026-10-21. Пользователь подтвердил отсутствие чата в аккаунте; ранее RO-навигация установила redirect на главную. Причина серверного удаления/доступа не утверждается.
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
- Живой RO результат **PARTIAL**: один target `09313C9B91900B7AB6FF249F7CE8A859`, число page targets=1 на всех 5 шагах. Main и Dispatcher setup readiness PASS с точным URL/pin/composer. `проверка-2` (`0000c004-0000-4000-8000-00000000c004`) перенаправляется ChatGPT на главную; причина удаления/доступа сервером не доказана. Дополнительный «Помощь с фильтром GitHub» открывается по правильному URL, но snapshot содержит последний user turn `in_progress` (до него также cancelled); draft_chars=0, native Stop/aria-busy отсутствуют. Это не объявлено успешным подключением и не считается доказанной текущей генерацией. Защита незавершённого turn сохранена; возврат Main в расширенном прогоне заблокирован этим состоянием.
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
- Настоящий read-only smoke: Chrome :9222 доступен, Main `0000c002-0000-4000-8000-00000000c002` имеет точный pin, пустой composer, streaming=false, 2 native turns. Cursor :9226 отклоняет соединение; его живое переключение не проверено. SHA runtime sessions/catalog/project_tasks/существующих sqlite-файлов до/после совпали. Ни одной отправки.
- WIP сохранён в `work/auto-discovery-checkpoint-0f050f63/`. Изменения без commit/push. Старые описания ручного обновления/подключения ниже — история предыдущего слоя; текущий контракт в part11.
- Проверки: каталог/CDP **63 PASS** (включая TTL, профиль, закрытие/reopen, restart, pending/uncertain и сохранение baseline); весь offline auto/DOM/atomic набор **126 PASS**; соседние host gate/background/DesktopService/GPT Analysis **147 PASS** с коротким `--basetemp=work/auto-discovery-regression`; React **81 PASS**, production build PASS. Первый запуск соседних тестов в длинном sandbox TEMP: 15 failed/132 passed, ошибки временных Git/artifact путей; тот же набор в коротком пути полностью зелёный. Полноценная визуальная приёмка окна и живое Cursor-переключение не заявляются.

Это актуальная очередь развития. Владелец управляет целями и принимает результаты; Bridge организует GPT/Cursor и проверки. Нижние разделы сохраняют техническую историю, но старые сценарии не заменяют эту очередь.

### Автопередача — ✅ выбор настоящих чатов / ⬜ live-пара, 2026-11-13
- **Последняя проверка отсутствующего Main:** пользователь указал ссылку на конкретный `chatgpt.com/c/…` чат. В рабочем каталоге обычного Windows-ярлыка запись уже была сохранена под названием `Main`, owner_named=true. Она не отфильтрована. :9222 был закрыт вместе с приложением — ожидаемое состояние по уточнению владельца, не ошибка. При диагностике учитывать, что TEMP внутри sandbox Codex отличается от TEMP обычного ярлыка; фактический каталог проверен в `%TEMP%/Bridge-React-R2-hello/state/auto_transfer_chats.json`.
- Найдены/исправлены два узких недочёта: (1) после перезапуска ссылки сохранялись, но dropdown choice не восстанавливался; теперь отдельные UI preferences хранят native pins и preferred target IDs, при смене CDP target после рестарта выбор восстанавливается по однозначному pin, без авто-open/connect/grant. При нескольких tabs без однозначного preferred target выбора первого нет. (2) Полностью загруженный Main содержал image-only user turn; прежний snapshot выдавал message_content_missing. Теперь только при доказанном native user ID и image attachment такой turn представлен text='' + non_text=true; неизвестный пустой markup по-прежнему блокируется, правила assistant/@Cursor не ослаблены.
- **Реальная RO-навигация PASS:** для проверки запущен только выделенный `.chrome-bridge` штатным background/windowless helper, без обычных профилей. Main найден в объединённом списке, подтверждён его native pin; второй уже сохранённый тестовый Dispatcher setup readiness открыт в фоне, затем выбор возвращён Main. Никаких сообщений/ответов агентам, grants/ARM/E2E. Foreground HWND до/после совпал. Sessions/project_tasks/shared journal(DB/WAL) SHA совпали. Указанные старые чаты использованы только для чтения/навигации, старые uncertain/payload не повторялись.
- **Проверки последней доводки: 90 backend PASS** (66 catalog/CDP/guard + 24 DOM), **79 React PASS**, build PASS. После нового экземпляра каталога сохранён выбор Main; UI remount/regressions восстанавливают поля без подключения/отправки. Запущенное окно Bridge в этой проверке не перезапускалось; для обновлённого UI/backend владелец открывает обычный ярлык. Runtime-catalog до добавления selection сохранён в `work/missing-chat-checkpoint-39d2fb0f/runtime_catalog_before.json`; исходный WIP 49 файлов с SHA manifest сохранён рядом. Commit/push не было.
- **Последний слой: выбор чатов внутри Bridge.** Настоящие чаты — обычный вход по умолчанию; `offline:gpt`/`offline:cursor`, учебный переключатель и `OfflineAutoTransferPanel` удалены. GPT-список объединяет собственные сохранённые ссылки, read-only локальные названия sessions, открытые tabs и доступную DOM-боковую панель Chrome. Не весь аккаунт, никаких внутренних API. Неизвестный чат добавляется явным названием и безопасной HTTPS /c/ ссылкой; данные переживают перезапуск в отдельном `auto_transfer_chats.json`.
- Закрытая GPT-переписка открывается через browser CDP `Target.createTarget(background=true,focus=false)`, без активации окна; открытая переиспользуется с проверкой native pin. Несколько tabs одного pin выбираются отдельными строками. Lost create result имеет durable navigation receipt, без автоматического повторного create. Это не сброс send journal. Название не используется вместо ID.
- Cursor: перечисляются конкретные native Agent Chat из загруженных sidebar rows, отдельно по окнам. Явный owner-выбор вызывает один DOM click уникальной строки и подтверждает exact native chat pin существующим snapshot; никаких hotkeys/Alt+Tab/выбора модели. Черновик/генерация/неизвестный активный snapshot блокируют switch. Side Chat, cloud `bc-*` и отсутствующие в DOM беседы пока не выбираются. Сам список чатов и его обновление не переключают панели.
- Смена выбора скрывает неподтверждённый UI-preview; явное подключение заменяет только прежнее неподтверждённое соединение этого режима. Во время busy смена запрещена. Grant/pin/Stop/shared journal/pending/uncertain/digests и существующие задачи не сбрасываются. Медленное CDP discovery не держит общий service/Stop lock; поздний initial load не затирает только что добавленную ссылку.
- **Проверки: 165 backend PASS** (целевой набор 164 + отдельная новая lock-регрессия 1), **78 React PASS**, production build PASS. Сборка проверена: учебных надписей/`offline:gpt` нет, новый picker есть. Настоящее RO discovery нового каталога: 2 GPT-ссылки из сохранённой истории и 14 Cursor rows, 12 локальных поддерживаемых. Chrome :9222 во время этой проверки закрыт — сохранённые названия видны со статусом CDP unavailable. JSON sessions SHA неизменны. Чужие чаты не открывались/не переключались в живой сессии; background-open/native click проверены на CDP/DOM fixtures, не объявляются ручной Windows-приёмкой.
- **Следующий шаг:** переоткрыть основной Bridge для нового backend/UI, обновить список и выбрать нужные чаты. Нужны доступные CDP :9222/:9226. Выбор/открытие ничего не отправляет; один будущий live-тест только после отдельного явного разрешения. Send/ARM/E2E/commit/push не было. WIP: `work/chat-picker-checkpoint-7443817a/` (47 файлов).

#### История DOM/pin-доводки
- **Последняя доводка: смена GPT-чата / message_pin_mismatch.** Ожидался новый pin `0000c002-0000-4000-8000-00000000c002`, а старый глобальный `querySelector('main')` читал скрытый кеш readiness-чата `0000c001-0000-4000-8000-00000000c001`. В Chrome одновременно оставались 3 main, только один видимый. Дополнительно видимый редактор внутри ответа ошибочно считался composer. Это доказанный DOM scope bug, не повод сбрасывать старые защиты.
- Snapshot теперь требует единственную видимую surface, её native conversation-selection-target == URL pin, отдельный composer по `data-map-composer-conversation`/активной surface. Редакторы внутри сообщений исключены; новый `data-markdown-copy-content` поддержан как тело ответа. Настоящий foreign message внутри выбранного чата по-прежнему блокируется; ошибка сообщает expected/actual ID. Initial bind сверяет pin с выбранным target URL и отвергает навигацию между выбором и подключением. Смена уже закреплённого pin не принимается автоматически: «Отключить чаты» → новый явный выбор. Project Loop pin остаётся независимым, не переносится в новое подключение автопередачи.
- Проверки последней доводки: **89 тестов PASS** (основной целевой набор 88, дополнительный initial-bind race 1), включая две cached GPT surfaces/переключение URL/редактор ответа/foreign message/явный backend reconnect без old pin и без отправок. RO нового GPT и Cursor PASS: 4/1 native turns, stable=true, draft_chars=0, streaming=false. Для нового pin обе session-проверки blocked=false; у readiness прежние 3 запрещённых digest в каждом файле сохранены, SHA sessions совпадает. Send/ARM/E2E и commit/push не выполнялись. WIP: `work/pin-checkpoint-8c3c1fb4/` (47 файлов).
- **Следующий шаг после этой доводки:** переоткрыть Bridge, явно выбрать новое CDP-подключение; затем можно запросить отдельное разрешение на ОДИН новый тест. Работоспособность реальной отправки не объявляется подтверждённой read-only проверкой. Журналы/pending/uncertain не очищались.
- **Текущий слой: DOM-совместимость исправлена.** Вынесен `auto_transfer_dom.py`: ровно один видимый editable GPT composer (старый ID и актуальный ProseMirror); роли `data-conversation-role`, native selection/search message IDs; повторные токены одного ID в search-атрибуте сводятся к одному, конфликт ID/разных сообщений отвергается. Header-текст не подмешивается в тело. Состояние `data-talvt-turn-state`/streaming учитывается. «Загрузка более ранних сообщений» не является сообщением или самостоятельным доказательством готовности; при наличии настоящих native turns это только флаг загрузки старого края истории, не новый tail/anchor.
- Cursor: структурно различается основной Agent Chat и Side Chat; два основных Prompt → fail-closed. Живой ID доказан согласованными `data-glass-agent-id` панели+shell и `data-sidebar-file-drop-editor-agent-id` редактора; tab ID проверяется дополнительно, если tabpanel является предком (портальные панели не обязаны им быть). Роли human/ai нормализованы. Без ID/при конфликте/смене выбранного чата — блокировка. Никакого выбора первого Prompt, текстового fingerprint вместо ID или переключения панелей.
- Распознаётся только пустой ProseMirror `<p><br class=ProseMirror-trailingBreak></p>`: его синтетический innerText newline не считается черновиком. Реальные пробелы/текст/другая структура не очищаются. Никаких DOM-записей.
- **Проверки: 83 backend PASS** (33 DOM/CDP, 50 старые offline/grant/Stop/pin/journal/background). Настоящий RO snapshot двух targets PASS: GPT pin `0000c001-0000-4000-8000-00000000c001`, 4 native turns; Cursor pin `0000c012-0000-4000-8000-00000000c012`, 1 assistant turn. ID уникальны, по два снимка стабильны, streaming=false, draft_chars=0. Реальные два Prompt одновременно не создавались — этот случай проверен fixtures.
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
- GUI/legacy: [cli_dispatcher/README.md](cli_dispatcher/README.md). Снимок: [docs/archive/superseded/HANDOFF_CURRENT.md](docs/archive/superseded/HANDOFF_CURRENT.md) — не вторая передача.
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

- Chrome CDP :9222 реальный, отдельный существующий Bridge profile. Точный /c/0000c001-0000-4000-8000-00000000c001 (Dispatcher setup readiness), авторизация/видимый composer подтверждены DOM; прочитаны 5 ответов. После ручной очистки владельцем draft_chars=0.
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
- Реальный UI новой версии: обычная «Подключиться» показала список из 3 разговоров вместо восстановления сохранённого чата; выбран Dispatcher setup readiness (0000c001-0000-4000-8000-00000000c001). Список и «Подключить выбранный чат» видимы в обычном небольшом окне. Последнюю кнопку нажал пользователь; до наблюдения результата Computer Use остановлен физическим Escape. Финальный live статус/ID на экране НЕ подтверждены.
- Send/insert не выполнялись, старые uncertain/digests не снимались и не повторялись; личные разговоры не открывались. Чужие model_prefs.py и _tmp_run_ux_tests.ps1 сохранены.
- Пользователь явно разрешил коммит и push только в ai/cli-chat-dispatcher; merge запрещён. Следующее действие: посмотреть итоговый статус read-only подключения, не нажимая Send. Полный GPT→Cursor→GPT цикл по-прежнему не подтверждён.

## Read-only подключение — этап закрыт, 2026-10-29

После ручного нажатия пользователя результат проверен через настоящий UI Dispatcher (не mock):
- На вкладке «Чат»: «Выбранный Chrome-чат проверен. Сообщения при подключении не отправлялись», «Проверено 21:57:53. Можно отправлять» и «Сейчас: Подключено — можно отправлять».
- В «Настройки → Техническое → ChatGPT: технические действия» виден полный Conversation ID `0000c001-0000-4000-8000-00000000c001`, совпадающий с выбранным Dispatcher setup readiness. Панель показывает шаг 4/4.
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
2. E2E prepared: `work/disposable-live-projects/hello_20261030_150857` + `current_acceptance.json` (nonce `E2E_20261030_150857_settle4e8861d`). Pin hint `0000c001…`. **Chrome Send только после явного подтверждения в Dispatcher.**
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
   - 2026-10-20: ChatGPT `/c/0000c004…` title `Bridge test` (page `E31BF9B6…`) проходит `/bridge test/i` и Refresh. Ложный «not selected»: sidebar `aria-current="page"`, не `aria-selected`. Prep учитывает `aria-current`.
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

Реальное сообщение проверка-2 не повторялось. Операция чата 0000c004-0000-4000-8000-00000000c004 проверена read-only и осталась uncertain с исходной ошибкой. Bridge-код и SQLite не менялись; live-сообщений, merge/push не было. Следующий шаг — отдельное разрешение на один live-прогон в новом тестовом чате, без автоматического разрешения старой операции.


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
