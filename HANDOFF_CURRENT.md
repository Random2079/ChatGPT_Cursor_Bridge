# Handoff — CLI Chat Dispatcher, 2026-10-28

Это переносимый снимок. **Канон статуса и очереди — [MAP.md](MAP.md)**. Сначала MAP, затем [docs/TZ.md](docs/TZ.md) / [docs/PROMPT_FOR_AGENT.md](docs/PROMPT_FOR_AGENT.md), [cli_dispatcher/README.md](cli_dispatcher/README.md), git status. Не вернуться к старому CDP Bridge по архиву MAP.

Активная папка/ярлык/ветка — в MAP. Цель: `project_loop` (GPT Chrome координирует → Cursor Auto правит → мост возвращает context/tests/diff). **Stage0 закрыт:** ACK floor 0.35s проверен offline; docs/TZ/parts заведены; engine/UI цикла ещё не реализованы. Следующий этап — stage1 по MAP.

`model_prefs.py` — чужой незакоммиченный WIP, исключать из коммита. `_tmp_run_ux_tests.ps1` не трогать. Не удалять sessions.json/журнал uncertain. Старый спорный текст не повторять. Live Send / push/merge — только по явной просьбе.

Полный снимок всех проектов: [HANDOFF_2026-10-28.md](C:/Dev/DS/ChatGPT_Cursor_Bridge/HANDOFF_2026-10-28.md). Cursor читает локально; GPT в Chrome нужно прикрепить файл/вставить текст.

Stage1 core реализован и проверен:36 offline tests. API prepare_project → ProjectLoopRunner.run(approved=True); ProjectLoopStore отдельный, .read_artifact reports. Все preexisting dirty read-only, default согласие False, executor ошибки не считаются успехом, provider deadline ограничен watchdog. Следующий слой — UI stage2 по MAP. Реальные Chrome sends не запускались.
