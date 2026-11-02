# Bridge — продуктовый сценарий проектов, 2026-11-02

## Для владельца

Обычный старт больше не предлагает hello как место для рабочей задачи. Сначала подключается и выбирается проект; затем новая задача открывается пустой. Черновик сохраняется перед preview и сменой проекта. В preview крупно показан именно проект, в котором будут изменения. Код меняется только в отдельной копии, исходная папка сохраняется.

Окно и статусы оформлены как desktop-приложение: технические параметры и полный вывод агентов раскрываются отдельно. Есть выбор папки, архив/восстановление проектов и задач, краткий результат и ссылка на расположение копии. Отправка конкретного задания и одобрение плана остаются разными действиями. Мелкие доработки в одобренных пределах автоматические; Stop отзывает permission.

Новый Live E2E не запускался. Старый hello не повторялся. Никаких push/merge.

## Установленные причины

1. DesktopService регистрировал каждый project через add_extra, который попутно менял selected. Даже после загрузки сохранённых copies выбор мог стать последним элементом, а hello оставался обычным проектом на главном экране.
2. Чистый frontend editor не имел отдельного backend begin_task: poll мог показать старый current_task после «Новая задача». Первоначально использовался fixture goal. Быстрый ввод мог сбрасываться поздним ответом begin_task.
3. Scope/context нового R3 ограничивался первыми24 файлами в алфавитном порядке и не покрывал нормально существующий проект. Untracked instructions не попадали в Git clone. Cursor IDE history фактически не восстанавливалась.
4. Отсутствие readiness и permission показывалось техническими кодами; report/timeline были слишком подробными для главного экрана. Ошибка пользовательского действия очищалась следующим успешным poll через500ms, не оставляя времени прочитать её.
5. Запасной host checker печатал OK без проверки кода. Это не могло служить доказательством исправности проекта.

## Реализация

- ProjectCatalog registration select=False. R3 user_projects_only, no implicit demo selection. Backend не принимает normal select/add/prepare для demo/archived и требует совпадения выбранного project_id. Чужой draft/preview отвергаются.
- begin_task сбрасывает только transient state и permission. Новая форма очищается до ответа RPC, на время RPC ввод disabled; при переходе сохраняется предыдущий typed draft. Подготовка сначала сохраняет task record, затем preview связан с его id. История хранится по абсолютному пути рабочей копии, не по отображаемому имени.
- Folder picker pywebview FileDialog.FOLDER, ручной путь как fallback. Friendly name из source_origin, копия и оригинал явно различаются. Profile показывает README/MAP/AGENTS/config/stack. Git-копия основана на commit: незакоммиченный код не переносится; локальные инструкции учитываются отдельно, warning об этом видим.
- Root AGENTS/CLAUDE и local Cursor rules безопасно копируются, в том числе untracked. Ограничение размера/secret patterns/root boundary; plain-directory copy не следует symlink/junction. Instructions приоритетны в bounded context перед большим кодом; секреты/runtime не включаются. Весь root копии является preview scope, а принятый plan сужает конкретные allowed files. Это не Windows OS sandbox.
- Existing test script/pytest/package test или настоящая AST/JSON static-check, без установки зависимостей. Static check не проверяет сам себя и fail при отсутствии кода. Exact legacy noop остаётся на месте, но не используется; новый checker отдельный. UI прямо предупреждает, если функциональные тесты не найдены. Existing check scripts не переписываются.
- Cursor session: новая на задачу, resume только внутри task loop и правильного workspace; доступа к старой истории IDE не заявляем.
- Persistent metadata archive/restore на существующем каталоге/store. Никаких project folder deletions. Удаление записи задачи оставлено с подтверждением. Отдельное удаление project record отложено: архив уже убирает его из active list и сохраняет историю.
- Native title «Bridge — проекты и задачи», стандартные Windows frame controls/resizing сохранены. Main AUMID/root checks сохранены. Compact palette/spacing/project highlight; коды в подробностях, current task и named preview крупнее, полный agent output/timeline collapsed.
- Human plan включает purpose/expected_result/risks по coordinator contract; полная инструкция доступна как «Техническое задание». Итог: что сделано/проверено/проблемы/путь к результату, raw reports отдельно. Ошибки действий переживают healthy poll; транспортная ошибка сбрасывается после восстановления связи.
- Если нужен ручной вход, есть явное «Открыть GPT для входа». Только по owner click, только после проверки dedicated profile. Background bootstrap/automatic task path не вызывают show_login. Модельные отправки и ARM эта кнопка не разрешает.

## Проверки

- Backend regression command: user_project_workflow + desktop_service + desktop_r2/r3 + task_consent + project_loop + r2_launcher + chrome_connection + cdp_background — **135 passed**.
- Дополнительно user_project_workflow + project_catalog — **13 passed** (8 project workflow перекрываются с предыдущим набором). После добавления login action/technical-plan detail targeted chrome_connection + task_consent + user_project_workflow — **34 passed**, тоже пересекаются.
- React **33 tests** и TypeScript/Vite production build. Есть regressions для no-hello home, правильного project draft перед switch, чистого new task без обязательного отдельного Save, сохранности текста после позднего RPC, persistent action errors, scoped permission и backend loss.
- Настоящий production React/WebView2 с production service/store/guards, только fake transport и новые Git fixtures. Сценарий: add local folder → copy → clean task → draft → named preview с AGENTS → fake GPT plan → Stop/Cursor0 → archive task/project → restore → restart. Result source_unchanged и restart_preserved проверены. Финальный artifact: `work/user-projects-ui-a73d4883/result.json` (PASS, fake GPT1/Cursor0, source_unchanged=true, restart_preserved=true, model_sends0/ARMfalse).
- Никакого фактического GPT/Cursor Send, Chrome/CDP в этих UI smoke не подключался. Original test fixture bytes совпали до/после. Реальные пользовательские проекты, история и старый hello не изменялись. Scoped grant после Stop отсутствует, process ARM=false.

## Границы приёмки

Native WebView управлялся DOM-кнопками, не физической мышью. Pixel screenshot/native resize/maximize и системный folder chooser вручную не проверены; picker RPC проверен отдельно. Для пользовательской визуальной приёмки нужен обычный restart основного Bridge. Некоторые первые smoke остановились на гонках драйвера ожидания archive/UI; один финальный smoke выявил настоящую гонку очистки editor, исправленную с regression. Все промежуточные evidence сохранены в work; они не являются uncertain-delivery — реальные transports не вызывались.

Один teardown smoke сообщил ObjectDisposedException от позднего JS poll закрытого WebView; активный сценарий/reopen проходил, real sends0. Отдельный новый Live E2E не выполнялся и исторический TXT PASS не выдаётся за его замену.

Несохранённые keystrokes при аварийном закрытии не объявляются восстановленными: сохранённые drafts/history и переходы проверены. Source WIP автоматически в Git-copy не переносится. Архив готов; delete project record можно сделать следующим небольшим этапом без удаления папок.

Канон очереди — MAP. Технический контракт — docs/parts/08-user-project-workflow.md. Без push/merge.
