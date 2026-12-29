# Part 06 — React Desktop R3 (local projects → disposable copies)

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). R2 → [05-react-desktop-r2.md](05-react-desktop-r2.md).

## Граница этого слоя

- Добавление/выбор **локального** проекта в React UI через существующий `DesktopService` + `ProjectCatalog`.
- Работа только с **disposable-копией** под `BRIDGE_R2_SANDBOX`; оригинал не пишется.
- Hello-путь R2 сохранён. Тот же `ProjectLoopRunner`. Live Send default **DISARMED**.
- Статусы GPT/Cursor в snapshot (`gpt_status` / `cursor_status`).
- Фоновая копия: worker thread + `CREATE_NO_WINDOW` для git; без захвата фокуса.

## Не входит

- Live Send / ARM / агенты на реальном оригинале.
- Удаление R2 hello.
- Полноценный file picker OS (пока путь строкой).
- R4 live E2E.

## Код

| Слой | Файлы |
|------|--------|
| Copy + defaults | `cli_dispatcher/desktop_r3.py` |
| Service API | `DesktopService.add_local_project`, per-project cmd/paths |
| Catalog meta | `ProjectBinding.kind/source_origin/allowed_paths` |
| Entry | `desktop_main.py` → `make_r3_service` |
| UI | `desktop_ui` aside «Добавить копию» |
| Tests | `tests/test_desktop_r3.py` |

## Проверка

```text
python -m pytest tests/test_desktop_r3.py tests/test_desktop_r2.py -q
cd desktop_ui && npm test && npm run build
python desktop_main.py --dry-ui
```
