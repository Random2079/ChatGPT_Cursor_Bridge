# Multi-agent V1 — подготовка к живой приёмке (2026-11-26)

## Сборка
- UI: production build PASS — `desktop_ui/dist/assets/index-D01D0r19.js`.
- Backend: `DesktopService` + `multi_agent` грузятся в fixture smoke; persistence alias→chat_id проверена на temp state.
- Offline: `test_multi_agent` 16 PASS, TransferMini 16 PASS.
- Commit/push: нет.

## Живой RO снимок Cursor :9226 (без Send)
Локальные чаты в текущем окне:
- `Bridge test` — `15a1f0d2-…` — **Открыт** (можно регистрировать как Bridge)
- `Bridge_test_1` — `4778bde8-…` — доступен, панель не смонтирована
- `Bridge project completion analysis` — два pin — доступны в списке
- `Mount Blade 2…` — доступен в списке
- Облачные `bc-*` — не поддержаны

**SubRipper / TV_Bot:** в текущем окне Cursor таких Agent Chat нет. Репозитории `C:\Dev\DS\SubRipper` и `C:\Dev\DS\TV_Bot` на диске не найдены. Лишние чаты **не создавались**.

## GPT и список адресатов
- Автономно GPT **не читает** реестр из Cursor/расширения.
- Каналы для GPT:
  1. Кнопка «Скопировать адресатов для GPT» / «Скопировать отчёт» (блок `BRIDGE_AGENTS` в диагностике) → вставить в GPT вручную.
  2. Команда без отправки в Cursor (при включённой автоотправке):
     ```
     <<<CURSOR_TASK>>>
     bridge: agents
     <<<END_CURSOR_TASK>>>
     ```
     Пишет roster на диск (`multi_agent/results/…`) и best-effort в clipboard. Обратной авто-вставки в GPT нет.

## Результаты vs clipboard
Результаты агентов хранятся в `state/multi_agent/results/<project_id>/<task_id>.json`. Clipboard — не единственное хранилище; overwrite буфера не стирает файлы (offline-проверка есть).

## Инструкция владельцу (контролируемый E2E)
1. Полностью выйти из Bridge (трей) и запустить ярлык заново — подтянется новая сборка/Python.
2. «Обновить чаты Cursor».
3. «Зарегистрировать агента» → preset Bridge → выбрать существующий `Bridge test` → «Сохранить привязку».
4. SubRipper / TV_Bot — только когда есть **уже открытые** локальные Agent Chat и реальные пути repo; не плодить чаты ради теста.
5. «Скопировать адресатов для GPT» → вставить в GPT.
6. Автоотправка пока **ВЫКЛ**. Для E2E отдельно: один `bridge: agents`, затем по одному короткому маркеру с `target: Bridge` — только после явного GO.
7. После рестарта Bridge проверить, что привязки в списке агентов на месте (`agents.json`).
