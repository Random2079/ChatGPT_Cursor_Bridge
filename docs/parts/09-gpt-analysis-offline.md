# GPT Analysis — synthetic BTC, точный preview и исследовательский ответ

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). Первый слой — самостоятельный
`GptAnalysisOffline`. Второй — `BridgeAnalysis`, отдельное host-разрешение и React UI.
`ProjectLoopRunner`, `TaskAuthorization` и готовность проектных задач не ослаблены.
Разрешение реального вызова выдаётся только отдельным явным подтверждением конкретного
preview; общий разрешающий флаг отсутствует. Этот этап проверен офлайн, реальных вызовов не было.

## Граница этапа

`cli_dispatcher.gpt_analysis.GptAnalysisOffline` принимает только конкретный
`OfflineAnalysisProvider` — встроенный искусственный ответ без CDP, API и Cursor.
Тип проверяется и при создании, и непосредственно перед запуском. `get_state()`
всегда сообщает `transport=offline`, `live_ready=false`, `live_send_supported=false`.
Никаких реальных grant/ARM или регистрации в `host_send_gate` этот код не делает.
Самостоятельный класс остаётся офлайн-only. React подключён к отдельному
`BridgeAnalysis` через RPC `DesktopService`; он не подменяет этот offline transport реальным.

## Вход и разрешение

- Только UTF-8 JSON до 64 KiB в явно указанной папке снимков.
  Ссылки/выход из папки/повторные JSON-ключи/NaN/неизвестные поля отклоняются.
- Простая схема v1: `synthetic=true`, `snapshot_id=synthetic-...`, `payload` содержит только
  целые `sample_count` и `signal_count` (0 ≤ signal ≤ sample ≤ 1000000).
  Дополнительно поддержан `btc_market_snapshot.v1` ниже (`source=synthetic` или `tvbot_*`).
  Счета, сделки и ключи запрещены. Локальный TV_Bot-адаптер не импортируется в Bridge.
- Пример: `tests/fixtures/gpt_analysis/synthetic_snapshot.json`.
- `prepare(path, selected_pin)` возвращает preview: operation UUID, snapshot ID,
  SHA-256 **исходных байтов**, размер, точный UUID чата и SHA-256 сформированного текста.
- `approve_offline(operation_id, selected_pin, confirm=True)` выдаёт одноразовый
  in-memory token на 5 минут. Это разрешение только искусственного теста.
- `run_offline(operation_id, token, selected_pin)` повторно проверяет файл, pin,
  токен и журнал. Даже изменение пробела требует нового preview. Подстановка
  другого снимка или другого pin не расходуется как успешная отправка.

## Журнал, Stop, рестарт

- Отдельные данные в `<data_dir>/gpt_analysis_offline/analysis_state.json`:
  requests + per-pin journal. OS lifetime lock не допускает двух сервисов на один журнал.
  `pending` записывается атомарно **перед** вызовом искусственного провайдера.
- `pending/uncertain` блокируют новый запрос в этот pin. Тот же snapshot ID или
  SHA-256 нельзя отправить заново даже с новым operation ID / другим pin.
  Нет retry, автоматического снятия блокировки или аналога `chrome_checked`.
- `sessions_paths` — явно переданные журналы обычного Bridge, читаются только RO
  через существующую проверку. Они перепроверяются до искусственного вызова.
  На этом этапе реальные пользовательские journals к сервису не подключались.
- Stop до вызова отзывает preview/token; Stop после начала сохраняет неопределённость
  доставки и блокировку. Входящий поздний ответ не превращает Stop в complete.
- После рестарта tokens отсутствуют. Незавершённая request → needs_user, а её
  pending/uncertain journal остаётся блокирующим. Повреждённые данные — fail closed,
  без сброса/удаления/возобновления.

## Результат

`analysis_results/<operation_id>.json` хранит отдельный офлайн-результат с snapshot ID,
SHA-256, pin и ответом. Проверяются точный pin и идентичность снимка/операции в ответе.
SHA файла результата сохраняется в журнале; `get_result(id)` проверяет его перед чтением.
Текст результата не является инструкцией исполнителю: перехода к Cursor/торговле нет.

## Синтетический BTC — контракт существующего экспортёра

- Код `btc_snapshot_export.py` / адаптер `btc_snapshot_from_local.py` изучаются только чтением.
  В Bridge нет импорта/запуска TV_Bot. Поддержан JSON `btc_market_snapshot.v1` с
  `symbol=BTCUSDT`, `source=synthetic|tvbot_*`, полями `cut_time_unix/cut_time_utc`,
  `timeframes/frames`, `notice`.
- Проверяется соответствие UTC и unix-границы T, поддержанные TF (`1m/5m/15m/30m/1h/4h/1d`),
  шаг/порядок/отсутствие дублей. В каждой свече `close_time=time+step_sec <= T`.
  Будущие/формирующиеся свечи отклоняются, не отбрасываются молча.
- `bars` допускает только `verified=true`, свечи на сетке, конечные согласованные
  положительные OHLC и неотрицательный объём. `unconfirmed` остаются `verified=false`
  с проверяемой причиной `off_grid/ohlc_inconsistent/negative_volume/no_finality_mark`.
  Они не повышаются до проверенных. Пропуски `gaps` пересчитываются по сетке и сравниваются.
  По контракту экспортёра verified отражает исходный final/sealed; Bridge проверяет
  экспортированное утверждение и инварианты, не выдаёт закрытие по часам за независимую
  проверку биржей. Исходные final/sealed экспортёр в JSON не сохраняет.
- Preview/отправка BTC требуют `verified_total >= 1`. Снимок только из unconfirmed
  валиден как файл, но `prepare` блокируется.
- Неизвестные поля, результаты сделок, NaN/Infinity, неоднозначные JSON-ключи и неверные
  типы запрещены. Если есть соседний `.sha256`, его значение должно совпасть с байтами.
  SHA всегда считается по исходным UTF-8 байтам, без пересериализации.
- BTC snapshot ID = `synthetic-<SHA>` или `tvbot-<SHA>`. Fixtures:
  `btc_snapshot_synthetic.example.json` (SHA `cd32ad48978c045bb2509d19fa5fa86fc9ab9031eeb4a06d3ca323f6d42cd5c2`),
  `btc_snapshot_tvbot_controlled.example.json` (контрольный sealed для offline).

## Единый парсер ответа

`parse_analysis_response` принимает только один bare JSON object или один полный
Markdown-блок с меткой `json`; снаружи допустимы лишь пробелы. Нет поиска первого
объекта среди постороннего текста, снятия нескольких блоков или ремонта JSON.
После извлечения проверяются ровно `operation_id`, `snapshot_id`, `snapshot_sha256`,
`synthetic=true`, непустая строка `analysis`. ID/SHA должны соответствовать preview;
дубли ключей, лишние поля, повреждённый Unicode и неоднозначность отклоняются.
Тот же парсер используется до подтверждения общего журнала и перед записью архива.

## Проверка

`python -m pytest -q tests/test_gpt_analysis.py`

Второй слой: `tests/test_analysis_ui_backend.py`, существующие `test_host_send_gate.py`
и `test_desktop_service.py`; `cd desktop_ui; npm test; npm run build`.
BTC/JSON/разрешения/ошибки атомарной записи: `tests/test_analysis_btc_and_response.py`.

Только временные снимки/журналы и встроенный offline transport. Никаких модельных
E2E, live CDP, ARM или обращения к TV_Bot. Приёмка UI/настоящего GPT здесь не заявляется.

## React и host-разрешение (второй слой)

- Вход «Анализ GPT» независим от выбранного проекта. Windows chooser выбирает JSON,
  source только читается; проверенные synthetic-байты импортируются в `state/analysis_inputs`.
  Перед согласием UI показывает исходный SHA, SHA запроса, pin, snapshot ID и весь запрос.
  Исходный и импортированный файлы перепроверяются перед разрешением.
- Единственный пользовательский шаг разрешения — `request_analysis(preview_id, request_id, pin, consent)`.
  Повтор request_id возвращает прежнюю операцию, не новый вызов. Внутренний offline-token
  архива не является вторым пользовательским согласием и не даёт live-права.
- `AnalysisAuthorization` привязан к exact payload/pin/snapshot/operation, живёт в памяти
  5 минут, разрешает одну отправку и запрещает execute. Host регистрирует его только
  из `DesktopService.request_analysis`. Общий `bound_submit` и `LiveSendGuardProvider`
  проверяют его; только затем предусмотрен существующий `ChromeGptProvider`.
  Хранятся точные UTF-8 байты запроса, SHA снимка, snapshot ID и путь. `require_preview`
  перепроверяет все связи. Поддельный grant отклоняется до изменения journal.
  Для анализа Chrome-провайдер всегда упаковывает этот контекст в TXT без нормализации
  CR/LF; в краткой инструкции и имени вложения используется тот же operation UUID.
  Общий проектный режим сохраняет прежний порог TXT и обработку переводов строк.
- Для offline-тестов разрешён лишь конкретный `OfflineAnalysisProvider` через конструктор,
  без сетевых адаптеров. Offline-grant запрещён в реальных adapter entry/attach/phase gates.
- `probe_analysis_readiness` использует существующие RO CDP + exact-pin/auth/composer/draft
  проверки, но не вызывает Cursor. Проверяет legacy и основной SessionStore, а также
  исследовательский journal. Проектный readiness по-прежнему требует Cursor.
- Основной `SessionStore.chrome_begin/finish` общий с проектными задачами. Сначала durable
  pending; только свой exact pending с живым grant распознаётся во внутренней gate-проверке.
  Чужое/изменённое состояние не перезаписывается. Сервис глобально busy на время анализа;
  обычная задача не запускается параллельно в тот же процесс. Stop маршрутизируется в анализ,
  отзывает grant и сохраняет uncertainty; после рестарта нет разрешения или auto-resume.
- Исследовательский архив UI: `state/gpt_analysis/analysis_state.json` и `analysis_results/`.
  Старый самостоятельный `gpt_analysis_offline/` сохранён, не мигрируется и не очищается.
  Ответ/его transport, snapshot ID, pin и SHA сохраняются отдельно от проекта и TV_Bot.
- `live_enabled` удалён. Readiness до согласия возвращает `can_confirm`, но не
  `send_authorized`. UI показывает полный запрос, SHA, pin и предупреждение об unconfirmed;
  «Разрешить один анализ GPT» подтверждает только этот preview. Конструирование provider
  и отправка возможны только в зарегистрированном host-контексте этого разрешения.
  До нажатия нет разрешения. В offline-тестах провайдер искусственный и подписан в UI.
- При временной блокировке файла Windows повторяется только атомарное переименование
  исследовательского state (до 5 попыток, суммарно до 200 мс). Провайдер не повторяется.
  При постоянной ошибке ранее записанный pending остаётся блокирующим после restart.

## Что ещё требуется перед одним live-тестом

Отдельное явное разрешение владельца и RO-preflight настоящего окна/чата (pin, вход,
пустой composer, отсутствие pending/uncertain). Затем подтверждение одного точного
synthetic-preview через UI. Код готов к запросу такого разрешения; настоящие GPT/Cursor,
модельный E2E и GUI-приёмка не выполнялись. Настоящие рыночные снимки TV_Bot остаются
отдельной задачей. Обход host gate или подмена offline-провайдера запрещены.
