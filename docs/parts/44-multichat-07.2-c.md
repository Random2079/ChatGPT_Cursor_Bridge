# MULTICHAT.07.2-C — изолированный стенд Native Messaging

Решение — [анализ 07.2-B](42-multichat-07.2.md). Поколение isolated-старта — [43-multichat-07.2-a.md](43-multichat-07.2-a.md). Полная проверка двух бесед этим этапом не запускалась.

## Стенд

`experiments/multichat_072c/stand.py` собирает тестовое расширение с `HOST=com.bridge.multichat_test` и ID `fedhbiflfbbhimfpblkkcjmiiaekmhoj`, временный isolated-каталог, `native-host.json` и launcher. Isolated `make_production_service()` публикует поколение. Тестовый host временно пишется в HKCU и снимается только если значение всё ещё указывает на созданный manifest.

## Проверка

Headless Chrome, временный профиль: `connectNative` тестового host вернул `channel_registry=isolated`. Тот же extension к Production host получил отказ доступа. Production registry/config/`native-host.json` и установленное расширение не изменились. После проверки тестовая регистрация отсутствует.

Запуск: `py -3.12 experiments/multichat_072c/stand.py`. Реестр: `tests/test_multichat_072c_registry.py`.
