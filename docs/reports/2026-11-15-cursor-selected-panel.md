# Выбранный Cursor Agent Chat среди нескольких панелей

## Доказанная причина на живом CDP

Read-only до исправления:
- GPT Main target 8DB0B695455A9455782283629F9BD016, URL/pin
  6af2fef3-3c7c-83ed-80c8-b1e374a3d37f, snapshot ok=true, streaming=false.
- Cursor target 610F7FBD2D4FD0580A44213335FF4403: promptCount=3/mainCount=3,
  cursor_prompt_ambiguous. В DOM три смонтированные видимые native shells:
  491805bd-cf9a-4ae3-8b87-ce4872eb2c79,
  **15a1f0d2-d5a4-4471-a3f6-fce5f218a111** (выбранный Bridge Test),
  f7f86e38-62dc-4c9a-b7d5-53bf56fe5df1. Во всех editor ID совпадал с shell ID.
- В auto_transfer_chats.json выбран правильный Bridge Test и тот же Cursor target.
  Это не устаревший pin: глобальное требование единственного Prompt отвергало
  нормальный мультипанельный Cursor. Панели не переключались/не закрывались.

Отдельная ошибка DesktopService: except при проверке Cursor стирал уже
подтверждённый GPT pin. Список показывал доступный GPT target, но парное подключение
ошибку; UI не различал две независимые проверки.

## Узкое исправление

snapshot_js принимает необязательный expected_cursor_pin. Без него прежнее
глобальное fail-closed поведение сохраняется. С ним выбирается ровно один видимый
Prompt в native main shell этого ID; panel/editor/tab identities проверяются
как прежде. Дубликат/отсутствие выбранной панели/Side Chat не допускаются.
Каталог сначала проверяет уже открытую выбранную панель без click.

Endpoint получает expected pin до первого read; все последующие reads/guards
относятся к той же панели. В существующем Cursor adapter _snap для автопередачи
использует этот scoped reader. INSERT/CLICK helpers через PinnedCdp получают тот
же native pin: поиск Prompt **и Send-кнопки** ограничен выбранной shell. Это не
просто ослабление раннего snapshot с сохранением глобального первого Prompt.
Default adapter вне автопередачи сохраняет прежнее поведение.

DesktopService отдельно хранит confirmed GPT/Cursor pins и сторону ошибки.
Cursor failure не стирает свежий GPT pin, но live_available/preview/observing
остаётся запрещённым для неподтверждённой пары. В UI это явно объясняется.

## Проверка и ограничение

94 backend/catalog/composer регрессий PASS + 7 scoped DOM PASS + 2 новых
partial-status/catalog tests PASS; 19 React панели PASS, build PASS.
Искусственный click-тест с двумя одинаковыми payload в разных панелях нажимает
только Send выбранной native shell. Ни один click/insert/Send script в настоящем
Cursor не выполнялся. Journal/lane SHA совпали с прежним protected checkpoint;
abandoned и tombstones не очищались.

Повторная post-fix read-only CDP-проверка **не выполнена**: exec approval reviewer
отклонил запуск из-за usage limit, а не заключения об опасности. Обход/повтор после
этого отказа не выполнялся. Native GUI-инструмент также недоступен. Работающий
старый backend не перезапускался/не патчился в памяти. Поэтому READY/GO к Live
не заявляется только по offline PASS.

Действие владельца: переоткрыть только Bridge и нажать «Проверить чаты для нового
задания» без разрешения передачи. Проверить два подтверждённых pin. Если остаётся
ошибка — её новый точный reason, без Send/ARM и повторов.
