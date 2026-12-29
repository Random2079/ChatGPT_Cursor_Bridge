# Bridge mini UI refactor — отчёт

**Коммиты:** `9827a0f` (checkpoint транспорта) → `a5127dc` (UI-рефактор)  
**Ветка:** `cursor/autonomous-project-loop-f69a` (pushed)  
**Сборка:** `desktop_ui/dist/assets/index-BizHfiO5.js`

## Сделано

1. **UI_PLAN.md** (сейчас `docs/archive/superseded/UI_PLAN.md`) + checkpoint до правок UI.
2. **Основной пульт:** компактный Bridge без ×; чипы GPT/Cursor; soft-glow switch автоотправка/автовозврат; режим + последняя задача; nav История / Агенты / Логи / STOP; ⚙ → настройки.
3. **История:** отдельная страница; title/время/исполнитель/статус(+доставка); expand задание/ответ; copy; tech ID в details; клик по записи не drag/не autohide.
4. **Агенты:** отдельная страница; карточки; + исполнитель; Codex — stub «скоро».
5. **Настройки:** Подключения / Автоматизация / Внешний вид / Контекст / Диагностика.
6. **Prefs:** `transfer_mode_prefs.json` запоминает ON между запусками; pin/draft/STOP/claim не ослаблены.
7. **Стиль:** тёмный tool-UI; glow на ON; `prefers-reduced-motion` гасит glow/spring. Pinterest pins → HTTP 403 (только мета), визуал из пользовательских макетов.

## Не трогали

Extension, native-host, pin, inbox, CDP transport, gpt_return формат, текущие привязки агентов.

## Проверено

- TransferMini vitest **14 PASS**
- `test_transfer_mode_prefs` + `test_multi_agent` **19 PASS**
- `npm run build` OK

## Дальше (ручная приёмка)

1. Выйти из трея Bridge и запустить снова (подхватить `index-BizHfiO5.js`).
2. Проверить home / История expand / Агенты / ⚙ Подключения.
3. Вкл автоотправка → рестарт → должен восстановиться ON (отправка всё ещё только при pin/gates).
