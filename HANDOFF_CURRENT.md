# Handoff — CLI Chat Dispatcher, 2026-10-28

Это переносимый снимок. **Канон статуса и очереди — [MAP.md](MAP.md)**. Сначала MAP, затем [docs/TZ.md](docs/TZ.md) / [docs/PROMPT_FOR_AGENT.md](docs/PROMPT_FOR_AGENT.md), [cli_dispatcher/README.md](cli_dispatcher/README.md), git status. Не вернуться к старому CDP Bridge по архиву MAP.

Активная папка/ярлык/ветка — в MAP. Цель: `project_loop` (GPT Chrome координирует → Cursor Auto правит → мост возвращает context/tests/diff). **Stage0 закрыт:** ACK floor 0.35s проверен offline; docs/TZ/parts заведены; engine/UI цикла ещё не реализованы. Следующий этап — stage1 по MAP.

`model_prefs.py` — чужой незакоммиченный WIP, исключать из коммита. `_tmp_run_ux_tests.ps1` не трогать. Не удалять sessions.json/журнал uncertain. Старый спорный текст не повторять. Live Send / push/merge — только по явной просьбе.

Полный снимок всех проектов: [HANDOFF_2026-10-28.md](C:/Dev/DS/ChatGPT_Cursor_Bridge/HANDOFF_2026-10-28.md). Cursor читает локально; GPT в Chrome нужно прикрепить файл/вставить текст.

Stage1 core реализован и проверен:36 offline tests. API prepare_project → ProjectLoopRunner.run(approved=True); ProjectLoopStore отдельный, .read_artifact reports. Все preexisting dirty read-only, default согласие False, executor ошибки не считаются успехом, provider deadline ограничен watchdog. Следующий слой — UI stage2 по MAP. Реальные Chrome sends не запускались.

## Актуализация 2026-10-29: реализация project_loop

Stage0 `170fafd`; core `00e2809`. Stage2 UI закончен координатором после таймаута Cursor Auto. Все49 native GUI tests проходят на private desktop с fake clipboard/provider/temp HOME. В том числе полный fake cycle, один consent, cancel/late preview, stop, восстановление restart без отправки, изоляция обычного черновика, выбор/повторный показ сценария и legacy.

Новый контроллер `cli_dispatcher/project_ui.py` подключён к app/ux; scope и testcmd — в Параметрах проверки. Context + provider/core API — в docstrings. Фактические отчёты сохраняются в project_tasks.json + artifacts рядом с sessions, полное содержимое не хранится в публичном status JSON.

ВАЖНО: пользователь общается в Chrome во время разработки. Никаких real Send/CDP/desktop capture без отдельного разрешения. Следующий шаг — только явно согласованная живая приёмка на отдельном разговоре. Не повторять старые uncertain. Чужой model_prefs.py и helper по-прежнему исключены из коммитов. Нормальный GUI пока не перезапускали — ярлык нужно открыть штатно снова.

Safe GUI tests: `python tools/run_dispatcher_native_tests.py tests/test_project_loop_ui.py tests/test_cli_dispatcher_ux_native.py`. Буфер обмена изолирован тестовой подменой, desktop не переключается. Никаких данных пользователя/моделей реальных провайдеров в этих проверках.

Итоговая регрессия:86 offline passed / 5 opt-in skipped;49 native GUI passed на private desktop. Прямой официальный Cursor Node runtime найден и авторизован (status), команды edit передаются без CMD expansion; host tests без видимой консоли. Старый source-text тест подсказки заменён поведенческим guard-тестом. Живой Send не выполнялся.
