# UI разрешения на отправку — 2026-11-02

## Причина

Read-only проверка Windows показала, что Desktop Bridge.lnk направлен на основную папку `C:/Dev/DS/ChatGPT_Cursor_Bridge/launch_react_r2.py`, а открытый процесс PID15696 запущен из старой `C:/Dev/DS/_ai_sandboxes/ChatGPT_Cursor_Bridge/bridge-react-r2-fix/launch_react_r2.py`. В старом App.tsx по-прежнему canLaunch/global ARM и disabled «Запуск недоступен (DISARMED / не готов)». Её commit не проверен: git -C отказал в доступе; путь процесса и старый исходник прочитаны. Не приписывать старому процессу новый main код.

Основной launcher возвращал любое окно с прежним R2 title. При правильном Desktop ярлыке пользователь мог снова попадать в старый экземпляр. Дополнительно новый main title не распознавался старым _focus_existing_r2.

## Изменение

Вместо второго механизма process ARM использовано существующее in-memory task permission из cfa1d34. Preview теперь явно предлагает «Разрешить и запустить». Backend request_plan проверяет точный preview/project/pin/goal/check/paths, состояние файлов и fresh readiness; выдаёт разрешение в том же Python process. Сам preview и запуск приложения ничего не разрешают. Перед первой отправкой и каждым executor действуют прежние реальные provider guards.

Нажатие разрешает отправить текущую задачу GPT и начать подготовку плана. Это не согласование плана изменений. План согласуется один раз уже существующей кнопкой «Одобрить план и запустить»; после неё дополнительных ARM/Send-confirm нет. Эта ранее одобренная пользователем двухфазность сохранена. Stop/finally/deadline отзывают grant; restart не восстанавливает. При дополнительных blockers запуск отключён и показаны их причины/действия, а DISARMED сам по себе разрешению не мешает.

Launcher enumerates known-title windows и проверяет owning PID commandline: абсолютный путь к launch_react_r2.py должен совпадать с текущим root. Новый title поддержан. При совпадении title из другой папки окно не активируется; если общие данные заняты старой копией, показывается понятное действие закрыть только старую копию. Не используются force-close, перенос/удаление истории или изменение старого checkout. Старый пользовательский процесс не закрывали.

## Реальный UI без реальных отправок

`python tools/smoke_launch_consent_ui.py` — настоящее React production bundle в Windows WebView2, настоящий DesktopService/TaskAuthorization/LiveSendGuardProvider. Управление DOM-кнопками через evaluate_js, без OS мыши/клавиатуры. Окно minimized/focus=false, отдельная новая sandbox с Git-fixture. Никакого подключения Chrome или Cursor CLI.

PASS `work/launch-consent-ui-c605d843/result.json`:

- «Подготовить контекст»: нет grant и ни одного fake model вызова.
- Preview при DISARMED: «Разрешить и запустить» доступна.
- Явный click: grant только этой задаче, fake GPT1, fake Cursor0; показана отдельная кнопка плана. Global process ARMfalse.
- «Остановить»: grant отозван, task_permission=null, Cursor0.
- Новый preview с дополнительным journal blocker в isolated readiness: запуск disabled, видна конкретная причина и «Открыть журнал».
- Real model sends0. Этот тест не является live E2E, физическими кликами или визуальной screenshot-приёмкой. Задача не достигала исполнителя; backend complete lifecycle дополнительно проверен автоматическими тестами с fake transport.

## Тесты

- `tests/test_task_consent.py tests/test_desktop_r2.py tests/test_r2_launcher.py`: 40 passed.
- После дополнительного launcher foreign-window regression `tests/test_r2_launcher.py`: 5 passed (включает ранее проверенные 4).
- React: 25 passed, TypeScript/Vite production build PASS.
- Backend дополнительный regression: при DISARMED+legacy_sessions_blocked request_plan отклонён, provider construction/GPT/Cursor calls0, grant очищен. Сохранены старые tests на Stop/complete/restart/uncertain/IDs/paths/expiry.
- Launcher: чужой одноимённый HWND не активируется, свой новый title распознаётся; paths с пробелами разобраны, relative/wrong/suffixed launcher отвергаются.

Настоящий пользовательский проект, прежний hello и старые uncertain не запускали/не меняли. Push/merge нет. Сборка dist обновлена локально, dist остаётся gitignored.

## Пользователю

Закрыть только старое окно Bridge. Открыть **Bridge с рабочего стола**. Задача → «Подготовить контекст» → **«Разрешить и запустить»**. Когда GPT вернёт план — отдельно одобрить именно план. Если кнопка неактивна, читать конкретную причину рядом; process-local ARM команда больше не нужна.
