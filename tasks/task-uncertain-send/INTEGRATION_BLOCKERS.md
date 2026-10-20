# Два блокера интеграции — 2026-10-20

Работа только в существующей ветке `ai/task-uncertain-send` поверх `26c335a`. Нет merge/cherry-pick/push/reset, live CDP-соединений/отправок, изменений основной копии, дизайна, иконок или ярлыков. Существующие журналы не удалялись.

## Причины и изменения

1. GUI mock и live использовали один default journal. Успешная canned-реплика сохраняла постоянный запрет повтора и ломала следующий mock Start.
   - `bridge/mock_journal.py`: новый UUID-журнал `work/mock-sessions/<id>/journal.sqlite3` на каждый новый mock-прогон. Внутри прогона остаются обычные durable-gates, dedup и unknown-блокировка. Старые файлы не очищаются.
   - GUI выбирает такой журнал только для точных известных типов `SimpleMockAgent` / `MockAgentAdapter` и режима test. CDP-адаптер не получает mock-журнал от одного изменения mode. Смешанная/неизвестная пара использует live journal.
   - `tools/run_mock_bridge.py` использует отдельный mock journal. Тестовый fixture дополнительно направляет mock-файлы в уникальную tmp-папку теста, не загрязняя реальные сессии.

2. Prep/bootstrap и старые пробы отправляли вне BridgeEngine, поэтому его журнал их не защищал.
   - `bridge/durable_submit.py`: общий механизм для control-отправок. Использует тот же default/настроенный live SQLite journal, атомарный begin_send и durable reservation до вызова адаптера. Любая обычная ошибка после входа в адаптер означает unknown. Ошибка записи результата тоже не создаёт OK; исходная reservation остаётся блокирующей. Ошибки записи unknown включаются в сообщение, не подавляются.
   - Сохраняются точный payload и синтетический control source с action/recipient. Для Cursor source hash не зависит от изменяющегося target ID; диагностический recipient ID остаётся в записи. Никаких новых nonce для обхода блокировок.
   - Общий gate выполняется до GUI Prep, прямого run_prep, прямого ChatGPT seed, выбора Cursor agent, открытия подготовительных targets в runner и smoke. Атомарная проверка повторяется непосредственно перед send.
   - В Prep после неизвестного/заблокированного Cursor seed не выполняется ChatGPT seed; после неизвестного ChatGPT seed нет успешной готовности. Любой оставшийся blocker запрещает report.ok.
   - Pin/draft проверки остаются внутри прежних адаптеров. Prep также читает реальный ключ draft. Engine PAUSE/STOP/Resume/лимит не менялись.
   - FG проверяется по begin_action/end_action самой control-отправки, включая finally при ошибке. FG_STEAL/FG_ERR блокирует продолжение; результат не служит поводом для повторного клика.

## Карта отправляющих путей

- `app.py`: mock Start получает scratch journal; GUI Prep проверяет live blocker до refresh/diagnosis и показывает SEND_BLOCKED.
- `bridge/prep_pin_live.py`: ChatGPT seed, optional Cursor seed — durable helper. Прямые вызовы тоже проверяются, включая select_cursor_agent_safe.
- `tools/run_live_test.py`: Cursor hint и ChatGPT bootstrap — durable helper; entry и открытие targets имеют early gate. Неизвестная подготовка останавливает runner с отчётом, без следующего submit.
- `tools/smoke_send.py`: обе отправки через durable helper, блокировка останавливает сценарий.
- `tools/cdp_probe_send.py`: устаревший raw submit закрыт с объяснением и exit 2 до соединений.
- `tools/cdp_probe.py`: raw send-ветки удалены, read/discovery остаются.
- `tools/cdp_probe_dom.py`, `tools/debug_chatgpt_send_btn.py`, `tools/debug_chatgpt_send_btn2.py`: убрана вставка diagnostic draft; чтение DOM остаётся.
- AST-регрессия проверяет, что в bridge/tools единственные внешние вызовы `.paste_and_send()` находятся в Engine и durable helper. Низкоуровневые адаптеры не изменялись.

## Проверки

- Полный headless-набор: **146 passed in 34.62s** (117 прежних + 29 новых).

```text
python -B -m pytest tests -q -ra --ignore=tests/test_engine_mock.py -p no:cacheprovider --basetemp work/pytest-headless-blockers-final-01
```

- Целевые control/GUI/обходы: **29 passed in 4.44s**.
- Отдельный GUI-controller прогон: **2 passed in 1.80s**.

```text
python -B -m pytest tests/test_integration_blockers.py::test_gui_controller_two_successful_identical_mock_starts tests/test_control_send_recovery.py::test_prep_loss_blocks_button_resume_start_and_process_restart -q -ra -p no:cacheprovider --basetemp work/pytest-gui-blockers-final-01
```

Проверены два успешных последовательных mock Start с одинаковыми свежими script-парами и неизменной пустой live DB; mock unknown не загрязняет live; live unknown не снимается mock-прогоном. Проверены потерянное CDP-подтверждение ChatGPT Prep, optional Cursor Prep и обоих runner stages; повторная кнопка/прямой Prep/Resume/Start и новый процесс не приводят ко второму submit. Сохранён source/payload. Проверены active gates runner/smoke/selection, ошибки runtime/storage и FG-finally; manual retirement не разрешает повтор после смены Cursor target.

Все recipients — offline fake. GUI-controller означает реальные методы обработчиков с подставленными виджетами/адаптерами; Tk mainloop, настоящие Chrome/Cursor и нативный foreground эффект НЕ проверены. `test_engine_mock.py` не запускался из-за известных прежних Tk-сбоев.

## Исполнение

Один запуск Cursor через cursor-dispatch достиг timeout 600s, оставив частичную реализацию без итогового JSON. Координатор проверил исходники и довёл код/тесты самостоятельно. Непроверенные заявления исполнителя в результаты не включены. Runtime отчёт: `20261020-151317-c2977251`, вне Git.

## Готовность и пределы

Два разрешённых блокера закрыты; набор готов к контролируемой интеграции после отдельного разрешения. До переноса полностью закрыть старые GUI-процессы, проверить чистый HEAD основной копии, сохранить контрольную ветку; SQLite journal не очищать и не откатывать вместе с кодом. Правила ручного inspect/resolve из REPORT.md сохраняются.

Оставшиеся ограничения предыдущего аудита не исправлялись: идентификаторы синтетические, одинаковый payload/action/endpoint может консервативно блокировать независимый новый control-прогон; не добавлялись nonce или обходы такого запрета. Нормальный возврат адаптера сохраняет прежнюю семантику успеха, без нового DOM delivery ack. Изменения не подтверждают стабильный двусторонний live-тест или автономность и не исправляют прочие ранее известные ограничения runner/адаптеров. После интеграции нужны отдельный Tk smoke без отправок и отдельно разрешённый контролируемый live-тест.
