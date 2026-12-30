# MULTICHAT.07.2-D1 — допуск изолированного канала

Отказ `binding_mismatch` при многоканальном приёме. Стенд — [07.2-C](44-multichat-07.2-c.md). Сценарий — `experiments/multichat_072c/stand.py --delivery`.

## Причина

Допуск команды шёл через одноканальную проверку. `DesktopService._check_production_task()` вызывал `screen_capture(stamp, self._native_epoch())`, где `_native_epoch()` читает `native-channel.json` — **единственную** привязку `config.json`. В isolated-режиме у каждой беседы свой `binding_id` и своя `binding_epoch` в `gpt-channels.json`. Штамп канала B не совпадал с единственной привязкой → `binding_mismatch` → `MultiAgentHub._execute_task` отправлял задание в карантин. Тот же дефект был в `inbox_recovery.admit_queued_capture()` (сверка с `runtime_epoch`) и в `desktop_production.make_production_service()` (стартовая `archive_stale_returns` по единственной привязке).

## Исправление

`GptChannelRegistry`-допуск вынесен в отдельную функцию `screen_channel_stamp(root, binding_id, binding_epoch, pin)` в `cli_dispatcher/gpt_channels.py`: читает реестр, требует существующий канал, не `disconnected`, совпадающую эпоху и — если задан pin — совпадающий pin. Отказы: `binding_missing`, `unstamped_after_rebind`, `channel_unavailable`, `channel_missing`, `binding_ambiguous`, `channel_disconnected`, `epoch_stale`, `pin_mismatch`. Чтение без блокировки: `write_state` публикует файл атомарной заменой.

Подключено в трёх местах, только при `gpt_channel_registry == 'isolated'`:

- `desktop_service._check_production_task()` — допуск задания и `should_stop` исполнителей.
- `inbox_recovery.admit_queued_capture()` — через `_capture_allowed()`; сверка pin идёт с pin строки inbox, а не с единственным `store.pin`.
- `desktop_production.make_production_service()` — стартовая очистка очереди возврата не применяется в isolated.

Защитные проверки не ослаблены: подлинность привязки, эпоха, pin, digest текста, время приёма и `source_epoch_matches` остаются. Одноканальный путь не изменён — там по-прежнему `screen_capture` против `native-channel.json`.

## Проверка

Headless Chrome, отдельный профиль, временный `com.bridge.multichat_test`, две локальные страницы `chatgpt.com/c/…` через перехват запросов. Обе вкладки: «Этот чат подключён». Команды A и B стартовали у разных исполнителей, результаты вернулись каждый в свой чат без перекрёстного текста; черновик A держал возврат до снятия настоящими клавишами. Подделка — задание с привязкой B в чате A — отвергнута: `pin_mismatch`.

Попутно исправлены три дефекта самого стенда, не продукта: `openPopup` отвергался при уже открытом попапе другой беседы; снятие черновика присваиванием `value` не является доверенным вводом и не перезапускало удержанный возврат; квитанции снимались до прихода второй.

Реестр: `tests/test_multichat_072d_isolated_admission.py` — 15 passed. Профильная регрессия — 153 passed. Production, установленное расширение, рабочий профиль и HKCU не изменились; тестовая регистрация снята.
