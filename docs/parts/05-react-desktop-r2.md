# Part 05 — React Desktop R2 (disposable live wiring, no auto-send)

Статус/очередь → **[MAP.md](../../MAP.md)**. R1 → [04-react-desktop-r1.md](04-react-desktop-r1.md).

## Граница R2 (этот слой)

- Реальные Chrome GPT + Cursor Auto **только** через injected `provider_factory` в существующий `DesktopService` → `ProjectLoopRunner`.
- Один disposable hello sandbox (`BRIDGE_R2_SANDBOX`); пути вне sandbox отклоняются.
- Consent по-прежнему в Python. `live_send_armed=false` в snapshot. Live Send — только после отдельного «да» владельца.
- Fixture entrypoint (`desktop_fixture_main.py`) не смешивается с live providers.
- Tk / ярлык `CLI Chat Dispatcher.lnk` не трогаем.

## Код

| Слой | Файлы |
|------|--------|
| Sandbox + factory | `cli_dispatcher/desktop_r2.py` |
| Service hooks | `cli_dispatcher/desktop_service.py` (`chrome_session_id`, `sandbox_root`, `is_fixture`) |
| Entry | `desktop_main.py` (`--dry-ui` / UI); fixture остаётся отдельно |
| Preflight RO | `tools/r2_preflight_ro.py` — CDP/pin/Cursor/uncertain, **без** insert/send |
| Tests | `tests/test_desktop_r2.py` |

## Запуск (без Live Send)

```text
python desktop_main.py --dry-ui
python tools/r2_preflight_ro.py
python -m pytest tests/test_desktop_r2.py tests/test_desktop_service.py tests/test_project_loop.py -q
```

## Не входит

Полный rename/delete/connect polish UI, R3 WebView приёмка как замена Tk, R4 live acceptance без явного разрешения.
