# Part 05 — React Desktop R2 (disposable live wiring, default DISARMED)

Статус/очередь → **[MAP.md](../../MAP.md)**. R1 → [04-react-desktop-r1.md](04-react-desktop-r1.md).

## 📍 Worktree (этот слой)

- **Актуальный путь:** `C:\Dev\DS\_ai_sandboxes\ChatGPT_Cursor_Bridge\bridge-react-r2-fix`
- Ветка: `codex/bridge-react-r1` (координатор коммитит; исполнитель этого слоя **не** коммитит без явной команды).

## Граница R2 (этот слой)

- Реальные Chrome GPT + Cursor Auto **только** через injected `provider_factory` в существующий `DesktopService` → `ProjectLoopRunner`.
- Один disposable hello sandbox (`BRIDGE_R2_SANDBOX`); пути вне sandbox отклоняются.
- Consent preview в Python **≠** Live Send. Default **DISARMED** (`cli_dispatcher/live_send_auth.py`); arm только явным Python/CLI (`OWNER_ALLOWS_LIVE_SEND`), сброс при рестарте. Нет React RPC arm.
- `confirm_start` в real mode отказывает **до** factory/runner, если disarmed / not ready. Real factory/adapters тоже gate’ятся (`LiveSendGuardProvider`) — bypass UI не шлёт.
- Snapshot: `mode` / `live_send_armed` / `readiness` (`fixture|disarmed|not_ready|blocked|ready`) + blockers. Readiness RO probe (CDP/pin/Cursor/legacy sessions) bounded+cached для snapshot; перед запуском и отправкой — fresh без кеша; без create_tab/navigate. Legacy `~/.cli_chat_dispatcher/sessions.json` — read-only, fail-closed; не clear/write.
- Fixture entrypoint (`desktop_fixture_main.py`) не смешивается с live providers.
- Tk / ярлык `CLI Chat Dispatcher.lnk` / R1 `launch_react_gui.py` / `ReactR1Launcher` **не трогаем**.

## Код

| Слой | Файлы |
|------|--------|
| Live auth | `cli_dispatcher/live_send_auth.py` (default false; CLI arm/disarm/status) |
| Sandbox + factory + readiness | `cli_dispatcher/desktop_r2.py` |
| Service hooks | `cli_dispatcher/desktop_service.py` (`confirm_start` gate, snapshot readiness) |
| Entry | `desktop_main.py` (DISARMED); fixture отдельно |
| Safe launcher | `launch_react_r2.py` / `.cmd` + AUMID `Yan.DS.BridgeReactR2Hello` (`react_win_taskbar_r2.py`) |
| Preflight RO | `tools/r2_preflight_ro.py` — **тот же** `--data-dir` что `desktop_main` (`%TEMP%/Bridge-React-R2-hello`); `go` ≠ `live_authorized` |
| Tests | `tests/test_desktop_r2.py` (+ service/project_loop regress) |

## Запуск (без Live Send)

```text
python launch_react_r2.py
python desktop_main.py --dry-ui
python tools/r2_preflight_ro.py
python -m pytest tests/test_desktop_r2.py tests/test_desktop_service.py tests/test_project_loop.py -q
```

Arm (только по отдельному «да» владельца, не из launcher):

```text
python desktop_main.py --live-send-confirm OWNER_ALLOWS_LIVE_SEND
```

## Не входит / честно не проверено этим слоем

- Реальный Windows UI / CDP live / insert / Live Send.
- R3 WebView приёмка, R4 live E2E.
- Rename/delete/connect polish UI.

## Проверено координатором 2026-10-31

- Cursor Auto: один run 20261031-143940-cd7aecb3, timeout 600s; частичный diff проверен и завершён координатором, автоматического повтора не было.
- 70 Python offline tests passed (R2/service/project_loop); 7 React tests passed; TypeScript/Vite build passed. Fakes только в тестах, не доказательство live E2E.
- Regression: disarmed backend/factory/wrapped provider/direct runner → ноль вызовов агентов; свежая проверка вместо cached ready; старый digest запрещён даже после manually_checked; restart теряет arm; uncertain/restart не пересылаются; R1 fixture работает.
- Реальный Windows launcher `python launch_react_r2.py` открыл WebView R2; AX подтвердил real/DISARMED, выбранный hello_17c6cdf3 и blockers cdp_down/pin_not_open. Нажата только подготовка контекста, НЕ confirm/send. До наблюдения окончательного preview Computer Use остановлен пользователем Escape. Финальную disabled-кнопку native UI не объявлять принятой; это покрыто React/offline tests.
- Elevated Windows HTTP probe 127.0.0.1:9222: connection refused. Это наблюдение доступной среды, не доказанная поломка Chrome на пользовательском ПК. Браузер не запускали/не меняли.
- Safe launcher всегда disarm; отдельный owner CLI flag живёт только в процессе desktop_main. R1 launcher/ярлыки сохранены; R2 имеет отдельные AUMID/relaunch.
- Ранее указанного worktree нет в Git registration, в родительской папке был только .codex-worktree-name. Историческая причина отсутствия НЕ доказана. Ветка b8912f5 сохранена; новая настоящая Git worktree восстановлена в DS и переключена на ту же ветку.

## Draft gate (2026-10-31)

`_probe_chat_readonly` выбирает единственный exact /c/ target только ChatGPT host и проверяет runtime pin, авторизацию, видимый composer, пустой draft и отсутствие streaming. Никаких insert/focus/click/отправок. Любая неопределённость — fail closed. Readiness backend перед действием использует эту проверку без кеша; CLI preflight учитывает все infra blockers. В выводе только длина draft и число ответов, без содержимого.
Regression: 78 Python + 8 React passed; build passed. Настоящий CDP подтвердил 5 ответов и пустой draft. Native UI недоступен в текущем наборе tools; проверка updated R2/Stop на экране остаётся открытой, jsdom не считается заменой.
