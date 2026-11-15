# Cursor Bridge Test: ложные дубли из tool-карточек

## Живое воспроизведение

Backend PID 36180 запущен 2026-11-15 00:39:33 +05:00 из основной папки через
launch_react_r2.py. Предыдущие panel-scope файлы записаны 00:27–00:28, dist 00:30:
это актуальный предыдущий фикс, не другой worktree/ярлык. Новая правка tool cards
потребует переоткрытия Bridge; hot reload/инъекция в текущий процесс не выполнялись.

Cursor target 610F7FBD2D4FD0580A44213335FF4403, выбранный native pin
15a1f0d2-d5a4-4471-a3f6-fce5f218a111. На момент проверки две видимые панели,
выбранная shell/editor подтверждались. Scoped snapshot возвращал
identity_verified=true, reason=turn_ids_missing_or_ambiguous.

Причина доказана в одном DOM evaluation: две карточки
data-message-kind=tool / data-message-role=ai / data-tool-call-id различны, status
completed. У них нет собственного data-message-id. Парсер принимал их за ответы
ассистента и присваивал общий ID ancestor work-group:
120e28c1-0a28-444d-a5bc-d74b5e0ecd5d/t:call-9e8023ac-ec99-4a42-ab88-df0239b728d3-5
(в реальном атрибуте ID также содержит native suffix после LF).
Разные tool cards дали два одинаковых turn ID. Это не дубли обычных сообщений.

Артефакты без текстов сообщений: work/cursor-turn-check/live-structure.json,
diagnostic.json, tool-structure.json.

## Исправление и проверки

Только Cursor: известные tool cards с native tool-call ID исключаются из списка
диалоговых сообщений. Не-completed/неизвестный tool status оставляет busy;
tool без собственного ID fail-closed. У обычных human/assistant сообщений проверки
native ID и уникальности прежние; blanket dedup/hash/title IDs не вводились.

В UI dirty продолжал означать «новый выбор не подтверждён» после ошибки и
неправильно отображался как продолжающееся подключение. Реальный connecting теперь
отдельный transient state; ошибка скрыта только на время нового запроса, после
отказа spinner убирается, прежний preview остаётся недоступен.

Новый production CdpEndpoint создан отдельно только для read() на настоящих targets
(не runner/authorize/launch/deliver и не RPC текущего GUI):
- GPT Main 6af2fef3-3c7c-83ed-80c8-b1e374a3d37f: ok=true, 2 unique rows,
  draft=0, streaming=false.
- Cursor Bridge Test: ok=true, **10 unique rows**, draft=0, streaming=false.

Результат: work/cursor-turn-check/production-endpoints.json. Это настоящие
CDP-адаптеры, не mock. Ни одно сообщение не отправлялось и grant не создавался.
Legacy guard Main ok/unblocked; journal unresolved=0, последняя попытка
4af1694b0eb544998b73bf6787898bad остаётся resolved/abandoned. SHA journal/lane
совпали с protected.json текущего захода. История/черновики/блокировки не очищались.

Офлайн-регрессии: точная схема двух tool cards с общим group ID, сохранение отказа
при настоящем duplicate assistant ID, неизвестный tool ID/status, UI failure→без
spinner и без разрешённого preview. **77 backend/DOM и 19 React PASS, build PASS**.

Native GUI-инструмент отсутствует: визуальный click-through не заявляется. Для
обновления работающего окна — переоткрыть только Bridge, затем read-only
«Проверить чаты для нового задания». Live Send/ARM/E2E/commit/push не выполнялись.
