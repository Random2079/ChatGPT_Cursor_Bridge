# MULTICHAT.07.2 — штатный запуск изолированной сборки и доставка через DOM

Статус — в [MAP.md](../../MAP.md). Предыдущая сквозная проверка без DOM — [41-multichat-07.1.md](41-multichat-07.1.md). Этот этап должен был проверить реальный запуск изолированной сборки и доставку через `worker.js`, `content.js` и `return_dom.js` на двух тестовых вкладках. Сквозной сценарий A+B не запускался. Production, системная регистрация Native Messaging, установленное расширение, рабочие данные и профиль пользователя не менялись.

## Что проверялось

Read-only сверка штатного запуска:

- HKCU `com.bridge.experimental_handoff` → `%LOCALAPPDATA%\Bridge\native-host.json` → `bridge_native.cmd` с Production `config.json`;
- Production PID 17552 и native host PID 10324 не перезапускались;
- `tools/build_extension.py --check` → `verified` для установленного `work/bimg2b/extension_test`;
- на временном каталоге: `channel_registry` без флага даёт `single`, с флагом `isolated`;
- `ChannelLease.acquire()`, как в `make_production_service`, поколение не публикует; isolated `hello` без ручной публикации → `generation_missing`.

## Препятствие штатному запуску

Chrome подключает расширение к одному ключу Native Messaging. Сейчас он ведёт только в Production-каталог. Отдельный каталог Bridge нельзя подключить к временному профилю без смены этой регистрации или рабочего `config.json`.

Даже при отдельном каталоге штатный старт Bridge поколение не публикует. Worker включает isolated только после ответа host `channel_registry=isolated`, а этот ответ есть лишь при явном `gpt_channel_registry: "isolated"` в `config.json`. В Production и Sandbox флага нет.

Ручная настройка стендов 07.1 / IsolatedRig — флаг isolated, процесс-держатель `publish_bridge_generation` и запуск `native_host.py` с явным путём config — штатным запуском не является. Код продукта и рабочие настройки ради обхода не менялись. Этап остановлен.

## Что этот этап не делает

Не подменяет DOM имитацией доставки, не открывает пользовательский Chrome, не собирает расширение в установленный каталог (`build_extension.py` без `--check` пишет в `work/bimg2b/extension_test`), не начинает живую приёмку и следующий этап.
