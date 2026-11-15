# GPT Main: message_content_missing и ложная категория pin error

Read-only target: `8DB0B695455A9455782283629F9BD016`, URL
https://chatgpt.com/c/6af2fef3-3c7c-83ed-80c8-b1e374a3d37f.

На момент диагностики исходный message_content_missing не воспроизвёлся:
старый парсер уже отдавал ok=true, pin совпадал, последние текстовые turns были
читаемы. Первый образец: user d74d042e-ea4c-4d4d-9f0e-3dfbdbc99d4d,
assistant 9b987513-7b50-4b0e-b95f-e43f8de81e03. Это не объявляется ID проблемного
turn. В ходе проверки пользователь продолжал переписку, текущие IDs менялись.
Точное исчезнувшее сообщение и предположение image-only **не доказаны**.
Journal не содержит новой send-попытки с этим исключением; прежние 4 rows сохранены.

Доказанные дефекты кода:
- PinnedCdp одинаково называл любой !snapshot.ok ошибкой pin и подставлял reason
  вместо actual ID. Поэтому actual=message_content_missing не означал смену чата.
- Нетекстовый header поддерживался только для user + search-message wrapper + img.
  Assistant image, DIL native wrapper, audio/video/file не распознавались.
- Fallback generic assistant selection wrapper мог принять имя вложения за текст.

Минимальное исправление в auto_transfer_dom.py / auto_transfer_cdp.py:
identity_verified и pin отдельно от content reason/messageId; foreign pins
проверяются до чтения содержимого. Native media сохраняют ID, но text пустой и
non_text=true, имя вложения не отправляется. Неизвестный отсутствующий контент
остаётся блокировкой действия с корректной диагностикой, без подмены категории pin.
Наблюдатель требует complete текстовый assistant @Cursor; новые grants не создаются.

Проверки: 37 DOM-сценариев (включая уточняющий targeted run), 33 CDP и 81 core/catalog
регрессий прошли. Есть тест, что при content error вложенное действие не исполняется;
foreign pin по-прежнему запрещён. Проверены DIL IDs, обе роли, четыре типа media,
пустые контейнеры, ложное @Cursor в имени вложения, дубли и незавершённость.

Живой RO итог: ok=true, identity_verified=true, Main pin совпадает, streaming=false.
На последнем снимке 4 rows, явных текстовых команд @Cursor нет. history_loading=true
указывает UI загрузки старой истории, не завершённость или доказательство доставки.
Исходный сбой на реальном image-only turn не воспроизведён; такой кейс проверен
на искусственной DOM-разметке. Live передача/ARM/E2E не запускались.

Артефакты (без текстов переписки): work/gpt-content-check/live-before.json,
live-after.json, live-final.json. SHA journal и lane совпали с protected.json этого
захода. Никаких навигаций/ввода/Send/повторов/снятия блокировок/commit/push.
Обновлённый Python-парсер загрузится после обычного переоткрытия Bridge.
