# Завершение первой автопередачи: фактическое состояние и UI

## Что проверено в настоящих данных

Основной backend PID 25704 запущен 2026-11-14 23:47:02 +05:00 через
основной launch_react_r2.py. В journal по-прежнему четыре попытки, новая
отправка не появилась. Attempt 4af1694b0eb544998b73bf6787898bad уже имеет
resolved/abandoned с manual_resolved_at **23:47:15.713 +05:00**.

Lane f7d6dc2a-6852-4ab7-9dce-705bfe0127ff: stopped,
closure_outcome=abandoned, error пустой. Intent/note совпадают с journal,
сохранены preview_id/owner confirmation/evidence hash и owner_abandoned_unsent.
Task ID и attempt ID находятся в abandoned_operation_ids, command ID/payload SHA
сохранены в seen/used_payloads. Эти данные уже были такими при первом чтении
в этом заходе. Повторное завершение не выполнялось. Readonly prepare закономерно
отказал: «Нет незавершённой uncertain-попытки».

Свежий production inspect_cursor_unsent прочитал выбранный native Bridge Test
через CDP и локальную SQLite в mode=ro. Точный старый draft сохранён, pin совпал,
payload/operation IDs в доступной истории отсутствуют, чат idle. Все evidence
checks true. Это не серверная квитанция Cursor и не новая отправка.
Артефакт без текста сообщений: work/unsent-current-ui-check/read-only-evidence.json.
SHA journal и lane сравниваются с protected-before.json текущего захода, не с
прежним checkpoint до внешнего подтверждения.

## Что мешало показать результат

Владелец сообщил, что видит старую ошибку, несмотря на согласованное завершение.
React сохранял action error отдельно от authoritative backend state. Polling мог
получить abandoned, но не убрать старый local error. Основная строка статуса не
знала abandoned и показывала техническое stopped; восстановление выбора после
restart/polling могло автоматически начать переподключение к тем же чатам с
оставшимся черновиком и породить уже другую ошибку подключения.

Теперь authoritative переход этой задачи в stopped/abandoned убирает obsolete
local error и closure preview, показывает «Попытка завершена без отправки».
Без явного нового выбора/действия переподключение после abandoned не запускается.
Отдельное «Проверить чаты для нового задания» использует тот же существующий
readonly connect; не выдаёт разрешение отправки. Перед этим владелец должен сам
сохранить/убрать старый draft. Следующие реальные ошибки подключения не скрываются.
Проверка/завершение uncertain, journal, pin, payload bans и send adapters не менялись.

## Приёмка и предел проверки

27 backend-тестов и 18 React-тестов PASS, production build PASS, diff-check PASS.
Journal и lane SHA совпали с protected-before.json этого захода.

Изолированные backend-тесты проходят путь prepare → отдельное согласие →
abandoned → повторный опрос и запрет повторного завершения. React-тесты проверяют
отдельные кнопки, Stop, отказ, обновление извне, снятие только obsolete UI error,
восстановление состояния и отсутствие автоматического reconnect/send.

Управление реальным WebView окном недоступно в этой сессии: node_repl/Computer Use
tool отсутствует, WebView не имеет отладочного CDP. Кнопки настоящего приложения
агент не нажимал; offline React/RPC не выдаются за live GUI-приёмку.
Основной процесс не закрывался. Для загрузки новой сборки требуется переоткрыть
только Bridge; Chrome/Cursor и черновик не закрывать/не очищать автоматически.

Без Send/insert/ARM/E2E/commit/push; ProseMirror повторно не исправлялся.
