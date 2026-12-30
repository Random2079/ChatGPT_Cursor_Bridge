# MULTICHAT.07.2-A — публикация поколения при isolated-старте

Предыдущий стоп запуска — [42-multichat-07.2.md](42-multichat-07.2.md). Второй блокер Native Messaging этот этап не решает.

## Контракт

В `gpt_channel_registry: "isolated"` `make_production_service()` после успешного `ChannelLease.acquire()` вызывает существующий `publish_bridge_generation()`. Захват по-прежнему снимает leftover-токен под generation guard. Перезапуск публикует новый токен; старые lease и поколение недействительны. Без флага поколение не публикуется, `hello` остаётся одноканальным.

## Проверка

`tests/test_gpt_channel_generation_launch.py`: isolated старт публикует поколение и подтверждает hello A/B; перезапуск отвергает старый lease и принимает новый hello; одноканальный старт поколение не пишет.

Production, установленное расширение и регистрация Native Messaging не менялись.
