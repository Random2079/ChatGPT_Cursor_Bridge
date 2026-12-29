# Part08 — продуктовый сценарий существующих проектов

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). Этот контракт дополняет R3 и scoped consent из part07; не создаёт второй runner/backend.

## Каталог и идентичность

`ProjectCatalog.add_extra(select=False)` регистрирует индекс при старте, не перетирая сохранённый selection. `make_r3_service` включает `user_projects_only`; старое selected=hello/archived очищается без удаления records. Hello rows отмечены demo и доступны отдельно для чтения истории. Backend `_project` запрещает normal task/select в demo или архивном проекте. R1/R2 fixtures и прежние core tests сохраняют legacy default.

`ProjectBinding` добавляет profile и archived, оба backward-compatible. Имя копии в UI — basename source_origin; каноническая task identity по-прежнему абсолютная sandbox path. Карточка показывает рабочую копию крупно, original/tech отдельно. `prepare_task`/`add_task` в product mode требуют, чтобы project_id совпадал с выбранным проектом; source draft должен принадлежать ему и не быть archived. Grant/preview binding всё ещё проверяют project, goal, pin, test_cmd/hash и drift.

`begin_task` очищает только transient editor/task pointers и permission, не историю. Frontend хранит изменённый текст старого проекта как draft перед switch/new; preparation сначала сохраняет draft и передаёт его id. Saved drafts/history переживают рестарт; task preview/permission не восстанавливаются автоматически. Не заявляется автосохранение каждого несохранённого нажатия клавиши при аварийном закрытии.

## Подключение кода

Folder picker — `DesktopApi.choose_project_folder` callback pywebview FileDialog.FOLDER, с ручным вводом пути как fallback. Выбор папки ничего не регистрирует и не отправляет; add_local_project создаёт копию worker-потоком.

Git copy — clone текущего commit; локальный WIP исходника не переносится. Profile включает стек, найденные docs/config и source_has_uncommitted. Исходник не меняется. Для untracked root AGENTS/CLAUDE и `.cursor/rules/*.mdc|md` используются bounded безопасные копии: не следовать ссылкам за root, не копировать секретоподобное содержимое. Symlink/junction entries plain-directory copy не обходятся. Дополнительные инструкции в копии становятся защищённым preexisting WIP.

Scope новой/подготовляемой R3-копии — весь project (`.`), вместо случайных первых24 файлов. Это не OS sandbox. Secret/runtime/symlink exclusions и char budget project_context сохраняются; first approved plan сужает rec.allowed_paths до одобренных файлов. Root/untracked AGENTS/CLAUDE и tracked instruction docs включаются приоритетно. Нельзя молча подтянуть контекст из другого проекта.

Проверки: существующие check_result/check_ok, найденный pytest suite или package test script; если нет — AST Python/JSON static checker с явным предупреждением. Ничего не устанавливается и не выполняется при регистрации. Legacy exact no-op `print('BRIDGE_R3_HOST_CHECK_OK')` не используется: старый файл сохраняется, создаётся отдельный static checker. Static checker не учитывает сам себя и fail при отсутствии проверяемого кода. Функциональная корректность таким PASS не заявляется.

## Архив

`archive_project(id,bool)` меняет metadata; active operations запрещены. При архиве выбранного проекта сбрасываются preview/selection/grant; projects.json и folders остаются. Restore делает его доступным для явного выбора.
`archive_task(id,bool)` доступен для draft/terminal, не исполняет задачу. History record с archived хранится на месте. `delete_task` прежний confirm=true удаляет только record/artifact reference согласно store, не папку проекта. Project-record deletion не добавлено: архив закрывает основную потребность, опасного filesystem delete RPC нет.

## Интерфейс

Нативный title «Bridge — проекты и задачи», стандартные Windows controls/resizing сохранены. AppUserModelID Main и root checks part07 сохраняются. Friendly GPT/Cursor/task status; readiness codes, full agents reports и timeline — details/logs. Заголовок «Bridge · основной» различает архивный экземпляр.
План дополняют optional purpose/expected_result/risks; в coordinator contract human поля на русском. Одно уже выданное разрешение покрывает безопасный план: host проверяет границы и сам запускает обычные действия. Новое решение владельца остаётся для large/expanded/опасного плана. Нет глобального auto ARM.

## Проверки

`python -m pytest -q tests/test_user_project_workflow.py tests/test_desktop_service.py tests/test_desktop_r2.py tests/test_desktop_r3.py tests/test_task_consent.py tests/test_project_loop.py tests/test_r2_launcher.py`
`npm --prefix desktop_ui test` и `npm --prefix desktop_ui run build`.
`python tools/smoke_user_projects_ui.py` — реальный production React/WebView2/service/guards, исключительно fake transports/new Git fixtures. Выбор/копия/draft/preview/instructions/Stop/archive/restore/restart, no real messages, no old hello. Это не физические клики/скриншот и не Live E2E.

### Ручной вход без скрытых команд

`open_gpt_login` доступен только как явное действие владельца при idle. ChromeConnection.show_login перепроверяет принадлежность профиля, затем показывает только dedicated Chrome. Startup/task runner этот метод не вызывает. UI предлагает кнопку при login_required/not_ready; reconnect остаётся фоновым. Никакого Send/insert, global ARM или сброса journal.
