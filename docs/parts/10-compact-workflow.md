# Компактный проектный режим

План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md). Этот part описывает существующий React shell.

## Границы слоя

`CompactPanel.tsx` — представление состояния и callbacks App, не новый runner.
Кнопка «Компактно» скрывает sidebar и подробности основного экрана в том же окне.
Полный вид остаётся доступен; предпочтение хранится best-effort в localStorage.
Режим не запускает операции, не выдаёт разрешение и не меняет выбранный проект.

## Путь задачи

Проект → цель → «Подготовить задачу» → существующий preview → «Разрешить и запустить».
Используются те же `prepare_task`, `request_plan` и task-bound single-grant.
Обычный план продолжается через ProjectLoopRunner автоматически. Расширенный план
показывает существующее согласование; compact не одобряет его за владельца.
Stop вызывает существующий `stop_task` с текущим operation ID.

Фазы берутся из событий текущей операции; повторный coordinator после исполнения
отображается как review. Исторический завершённый task не подменяет активную работу.
При потере backend результат неизвестен. Pending/uncertain не снимаются сменой вида.
История/логи открываются отдельно; выбор исторической задачи возвращает полный вид.

## Фоновая работа

Передача остаётся в существующих CDP/CLI адаптерах: renderer focus emulation
не равна активации окна ОС. Compact не вызывает focus, новые окна или model transport.
Проверки в jsdom и fake CDP не доказывают поведение фокуса в настоящей игре.
GPT Analysis, host-grant, journal, pin и провайдеры этим слоем не изменяются.

## Offline-проверки

- `cd desktop_ui; npm test -- --reporter=dot`
- `cd desktop_ui; npm run build`
- `python -m pytest -q tests/test_task_consent.py tests/test_host_send_gate.py tests/test_cdp_background.py`

Тесты используют изолированные fake transports. Не запускать live для проверки верстки.
