# Cursor pre-Send composer mismatch — 2026-11-14

Причина доказана read-only на исходном неудавшемся payload, не предположение.
Task `f7d6dc2a-6852-4ab7-9dce-705bfe0127ff` остался uncertain; journal operation
`4af1694b0eb544998b73bf6787898bad` — inflight. Native Cursor chat ID:
`15a1f0d2-d5a4-4471-a3f6-fce5f218a111` (Bridge Test).

Сохранённый результат click guard: composer_changed_before_click, clicked=false.
В expected между первыми абзацами два LF, в got — пять. Диагностический got
ограничен 80 символами; для полного сравнения прочитан исходный send_payload
через SQLite mode=ro и DOM именно того Prompt (сейчас скрытого; активный другой
чат не переключался).

Редактор содержит 18 P-блоков. Соединение текстов блоков одним LF даёт исходные
616 символов и точное UTF-8 совпадение SHA-256:
`13c00b7a3bdc487b8d939080e90e469d0244e6471b46531f34bdca64feb47e2b`.
Текст не подменялся; innerText добавлял визуальные paragraph/newline separators.

Исправлен readPromptText в существующих insert/click helpers: ProseMirror читается
как P-блоки с сохранением реальных пустых строк и hard breaks; trailingBreak —
декорация, inline text сохраняется. Plain text fallback остаётся поддержан.
Неизвестные блоки/opaque attachments fail closed. Для legacy INPUT/TEXTAREA и
не-ProseMirror прежнее чтение сохранено. Сравнение expected/got не ослаблялось:
не добавлялись collapse whitespace, fuzzy matching, обход pin/grant или retry.

Исправленный helper отдельно выполнен на живом DOM только для чтения: UTF-8 exact
match=true. CLICK/INSERT/Enter/Send scripts в настоящем Cursor не запускались.
Journal и auto_transfer_cdp/state.json совпали по SHA до/после. Старые попытки,
блокировки, черновики и панели не менялись. Проверка успешной новой отправки
не выполнялась и требует отдельного разрешения после проверки журнала владельцем.

Диагностика: work/cursor-composer-diagnosis/ (не для публикации, содержит тестовый
payload); WIP checkpoint: work/cursor-composer-checkpoint-dabc4254/.
Код без commit/push. В работающем процессе новый Python helper появится после
обычного переоткрытия Bridge; перезапуск не снимает uncertain/inflight.

## Повторная проверка сообщения об ошибке, 2026-11-14

В настоящем journal по-прежнему четыре записи. Последняя — та же
`4af1694b0eb544998b73bf6787898bad`, созданная **20:20:43 +05:00**, с
`clicked=False`, uncertain/inflight. Lane task по-прежнему
`f7d6dc2a-6852-4ab7-9dce-705bfe0127ff`. Это сохранённая ошибка, не новая
неудачная отправка после исправления. Hash обоих пользовательских файлов совпал
с checkpoint; завершение/abandoned к ней не применялось.

Основной Desktop Bridge.lnk: pythonw.exe → основной repo/launch_react_r2.py,
WorkingDirectory = основной repo. Живой Python PID 42596 стартовал **23:40:21**,
тогда как исправленный cdp_cursor.py записан **20:38:09**. Launcher задаёт repo в
sys.path и запускает desktop_main в том же процессе. Модуль из памяти процесса
не извлекался и новая отправка для доказательства не запускалась. Проверены
путь/время процесса, исходники и свежий импорт того же модуля для RO DOM-проверки.

`got` формируется только в `_CLICK_SEND_JS`: `prompts.map(...slice(0,80))`.
Это список диагностических образцов потенциальных Prompt, а не несколько
сообщений. INSERT и CLICK используют общий `_CURSOR_COMPOSER_HELPERS`.
`auto_transfer_dom.snapshot_js` тоже читает visual draft, но для проверки наличия
черновика; он не формирует `got` и не выполняет сравнение перед кликом.

После открытия владельцем Bridge Test выполнен только readPromptText выбранной
native shell. 18 P-блоков → **616 chars**, exact UTF-8/SHA совпадает с journal.
innerText в том же живом DOM → **642 chars**, его байты отличаются. Ни insert,
ни click, ни Enter, ни Send не выполнялись. Итог без текста пользовательских
сообщений: work/cursor-composer-recheck/result.json.

Дополнительная регрессия использует точную исходную разметку и 616-символьный
текст; artificial innerText воспроизводит 2 LF → 5 LF, model-reader сохраняет
исходные байты. Реальная подмена текста продолжает блокироваться. В React
сохранённая uncertain-ошибка теперь подписана ID исходной задачи; raw error
и journal не переписываются. Новый UI появится после переоткрытия Bridge.
