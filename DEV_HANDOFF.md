# Bridge — передача разработки

Роли: [README.md](README.md) — цель; [plan.md](plan.md) — план; [MAP.md](MAP.md) — состояние; этот файл — передача работы; [docs/](docs/) — техника. Контракты — [ARCHITECTURE.md](ARCHITECTURE.md).

Перед продолжением заново сверить Git и верх MAP. Локальное не считать опубликованным. Ноябрьские `HANDOFF_CURRENT.md` и `PROMPT_FOR_AGENT.md` лежат в [docs/archive/superseded/](docs/archive/superseded/).

## Git на момент передачи — 2026-12-29

| Поле | Значение |
|---|---|
| Workdir | `C:\Dev\DS\ChatGPT_Cursor_Bridge` |
| Branch | `cursor/autonomous-project-loop-f69a` |
| HEAD local | `1a3a2fac23baae13ca98a077bf13a9b3166f50ff` |
| HEAD origin | `ee8df6d9db40347596e18621b29034fa5db4ff78` |
| Upstream | `origin/cursor/autonomous-project-loop-f69a`, ahead 16 |
| WIP | нет незакоммиченного прикладного WIP. Живые диагностические оригиналы остаются на диске и в `.gitignore`. Stash: 3 записи. Git status сверять заново |
| Next | Push на этом этапе не выполнять. Следующий этап и интерфейс не начинать. Production не перезапускать. M5 не начинать |
| Blockers | Push запрещён. Production флага isolated не получает. Установленное расширение и UI не переключались |

## Текущая работа — MULTICHAT.06.1-C: автовозврат с независимых наблюдений расширения

В режиме `gpt_channel_registry: "isolated"` worker возвращает результат только в документ исходного канала. Poll, prepare, commit, ack и чанки сверяют отправителя до выдачи текста. STOP и потеря квитанции A не мешают B. Захват истории CAPTURE.FIX.01 сохранён. Без флага путь одноканальный. Проверено: pytest 30 passed, worker VM и настоящий native host PASS. Техника: [docs/parts/35-multichat-06.1-c.md](docs/parts/35-multichat-06.1-c.md).

Следующий этап, интерфейс, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.06.1-B: приём команд с независимых наблюдений worker

В режиме `gpt_channel_registry: "isolated"` worker передаёт candidate своего канала в native host. Inbox хранит исходные pin, документ, вкладку и `binding_id`. STOP A не закрывает приём B. Автопередача не является условием записи. Без флага путь одноканальный. Проверено: pytest 27 passed, смежные JS PASS. Техника: [docs/parts/34-multichat-06.1-b.md](docs/parts/34-multichat-06.1-b.md).

Следующий этап, автовозврат, интерфейс, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.06.1: регистрация документов и жизненный цикл наблюдения

В режиме `gpt_channel_registry: "isolated"` worker наблюдает несколько зарегистрированных бесед независимо. Подключение B не отключает A. Reload, SPA, закрытие, дубль вкладки и перезапуск worker подтверждаются заново; устаревший lease не восстанавливается. Без флага путь одноканальный. Проверено: native lifecycle 7 passed, worker VM PASS, смежные JS PASS, pytest вместе 56 passed, headless Chrome probe ok. Техника: [docs/parts/33-multichat-06.1.md](docs/parts/33-multichat-06.1.md).

Следующий технический шаг, интерфейс, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.05.4: независимые разрешения автоматизации и STOP канала

В режиме `gpt_channel_registry: "isolated"` автопередача и автовозврат хранятся на канале. STOP одного канала не отменяет другой, включая общий агент. Глобальный STOP гасит все каналы. После перезапуска prefs канала восстанавливаются, lease документа — нет. Одна ACP-сессия не исполняется двумя alias сразу. Без флага путь одноканальный. Проверено: `tests/test_gpt_channel_automation.py` 7 passed; вместе со смежными 118 passed. Техника: [docs/parts/32-multichat-05.4.md](docs/parts/32-multichat-05.4.md).

Этап 06, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.05.3: изоляция исходящих вложений двух каналов

Существующий механизм возвращает файлы исполнителя в исходный чат. В режиме `gpt_channel_registry: "isolated"` оффер и `return_chunk` держатся на канале и grant. Чужие метаданные, путь и байты не выдаются. Соседняя передача не отменяется. Без флага путь одноканальный. Проверено: `tests/test_gpt_channel_return_attachments.py` 8 passed; вместе с одноканальными чанками и протоколом 05.2 — 30 passed. Техника: [docs/parts/31-multichat-05.3.md](docs/parts/31-multichat-05.3.md).

Следующий этап, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.05.2: независимая подготовка и подтверждение доставки двух каналов

В режиме `gpt_channel_registry: "isolated"` предложение хранится по каналу и попытке. Опрос A не вытесняет предложение B. `prepare` / `commit` / `ack` сверяют канал, результат, grant и документ. Потеря квитанции после возможного Send даёт `uncertain` без автоповтора. Без флага путь одноканальный. Проверено: `tests/test_gpt_channel_return_protocol.py` 7 passed; вместе с 05.1, одноканальным протоколом, чанками и notify — 107 passed. Техника: [docs/parts/30-multichat-05.2.md](docs/parts/30-multichat-05.2.md).

## Ранее — MULTICHAT.05.1: адресная очередь автовозврата результатов

В режиме `gpt_channel_registry: "isolated"` результат сохраняется с исходной привязкой задания. Опрос A не выдаёт и не архивирует ожидающий результат B. Закрытый документ оставляет очередь. Без флага путь одноканальный. Проверено: `tests/test_gpt_channel_return.py` 10 passed; вместе с dispatch, return protocol и native channel — 109 passed. Техника: [docs/parts/29-multichat-05.1.md](docs/parts/29-multichat-05.1.md). Тесты 04.3 не покрывают одну ACP-сессию под двумя alias.

## Ранее — MULTICHAT.04.3: диспетчеризация заданий двух каналов

В режиме `gpt_channel_registry: "isolated"` inbox обоих каналов поступает в общий планировщик. Происхождение сохраняется в очереди, исполнении и результате. Автовозврат не менялся. Проверено: `tests/test_gpt_channel_dispatch.py` 10 passed; смежная регрессия 171 passed. Техника: [docs/parts/28-multichat-04.3.md](docs/parts/28-multichat-04.3.md).

Следующий этап, M5 и живые отправки не начинать без нового разрешения владельца.

## Ранее — MULTICHAT.04.2: независимый приём команд двух каналов

В режиме `gpt_channel_registry: "isolated"` native host принимает candidate через `NativeStore.receive` и реестр, не через SQLite `source`. Команды A и B сохраняются с происхождением проверенного документа. Uncertain A не блокирует B. Повторная проверка владельца не даёт принять команду после отзыва. Проверено: реальные subprocess `native_host.py`, регрессия вместе 279 passed. Исполнителям команды не передавались. Техника: [docs/parts/27-multichat-04.2.md](docs/parts/27-multichat-04.2.md). Commit/push нет.

Не начинать MULTICHAT.04.3, M5 и живые отправки без нового разрешения владельца.

## Ранее — MULTICHAT.03.3: владение документами каналов

Сделан изолированный backend владения: [cli_dispatcher/gpt_channels.py](cli_dispatcher/gpt_channels.py), тесты [tests/test_gpt_channel_ownership.py](tests/test_gpt_channel_ownership.py), техника [docs/parts/21-multichat-03.3.md](docs/parts/21-multichat-03.3.md). На диске хеш lease и процесс-владелец; секрет не пишется. Живой одноканальный путь не переключался. Проверено: 34 теста реестра/владения, расширенная регрессия 174 passed. Commit/push нет.

## Ранее — MULTICHAT.03.2: совместимость реестра с одноканальной конфигурацией

Укреплён слой хранения и добавлена явная идемпотентная миграция: [cli_dispatcher/gpt_channels.py](cli_dispatcher/gpt_channels.py), тесты [tests/test_gpt_channels.py](tests/test_gpt_channels.py), техника [docs/parts/20-multichat-03.2.md](docs/parts/20-multichat-03.2.md). Живой одноканальный путь не переключался. Миграция на рабочих данных не выполнялась. Проверено: 21 тест реестра, профильная регрессия вместе 146 passed. Commit/push нет.

## Ранее — MULTICHAT.03.1: постоянный реестр каналов

Сделан только слой хранения: [cli_dispatcher/gpt_channels.py](cli_dispatcher/gpt_channels.py), тесты [tests/test_gpt_channels.py](tests/test_gpt_channels.py), техника [docs/parts/19-multichat-03.1.md](docs/parts/19-multichat-03.1.md). `binding_id` используется как id канала. Живой одноканальный путь не переключался. Проверено: 11 новых тестов, профильная регрессия вместе 136 passed. Commit/push нет.

## Ранее — MULTICHAT.02: изолированная проверка нескольких чатов

Владелец одобрил направление после MULTICHAT.01: один Bridge, одно расширение, несколько бесед, неизменный адрес возврата, независимые автопередача/автовозврат, запрет перенаправления, индивидуальный и глобальный STOP.

Сделано только изолированно. Действующие `native_store`, `native_host`, worker, очередь возврата и Production не переписывались. Стенд: `experiments/multichat_02/`. Контракт: [docs/parts/18-multichat-02.md](docs/parts/18-multichat-02.md). Состояние: MAP, раздел MULTICHAT.02.

Проверено: pytest 27 passed; изолированный headless Chrome 159 на локальных страницах подтвердил `tabId`/`documentId` для двух вкладок, reload, SPA, повторного открытия. ChatGPT, cookies и установленное расширение не использовались. Commit/push нет.

Не начинать MULTICHAT.03, M5 и живые отправки без нового разрешения владельца.

## Ранее — M9.13.27: актуальная сборка расширения и проверка активации CONTEXT.02/03

Завершённое задание `4d2c7ba3` (входящая №707) проверено по сохранённой диагностике: `answered`/`sent`, сессия `00001011` совпадает с baseline, `compactions total=0 / during_task=0 / reason=format_unverified / reliability=observed / store_rows=5097`, `acp_diagnostics.usage updates=0`. Baseline для `mode: ask` без явной сессии взят по фактической сессии — CONTEXT.02 подтверждён напрямую. `usage_update` установленный CursorCLI не передаёт вовсе, поэтому заполненность контекстного окна недоступна и не вычисляется.

Причина прошлого ISSUE устранена. Установленная unpacked-копия — `work/bimg2b/extension_test`. Сборка сделана штатным `tools/build_extension.py` в staging `work/m91325-staging/extension_test` и применена `tools/update_extension.ps1` (план 2 файла, затем применение). Изменились только `worker.js` (`119e2217…` → `7e1555f5…`) и `build-info.json`; манифест, разрешения, имя, версия и ID не менялись, `key` нет. `build_check.state` перешёл из `source_changed` в `match`. Резервные копии: `work/m91325-staging/backup-installed-20261228-162521` (полная) и `work/m91325-staging/backups/20261228-162542` (штатная, откат `-Rollback`).

Проверено: `build_extension.py --check` → `verified`, `tests/test_m05_switch_rehearsal.py` 5 passed, строгий скан на секреты — 0, посторонних файлов нет. Активная очередь: `captured=0`, `pending=1` (текущее задание), `uncertain=0`, `blockers=[]`; №684 `abandoned` без повтора; исходящие 42 uncertain не менялись. Активация в Chrome не подтверждена: нужен Reload расширения, перезапуск Bridge не требуется.

## Ранее — M9.13.26: чрезмерная блокировка входящих команд и диагностика

Реальная запись `events_archive` №684: `state=abandoned`, `result=uncertain`, `reason=execution_outcome_unconfirmed`, `target=Helpdesk`, `owner_pid=1168` (умерший Production), принята 26.12, переведена в `uncertain` при восстановлении 28.12 12:42. `NativeStore.receive` отказывал любой новой записи того же pin и привязки, включая `bridge: list_agents`, одним кодом `pending_or_uncertain` без номера и причины. №703 прошёл только после ручного закрытия. Отдельного дефекта восстановления нет: `uncertain` — правильное состояние брошенного исполнения, снять его может только владелец.

Исправление на диске. В `command_format.py` добавлены `READ_ONLY_ACTIONS` и `read_only_command(text)`: чтением считается только сообщение, целиком состоящее из одной управляющей строки с точной арностью (`list_agents`, `list_projects`, `list_models`, `list_sessions`, `catalog`, `models`, `sessions`). Задачи, `target:`, метаданные, `transfer_agent`, `rollback_agent`, `create_agent`, `update_agent`, `select_agent`, `create`, `select`, неизвестные и неоднозначные формы, лишние строки блокируются как раньше. Дедупликация `response_id` идёт до проверки блокировки, поэтому исходная команда не может быть принята повторно; pin, документ, lease, `binding_id`, `binding_epoch`, STOP и эпоха проверяются без изменений. Независимость проектов не включена: разные alias и `session_id` не доказывают независимость, `repo_key`-мьютекс живёт в очереди, поэтому оставлена консервативная блокировка — решение вынесено владельцу.

Диагностика: `IncomingBlocked.blockers` (`id`, `target`, `at_ms`, `age_ms`, `reason`, `state`, без текста и секретов) отдаётся native host, расширением и мини-пультом; пользователь видит «№684 для Helpdesk — неподтверждённый результат выполнения. Откройте историю и проверьте запись. Автоматический повтор не выполняется» и число записей, если их несколько.

Проверено: новые `tests/test_inbox_read_gate.py` (36) и `tests/test_inbox_read_behavior.py` (3, реальный stdio native-host как подпроцесс). Смежная регрессия 91 passed, BRIDGE.CONTEXT.02 — 53 passed без регрессии, UI `tsc` чисто и vitest 79 passed, временная сборка вне `dist`. Для активации нужны обновление расширения, пересборка UI и перезапуск Production.

## Ранее — M9.13.25: достоверность счётчика контекста CursorCLI ACP

Независимый аудит Codex (BRIDGE.CONTEXT.01) назвал три дефекта; все три подтверждены на фактических базах. Первый: в Ask без явного `session` начальное измерение бралось до определения сохранённой ACP-сессии (пустой id), поэтому все такие задания давали `compactions_during_task: unknown`. Второй: нулевое обнаружение сводок помечалось `reliability=confirmed`, из-за чего «сжатий нет» не отличалось от «формат не распознан». Третий: `last_at` подставлялся из mtime `store.db`.

Исправление на диске. Один `_acp_session_target` определяет сессию до измерения и одинаково для Ask без session, Agent, явного session и новой сессии; baseline при новой или пустой сессии — `baseline_missing`, не ноль; несовпадение сессий даёт `session_changed` вместо вычитания. `count` = обнаруженные сводки, `reliability` ∈ `confirmed|observed|partial|unavailable`, `reason` — `format_unverified`, `archive_missing`, `archive_mismatch`, `store_unavailable`, `store_missing`, `baseline_missing`, `session_changed`, `run_interrupted`. Ноль печатается как `0` с оговоркой. Mtime SQLite и сегмента больше не используются: дата только из `- Timestamp:` архива. В заголовок результата добавлена третья строка `compactions_note` (после `---`), старые payload'ы не переписываются. ProjectContext показывает обнаруженное число и отдельно «Последнее сжатие: Неизвестно». В `acp_diagnostics.usage` — только счётчики и флаги наличия, без текстов и кадров.

Проверено: реальные базы `00001012` 0/observed без даты, `00001013` 10/confirmed/архив 10, `00001011` 0/observed, `00001001` 16/confirmed/архив 16. Новые тесты 19 + 9, профильная и смежная регрессия 207 passed, UI `tsc` чисто и vitest 79 passed, временная сборка вне `dist`. Для активации нужны пересборка UI и перезапуск Production.

## Ранее — M9.13.24: автовозврат, размер кадра и очередь

Диагностика M9.13.23 подтвердила две причины зависания: ASCII JSON раздувал кириллический кадр выше `MAX_FRAME=128000`, а `_poll` оставлял такую запись `pending` и не выдавал следующий результат той же привязки. SKILLS.S1 `1f63d7da-…` имел кадр 135696 байт при UTF-8 57512; SKILLS.S2 `0a0dbb17-…` ждал за ним. Оба текста владелец уже вставил в ChatGPT вручную.

На диске кадр считается и передаётся общим UTF-8 сериализатором. Слишком большой результат получает устойчивую причину и выходит из автовыдачи, не помечаясь доставленным. Для S1/S2 в `owner-manual-returns.json` добавлены точные identity; копия состояния лежит в `%LOCALAPPDATA%\Bridge\state\gpt_return\backup-m91324-20261227T142315`. Работающий Production очередь сам не закрыл: обе записи ещё `pending`. Native host Chrome уже перезапустился в 14:29 и читает новый `native_host.py`; Production 15668 и `desktop_ui/dist` от 22.12 ещё старые.

Проверено: профильный pytest 111 passed, TransferMini 61, изолированный native host/relay и изолированная история UI. Живые отправки в ChatGPT не выполнялись. Для активации владельцу нужно сохранить файл ручных закрытий, собрать UI и штатно перезапустить Production. Повторно вставлять S1/S2 нельзя.

## Ранее — M9.13.22: запуск Bridge после перезагрузки Windows

После перезагрузки 26.12 Bridge не стартовал: устаревший `return-endpoint.json` хранил PID **1168** прошлого Production, `_pid_alive` принимал ACCESS_DENIED за живой процесс, relay отвечал `owner_conflict`, launcher завершался с `production_return_endpoint_unavailable`. Ярлык, Python 3.12, dist и данные были на месте. Исправление: владелец relay проверяется по фактическому списку процессов, а не только по `_pid_alive`. Штатный `Bridge.lnk` поднял Production PID **21180**, окно готово, 14 агентов и привязки сохранены. Тесты 73 passed. Commit/push нет.

## Ранее — M9.13.21: изоляция проектов при подготовке контекста

Причина (диагностика M9.13.20): `_context_resolve_project` падал в fallback `_logical_id(project_id, repo) == project_id`. `_logical_id` возвращает сам `copy_id`, когда у каталога нет `source_origin`, поэтому условие было истинно для всех записей реестра и `matches[0]` давал первый по порядку репозиторий — Bridge. Перенос Helpdesk получал README, plan, MAP, DEV_HANDOFF и AGENTS проекта Bridge, сохраняя собственную историю сессии.

Исправление на диске. Резолв идёт от реестра: `project_id` → множество папок агентов с этим id; одна папка — проект, несколько — отказ «Неоднозначный проект», ноль — точное совпадение ключа или отказ «Неизвестный проект». Перенос дополнительно сверяет разрешённый проект с `agent.repo`. Оба пути (управляющие команды ChatGPT и интерфейс Bridge) идут через один backend. `_project_layout` выбирает Git в корне либо в единственном репозитории первого уровня; несколько — `ambiguous_repository` без угадывания. Документы ищутся в порядке репозиторий → корень проекта, в каждом: корень, `docs-local`, `docs`; поддержаны `PLAN.md` и `HANDOFF_CURRENT.md`. Границы проверяются после `resolve`, обход — только проект и его прямые дети. Нет документа — источник недоступен и `incomplete=True`, чужой текст не подставляется.

Проверено чистыми функциями, только чтение: Helpdesk → `C:\Dev\DS\Helpdesk`, Git `C:\Dev\DS\Helpdesk\helpdesk` (`dev2` @ `45734b2d`), README из репозитория, PLAN/MAP/HANDOFF_CURRENT из `docs-local`, 3819 символов, `incomplete=True` (нет AGENTS.md и ARCHITECTURE.md); BridgeCursor — 6681 символ, `incomplete=False`; SubRipper → `C:\Dev\DS\YouTube_Translator`, 3245 символов, `incomplete=True`. Чужого текста Bridge нет. Новый `tests/test_project_context_isolation.py` — 9 passed; смежные наборы 79 + 59 passed. Файлы Helpdesk и других проектов не менялись, привязки и переносы не трогались. Для применения нужен перезапуск Production.

## Ранее — M9.13.19: актуальный этап в переносе и счётчики сжатий в заголовке результата

Два точечных изменения перед закрытием этапа. Первое: текущий этап переноса больше не обрезается на 190 символах и не выводится из максимального номера в документах. `prepare_project_handoff` собирает этап из документов: строка «Сейчас:» из `plan.md` (до 520 символов), живой раздел «Текущая работа …» из `DEV_HANDOFF.md`, верхний раздел реализации из `MAP.md` (без строки Git — она остаётся в разделе Git). История («Ранее — …») не используется. Реализация универсальна: маркеры разделов, без привязки к M9. Второе: для заданий CursorCLI в `BRIDGE_RESULT` появились `context_compactions` и `compactions_during_task`. Переиспользован локальный `read_compacted_context`/`public_compaction`: снимок до задачи, чтение после, разница только для той же сессии. Недоступный, частичный (`reliability != confirmed`) или уменьшившийся счётчик даёт `unknown`, смена сессии — `unknown` в обоих полях. Сбой метрик не влияет на исполнение и возврат, дополнительных запросов к моделям нет. Поля стоят после разделителя `---`, чтобы совместимость квитанции установленного расширения не менялась.

Проверено: `test_compaction_counters.py` — 11 passed (нет сжатий, рост счётчика, неизвестные данные, смена сессии, неизменный конверт для Codex); `test_transfer_stage.py` — 8 passed (длинный этап не обрезан, этап из документов, разделение состояния проекта и истории, лимит сохраняет ограничения и этап). Смежные наборы: 117 + 162 passed. Актуальный этап `M9.13.19` присутствует в сформированном контексте BridgeCursor (6834 символа, `incomplete=False`). Для применения нужен перезапуск Production.

## Ранее — M9.13.17: компактный перенос получает содержимое последних результатов сессии

M9.13.16 снял блокировку из‑за 14 архивных результатов Codex, но `prepare_session_transfer` передавал статистику результатов вместо их содержимого, а живой путь вызывал генератор с пустыми `result_rows`. Исправление на диске: `read_result_rows` отдаёт тексты и принадлежность привязанных записей; генератор включает последние содержательные задания и ответы переносимой сессии, при наличии — последнее Cursor summary этой сессии; чужие результаты и логи не входят; лимит 12000; исторические задания только справочно.

Проверено чистыми функциями на данных Production, только чтение: `M9TransferTest` — 7007 символов, 8 разделов, три контрольных сведения из результата `c1eb852c-…` на месте; `BridgeCursor` — 11593 символа, 8 разделов, чужие контрольные маркеры не попали. Файлы Production не изменились. Тесты: 55 + 57 passed. Documentation Gate `ok: true`. Живой перенос не выполнялся. Для применения нужен перезапуск Production.

## Ранее — M9.13.16: закрытые исторические результаты другого исполнителя больше не блокируют перенос

Причина подтверждена на фактических данных Production, не гипотеза: в общей папке Bridge пять исполнителей, у `Codex` нет `chat_id`, поэтому его владелец в `ambiguous`. Ровно **14** исторических результатов Codex без `session_id` (6 `stopped`, 6 `error`, 1 `abandoned`, 1 `uncertain`) имеют закрытые архивные записи inbox, но `read_result_rows` возвращал `complete=False`, `handoff_state` — `incomplete=True`, и перенос отказывал строкой «Контекст переноса неполный».

Исправление на диске: `context_lifecycle.read_archive_closures` читает `events_archive` только на чтение; `_closure_of` связывает результат с архивной записью по устойчивому `task_id`, а `project_id`/`alias`/`chat_id` сверяет только когда архив их записал (отсутствие поля — не подтверждение и не противоречие); `_ambiguous_verdict` снимает блокировку только при доказанном закрытии и отсутствии текущей работы. Блокируют по-прежнему активные операции, `unconfirmed_pid`, записи текущего проекта и его alias, записи без проверяемой архивной связи и недоступные обязательные источники. `uncertain`/`abandoned` дают отдельное предупреждение с риском и не повторяются автоматически; содержимое чужих результатов в контекст не попадает.

Проверено чистыми функциями на данных Production, только чтение: `M9TransferTest` и `BridgeCursor` — 81 привязанная запись, 14 закрытых (2 с риском), 0 недоказанных, `incomplete=False`; файлы результатов и inbox не изменились. Контрольный `c1eb852c-…` учитывается как `answered` с сохранённым результатом. Тексты результатов в передаваемый промпт не попадают — это свойство генератора, не нового фильтра.

Тесты: новый `tests/test_context_ownership_closures.py` — 12 passed; широкая регрессия 15 файлов — 205 passed. Documentation Gate `ok: true`. Живой перенос, ACP-сессии и запросы к моделям не выполнялись.

## Ранее — M9.13.12 нашёл и исправил причину сбоя transfer_agent из inbox №623

Сейчас 22.12: причина **доказана воспроизведением**, не гипотеза. В `_run_gpt_agent_command` вызов `dict(ok=True, **execute(...))` падал с `TypeError: dict() got multiple values for keyword argument 'ok'`: `gpt_agent_commands._transfer_agent` уже возвращает свой `ok`. `TypeError` не ловился (ловились только `ValueError`/`PermissionError`), исключение выходило из `on_agent_control`, и `bridge_gate` записывал начальное `'uncertain'`. После устранения первого `ok` всплыл второй такой же конфликт — по `action`.

Исправлено: результат собирается через `setdefault('ok')` и `setdefault('action')`; непредвиденные исключения классифицируются как `control_failed:<Type>` с этапом, без текста и секретов. Отказ до побочного действия остаётся доставленным ответом (`sent` + `ok:false`), а не молчаливым `uncertain`. Автоматического повтора нет.

Второй доказанный дефект: `transfer_cursor_cli_acp_session` вызывал `authorize_manual()`, который сбрасывает `_stopped` в False, из-за чего STOP во время подготовки контекста стирался. Добавлен `authorize_internal()` — выдаёт permit, не снимая STOP; перенос переведён на него.

Тесты: `test_control_transfer_path.py` (8), `test_control_transfer_dispatch.py` (4, полный путь через `dispatch_once` с настоящим inbox/source/digest/lease), `test_control_transfer_ui_blocking.py` (4, блокировка и STOP) — 16 passed. Широкая регрессия 160 passed. Documentation Gate `ok: true`.

Подтверждён риск: control-перенос выполняется синхронно внутри `get_auto_transfer_live_state`, поэтому опрос UI ждёт полного завершения. STOP работает — проверяется до `session/prompt` и срабатывает за секунды. Рефакторинг не делался, дефект не доказан.

Для применения нужен перезапуск Production: исправлен Python-код. Production, реестр, расширение и настройки не менялись. Commit/push нет.

## Ранее — M9.12 изолированная приёмка 19/19 PASS

Сейчас 22.12: `tests/test_m9_transfer_acceptance.py` прогоняет настоящий `DesktopApi` → `DesktopService` → `MultiAgentHub` → очередь/маршрутизацию → настоящий `AcpCursorClient` против локального ACP-скрипта → сохранение `agents.json` → повторное чтение после перезапуска → rollback → маршрутизацию после возврата. Имитированы только процесс CursorCLI, изолированный профиль и транспорт доставки ChatGPT. Покрыты: сохранение alias/agent ID/project ID/model с `reasoning_effort=high`/mode/repo, порядок `set_mode → set_config_option → prompt`, ограничения владельца без секретов, задание после переноса и после возврата, отказы `session/new` и модели, падение, пустой и чужой ответ, устаревшая карточка, двойное нажатие, неполный контекст, задание во время переноса, STOP, однократное уведомление без доставки в изменившийся чат.

Найден и исправлен дефект M9.11: RPC-прокси передавал keyword-аргументы в `_call(method, *args, startup_log=None)`, поэтому живая кнопка падала с `TypeError`. Прокси переведён на позиционные аргументы, `transfer_from_ui`/`rollback_from_ui` принимают `expected_session_id` позиционно. Одна попытка исправления, остановка не потребовалась.

Проверки: acceptance 19 passed, backend 120 passed, UI 195 passed, Documentation Gate `ok: true`. Живой перенос и приёмка владельцем не выполнялись. Production не перезапускался. Commit/push нет.

## Ранее — Production 7804 принят по загрузке, сохранности и STOP; №572 в очереди

Сейчас 21.12 16:33: владелец сам перезапустил Bridge. Production **7804** с 16:15:52, relay порт 59130, ACP **8196**, native host на 16:31 cmd **2392** / python **19956**. Этот ход процесс не останавливал и не перезапускал. Python стартовал после патча классификации 13:15–13:16; живой Контекст показывает UI 21.12. Сохранены 11 агентов, prefs, каталог, 10 контекстов, №561 SHA `b03122d1…`, №563 `answered`. Return pendingish 0, исторические `uncertain` 28 не трогались. Inbox №571 — текущая команда BridgeCursor. Контрольный №572 BridgeDocs захвачен с маркером `BRIDGE_PROD_ACCEPT_OK` и ждёт mutex общей папки. Адресный STOP SearchCodex подтверждён, глобальный STOP не нажимался. Commit/push нет.

Повседневный мини-пульт после рестарта работает. Дальнейшую разработку Bridge не продолжать: после возврата №571 проверить маркер №572 и поставить Bridge на паузу. M5 не начинать.

Повторные проверки 21.12 15:05: ACP/return 111 passed, смежные 91 passed, полный pytest 1802 passed / 64 skipped, Documentation Gate `ok: true`. UI 16:08: `npm.cmd run build` PASS, CSS isolation OK. Commit/push нет.

READ-ONLY исследование store.db остаётся верным: compacted summary — не сводка M4 и не ACP `compaction_update`. Подробности в MAP.

Инструкции ChatGPT сверены с парсером и опубликованы отдельной веткой, без кода Bridge и без 20 ahead-коммитов. Канон: [BRIDGE_PROTOCOL.md](BRIDGE_PROTOCOL.md). Управление — `@bridge` + одна строка `bridge: …` без `target:`. Задание — `@bridge` + `target: <alias>`. Подробности в MAP. Рабочая ветка локально по-прежнему `90305eb`, origin рабочей ветки `34028fd`.

D3 проверил обнаружение навыка обоими агентами и запуск Validator через CursorCLI. По результатам независимого аудита Validator теперь сообщает об ошибках Git, читает индекс без записи и проверяет Workdir и историю коммитов, включая revert. Подробности и результаты проверок — в MAP. Автозапуск Validator в Codex sandbox отложен. Если штатный Python недоступен, навык сообщает, что проверка не выполнена.

Минимальный выпуск M4 реализован локально. Владелец предварительно одобрил
дизайн стенда. Точечно исправлены обрезка списка над STOP, фильтр сессий
выбранного проекта, прокрутка карточки после выбора и показ сжатий только
при подтверждённых `count` и `last_at`. Стенд: `work/m4-visual`.
После GO владельца `desktop_ui/dist` собран 20.12 в 19:40; копия 18.12 лежит в
`work/m4-production-dist-backup-20261220-193922`.
Сценарий приёмки в [плане M4](plan.md#m4--контекст-и-передача-работы).

После исправления сводки: `tests/test_context_lifecycle.py` — 10 passed,
`npm test` — 183 passed, `npx tsc --noEmit` — ok. После перезапуска живой
мини-пульт PID 18916 готовит и копирует сводку BridgeCursor. Снимки:
`work/m4-visual/m4-restart-mini-context.png`, `m4-restart-copy-after.png`.
Передача PNG в ChatGPT недоступна, пока не реализован M5.

Дерево содержит прежний WIP и документы D1–D3. Ветка `cursor/autonomous-project-loop-f69a`,
HEAD local `90305eb`, origin `34028fd`. Commit/push этой линии не выполнялись.
Актуальный Production — PID 7804 с 16:15:52, не исторические 5128/18916/21620. Повторный «Выход» без необходимости не делать.
Состояние `%LOCALAPPDATA%\Bridge` не удалять.

Ревизия документации 20 декабря: дубли и старые handoff перенесены в
[docs/archive/superseded/](docs/archive/superseded/), отчёты M0/B — в
[docs/archive/reports-2026-12/](docs/archive/reports-2026-12/). Индекс:
[docs/archive/README.md](docs/archive/README.md). Удалены только пустой
`_launch_probe.log` и октябрьский `_launch_error.log`. M4 WIP, Production
и runtime не менялись.

## Закрытые этапы M0.5c и B1/B2

M0.5c принята. B1/B2 закрыты владельцем по офлайн-приёмке и трём живым
E2E Codex с квитанциями. Живой CursorCLI E2E в рамках B не завершён.
Точную причину прежнего `send_permit_expired` не установили. Он перенесён
в существующий план транспорта P0–P4 в MAP. Дополнительных проверок B
не проводить. При последней живой сверке оба режима автоматизации были
выключены. [Результаты M0.5c — локальный оригинал](docs/archive/README.md),
[офлайн B](docs/archive/reports-2026-12/BRIDGE_ARCHITECTURE_B_FINAL.txt),
[три живых замера — локальный журнал](docs/archive/README.md).

## M0.4.1 / M0.5a — офлайн-подготовка переключения

Утверждённый вариант А сохраняет JSON. Полная запись задачи пишется до
извлечения из очереди. После аварии хаб сохраняет неподтверждённый исход
в карантине и блокирует повтор. Владельца определяют по PID и времени
создания. На момент M0.5a реальные записи №469 (`pending`) и №495 (архив)
не менялись.

Готовы [switch](tools/bridge_m05_switch.ps1) и [rollback](tools/bridge_m05_rollback.ps1).
По умолчанию они диагностические. Офлайн-репетиция использует отдельный
Production и файлы-заменители для реестра и списка процессов. Старый native
host с открытым портом переживает изменение регистрации, поэтому скрипты
проверяют, что он завершён до резервирования и активации. Откат сохраняет
новый Production. [Регламент и M0.5c](docs/parts/17-m05-switch-procedure.md),
[итоговый отчёт](docs/archive/reports-2026-12/BRIDGE_M0_5A_FINAL_REPORT.txt).

Apply M0.5b и последующая M0.5c выполнены. Sandbox не запускать вместе
с Production.

## Исторический снимок от 2026-12-19 ~19:05, до живой приёмки

| | |
|---|---|
| Ветка | `cursor/autonomous-project-loop-f69a` |
| HEAD | `5c22d69` · upstream `origin/cursor/…` · **ahead 19** |
| Runtime | Production `launch_production.py` PID **15032**, окно `Bridge Production — проекты и задачи`. Sandbox не запущен |
| Native host | ещё не подключён: Chrome не перепривязан после Apply |
| Данные | Production `%LOCALAPPDATA%\Bridge` (`BRIDGE_PRODUCTION`); Sandbox `%TEMP%\Bridge-React-R2-hello` сохранён |
| Реестр | 10 агентов |
| Очередь возврата | 361 элемент: `sent` 287, `uncertain` **27**, `not_attempted` 29, `cancelled` 14, `archived` 4 — живая, число меняется |
| Расширение | на диске 0.2.6 build `20cedec811d365f9…` после Apply; Chrome ещё не перезагружал карточку |
| Модель исполнителя | владелец переключил на **Auto**; в реестре `BridgeCursor` → `default[]`, `SubRipper`/`TV_Bot` → `auto`. Живая модель ACP-сессии офлайн не проверяется |

**ACP-авторизация.** Блокер 18.12 — истёкший access-токен + `NO_OPEN_BROWSER=1` → JSON-RPC `-32602`. Закрыт владельцем, новый токен до **16.02.2027 22:03**. Диагностика — [локальная диагностика ACP-авторизации](docs/archive/README.md).

**WIP.** `startup_log` проброшен `launch_react_r2.py` → `desktop_main.main(*, startup_log=)` → `desktop_fixture_main.launch()` → `DesktopApi.trace_ui_startup` для `get_snapshot` / `ui_ready` (+20 строк в `bridgeRpc.ts`). Это **начало P3-диагностики** (фазы и версии по ID события, без текста команды), а не отдельная фича.

## BACKLOG · не запускать

Архитектура согласована владельцем 18.12.2026. План M0–M5 и техника M0.1–M0.3 —
[part14](docs/parts/14-production-storage.md),
[part15](docs/parts/15-native-messaging-production.md), статус — [MAP.md](MAP.md).

| Направление | Что сохранить при проектировании |
|---|---|
| Production/Sandbox | Раздельные каталоги и идентичности экземпляров, исключить пересечение очередей и привязок |
| Постоянное хранилище | Перезапуск, резервирование, проверяемое восстановление и откат без повторов |
| Оригинальные папки проектов | Явный выбор режима, проверка пути и защита WIP. Не заменять sandbox автоматически |
| Проекты и исполнители | Стабильный проект независимо от alias, доступность нескольких исполнителей для одной папки |
| Мультиагентность | Развить существующие очереди и владение сессией, исключить конфликтующие записи |
| Отмена заданий | Различать запрос отмены, подтверждение и неизвестный исход. Сохранить глобальный STOP |
| Восстановление сессий | Проверять идентичность и фактическую загрузку. Не подменять продолжение созданием новой сессии |
| Контроль авторизации | Различать доступность CLI, вход, право операции и квоту. Не сохранять секреты |
| Улучшенная ACP-диагностика | Этап, код ошибки, длительность, версия, поддержка возможностей, replay и живые события отдельно |
| Context Lifecycle Management | [Исследование](CONTEXT_LIFECYCLE_RESEARCH.md). Вариант **B**. Раздельные метрики чата, сессии и аккаунта. Без автоматического перехода |
| Artifact Transfer (M5) | Файлы от исполнителя в ChatGPT: TXT/MD/JSON/логи, несколько вложений, проверка пути/размера/содержимого/секретов, подтверждение загрузки до отправки, дедуп и статус доставки, без перехвата фокуса. Сначала — проверка фоновой загрузки расширением. **Не реализуется сейчас** |

## Что уже сделано офлайн (M0.1–M0.3)

| Этап | Файлы | Проверки |
|---|---|---|
| M0.1 | `cli_dispatcher/storage_root.py`, `launch_production.py`, `tests/test_storage_root.py` | постоянный каталог, backup, миграция |
| M0.2 | те же + `--inbox` | два источника, обязательные данные как блокеры, идентичность сущностей, защита цели, staging, `rollback`, `backup_bundle`, `detect_writers`, `recover_interrupted_replace` |
| M0.3 | `cli_dispatcher/native_channel.py`, `tests/test_native_channel.py`, `experiments/chrome_handoff/test_channel_lifecycle.cjs` | независимость каналов, эпохи binding, отсев устаревших команд/возвратов, `ChannelLease`, план восстановления регистрации Windows |
| M0.4 | `cli_dispatcher/desktop_production.py`, `tests/test_production_runtime.py`, изменения `desktop_service`, `multi_agent`, `gpt_return`, `bridge_gate`, `native_host`, `native_store`, extension JS | фабрика Production без sandbox-маркера, эпоха на всём пути, карантин старых заданий, интеграционный тест полного цикла со счётчиками |

Тесты: `tests/test_storage_root.py` — 58, `tests/test_native_channel.py` — 41,
`tests/test_production_runtime.py` — 5 (полный цикл + карантин),
JS-набор `experiments/chrome_handoff/*.cjs` — 8 файлов PASS, сквозные
`m02_dry_migration.py` (18 шагов), `m03_dry_channel.py` (16 шагов),
`m04_first_launch.py`, `m04_isolated_build.py`, `m04_channel_conflict.py` — PASS.

**Граница проверки M0.4:** штатная миграция на синтетике проходит без повтора
исполнения и доставки. Аварийное окно карантина закрыто в M0.4.1 на
изолированных данных. Статус живого переключения см. в MAP.

Историческая точка M0.1–M0.3: HEAD тогда был `5c22d69`, ahead 19. Актуальный Git — таблица в начале этого файла. Локальные изменения нельзя считать опубликованными.

## Helpdesk S-03

Реализован и проверен, **не закоммичен** (push запрещён). `GET /files/{key}/meta` (presigned после проверки прав) + Bearer-стрим `GET /files/{key}`. Правила доступа подтверждены заказчиком: вложения — по правам просмотра задачи, аватары — всем аутентифицированным. Полный контекст — общий `C:\Dev\DEV_HANDOFF.md` §8.
