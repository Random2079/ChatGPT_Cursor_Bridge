# Пропущенная автопередача №5 — 2026-11-15

## Доказанный диагноз

Read-only production CdpEndpoint.read() обнаружил исходный ответ с BRIDGE_HANDOFF_OK_5 в Main, pin `6af2fef3-3c7c-83ed-80c8-b1e374a3d37f`, target `8DB0B695455A9455782283629F9BD016`.

- Baseline `35e4690f-d52e-463c-9d5a-e70cd86d3516`, индекс 3, receipt от 01:24:06.980 +05:00.
- Исходный ответ №5 `573955bd-4293-4e62-af9d-e33d1cb1aab7`, индекс 6. Не seen и не ignored; отправка не начиналась.
- Отменённый user turn `75b13058-bfd7-4daf-9335-19067a78eb57` ошибочно делал весь snapshot streaming=true. Реальный DOM не содержал Stop/busy; assistant turns завершены. Observe останавливался раньше preview/grant.
- После исправления snapshot streaming=false, №5 complete=true, но addressed=false: первая строка ответа — «ААА, ну всё, бро, ПОГНАЛИ! 😂🔥🌉», а @Cursor ниже. Это намеренный безопасный отказ маршрутизации. Извлечение произвольной команды из середины обсуждения не добавлялось.

## Минимальные изменения

GPT parser считает cancelled исторического user terminal, сохраняя блокировку настоящего busy и cancelled assistant. Observe/UI объясняют embedded @Cursor без создания preview или разрешения.

У Cursor выбранный Bridge Test `15a1f0d2-d5a4-4471-a3f6-fce5f218a111` сейчас находится в data-keep-alive-hidden под другой активной панелью `491805bd-cf9a-4ae3-8b87-ce4872eb2c79`. CSS и ненулевой rect ошибочно выглядели видимыми. Snapshot, catalog, composer guard и read-only closure verifier теперь учитывают hidden ancestor; endpoint честно возвращает cursor_main_chat_missing. Это текущее наблюдение, не доказательство состояния Cursor в момент появления теста №5.

Backend PID 33068 стартовал 01:12:29 из основной папки, после предыдущей правки baseline 01:09:44. Новые правки проверены отдельным read-only production endpoint process, не подменой модулей работающего GUI. UI click-through не заявляется; окно не перезапускалось.

## Проверки и сохранность

- 83 tests: auto_transfer_cdp, auto_transfer_close, cursor_composer_click_guard — PASS.
- Полный test_auto_transfer_dom: 45 PASS (112.07 s), включая cancelled/keep-alive регрессии.
- AutoTransferLivePanel: 22 tests PASS; production build PASS.
- Реальные read-only артефакты: work/handoff-five-check/original-five.json, streaming-flags.json, cursor-visibility.json, post-fix.json.
- SHA-256 пользовательских journal SQLite и auto_transfer_cdp/state.json совпали с protected.json после проверки. Старый abandoned не изменён.
- Никаких Send/insert/ARM, нового baseline, повторов №2–5, commit/push.

Следующий независимый тест требует отдельного разрешения и нового задания с @Cursor строго первой строкой всего ответа. Старый №5 не переигрывать. Перед новым тестом Cursor должен быть реально подтверждён; текущая cached панель этого не доказывает.
