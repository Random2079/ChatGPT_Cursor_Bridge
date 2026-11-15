# Автопередача — измерение переключения GPT, 2026-11-14

Режим: только чтение и навигация в одной принадлежащей Bridge вкладке. Ни Send,
ни ARM, ни Cursor/Project Loop/E2E не запускались. Все переключения подтвердили
новый URL, native conversation pin, composer и завершённость свежим snapshot.

Причины задержки:

- Старый путь заново подключался перед каждым probe и Page.navigate: 11–12
  WebSocket-соединений и 22–24 переключения фоновой emulation на один переход.
  Суммарное ожидание emulation в измеренных переходах — 7.2–10.1 секунды.
- Реальный JS-разбор composer/pin/messages быстрый: единицы/десятки миллисекунд.
  В matched замерах финальный composer ~1–2 ms, чтение message DOM ~1–2 ms.
  Runtime.evaluate иногда ждёт занятой страницы намного дольше собственного JS.
- Page.navigate полностью перезагружает ChatGPT. Штатной точной ссылки второго
  чата в загруженном DOM не оказалось; SPA-переход через внутренние API не добавлялся.
- React мог повторно подключать уже подтверждённый source-only чат после изменения
  ключа dropdown и ставить get_state RPC в очередь во время подключения.

Изменения:

- Один scope на open_gpt: один page CDP и background_page lease на проверки,
  Page.navigate и ожидание готовности. В конце scope соединение/lease закрываются
  через ExitStack, в том числе при ошибке. Вне операции DOM/ID/готовность не кэшируются.
- Внутри scope каждый probe заново выполняет production JS. Проверки URL/native
  pin/composer/messages и send/journal/Stop/pending/uncertain не сокращались.
  Таймауты и 200 ms шаг ожидания загрузки остались прежними.
- React показывает «Подключается…» сразу после выбора; не запрашивает get_state,
  пока выполняется RPC подключения, и не переподключает уже проверенный source-only чат.
- Уточнён только guard ВЫХОДА из source: старый lifecycle user-контейнера
  in_progress/cancelled не равен текущей генерации. По скриншоту и live DOM у
  «Помощь с фильтром GitHub» Stop/aria-busy/streaming controls отсутствовали,
  composer был пуст. Свежий navigation_idle разрешает лишь переход из него;
  неполный snapshot по-прежнему НЕ подтверждает готовность выбранного destination
  или отправку. Действующие Stop/draft и journal guards продолжают блокировать переход.

Сопоставимые живые переключения (не первый переход Help → Main и не no-op Main):

- Main → Dispatcher setup readiness: 16.285 s → 10.170 s.
  Page.navigate: 723 ms → 574 ms; после navigate до проверенной готовности:
  14.076 s → 9.382 s (включает обработку загрузки и validation, не чистое network time).
- Dispatcher setup readiness → Main: 17.703 s → 10.445 s.
  Page.navigate: 3890 ms → 338 ms; после navigate до проверки:
  13.184 s → 9.661 s.
- Повторная загрузка каталога/проверка выбора после restart: 6.856 s → 3.685 s.
  Это новый экземпляр каталога с реальным CDP, не перезапуск пользовательского окна.
- После оптимизации в каждом переходе одно соединение и две emulation calls.
  Target везде один: 09313C9B91900B7AB6FF249F7CE8A859. SHA журналов/tasks/sessions
  до/после совпали; последний выбранный чат Main сохранён.

Выборка небольшая; влияние сети/нагрузки/прогретого кэша не исключено, особенно
для Page.navigate. Это наблюдаемые времена этого прогона, не гарантия стабильных
10 секунд. Оставшиеся ~9 секунд включают загрузку/гидратацию ChatGPT и ожидание
ответов renderer; мгновенное переключение не заявляется.

Тесты: 147 backend PASS, 84 React PASS, production build PASS. Есть регрессии
на один lease/connection, свежий DOM после навигации, wrong pin, медленную загрузку,
cleanup после ошибки, активный Stop/draft, source-only повтор и RPC во время подключения.

Исходные замеры: work/chat-speed-profile-before.json,
work/chat-speed-navigation-before.json, work/chat-speed-navigation-after.json,
work/chat-speed-summary.json. WIP backup: work/chat-speed-checkpoint-bd7e13f6/.
Без commit/push. Для обновления открытого приложения нужно переоткрыть Bridge.
