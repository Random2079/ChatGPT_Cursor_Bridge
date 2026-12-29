# Part 04 — React Desktop R1 (offline fixture)

Техническое приложение к внутреннему ТЗ по миграции на React (REACT_MIGRATION_TZ.md, хранится локально и не входит в репозиторий). План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md).

## Граница R1

- Один сквозной offline-сценарий: каталог → цель → prepare → consent → `ProjectLoopRunner` с injected providers → host check в disposable fixture → отчёт → открытие задачи.
- Без Live Send, без реальных Chrome/Cursor providers в обычном entrypoint, без R2–R4 polish.

## Код

| Слой | Файлы |
|------|--------|
| Service | `cli_dispatcher/desktop_service.py`, `desktop_events.py`, `desktop_lock.py`, `desktop_fixture.py` |
| Entry | `desktop_fixture_main.py` (fixture), `desktop_main.py` (production shell без fake fallback) |
| UI | `desktop_ui/` (Vite + React) |
| Stages | `cli_dispatcher/project_stages.py` — evidence-based, без ordinal «done» |
| Stop gap | `cli_dispatcher/project_loop.py` — `_stop` не clear’ится на входе в `run()` |

## Запуск fixture

```text
python desktop_fixture_main.py
```

или `launch_react_fixture.vbs`. Подпись UI: тестовые агенты, без отправки.

## Проверки (offline)

- `python -m pytest tests/test_desktop_service.py tests/test_project_loop.py tests/test_project_catalog.py`
- `cd desktop_ui && npm test && npm run build`
- Нативный WebView2: `tools/check_react_native.py` (если окружение позволяет; иначе ограничение в REPORT)

## Не входит в R1

Rename/delete/connect polish (R2), полноценный Chrome pin UI (R3), live GPT↔Cursor приёмка (R4).
