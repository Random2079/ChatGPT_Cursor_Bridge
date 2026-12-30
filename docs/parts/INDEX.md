# parts — индекс (техника)

План разработки, этапы и приоритеты → **[plan.md](../../plan.md)**. Фактическое состояние → [MAP.md](../../MAP.md).
Ниже только технические приложения к [TZ.md](../TZ.md).

| Part | Тема | Код (ориентир) |
|------|------|----------------|
| [01-context-and-executor.md](01-context-and-executor.md) | Consent, bounded context, JSON decisions, Cursor Auto executor | `cli_dispatcher/` (новые модули stage1) · существующие providers |
| [02-project-loop.md](02-project-loop.md) | Cycle, deadlines, persist, WIP/hash, commit policy, stop | core/engine stage1 |
| [03-ui-and-acceptance.md](03-ui-and-acceptance.md) | Tasks UI «Проектная задача», offline acceptance | GUI / Tasks |
| [04-react-desktop-r1.md](04-react-desktop-r1.md) | React Desktop R1: DesktopService, fixture UI, Stop/consent offline | `desktop_service` / `desktop_ui` / fixture entry |
| [05-react-desktop-r2.md](05-react-desktop-r2.md) | React Desktop R2: disposable hello + real providers via same runner | `desktop_r2` / `desktop_main` / RO preflight |
| [06-react-desktop-r3.md](06-react-desktop-r3.md) | React Desktop R3: local projects as disposable sandbox copies | `desktop_r3` / catalog / UI add path |

Legacy Queue / Safe-task / Chrome chat path остаются в `cli_dispatcher/`; `project_loop` — новый workflow рядом, не замена без миграции. React R1/R2/R3 — отдельный shell рядом с Tk, не удаляет Tk; Live Send только по явному разрешению.

- [07-task-consent-and-background-start.md](07-task-consent-and-background-start.md) — новый штатный consent и read-only cold bootstrap; дополняет part05/06.

- [08-user-project-workflow.md](08-user-project-workflow.md) — обычные проекты и задачи, инструкции, рабочие копии, архив и понятный UI.
- [09-gpt-analysis-offline.md](09-gpt-analysis-offline.md) — GPT-only офлайн-каркас и подготовленный React-вход: synthetic JSON, отдельный host-grant, readiness без Cursor, общий journal. Live закрыт до отдельного разрешения.
- [10-compact-workflow.md](10-compact-workflow.md) — компактное представление существующего проектного цикла; те же preview, single-grant, Stop, история и логи.
- [11-auto-transfer-offline.md](11-auto-transfer-offline.md) — автопередача одной пары: CDP, выбор сохранённых GPT/Cursor чатов и сохранённый offline-прототип для регрессий.
- [12-result-promotion.md](12-result-promotion.md) — подтверждённый перенос результата в оригинал: конфликт, backup, проверки, открытие и откат.
- [13-multi-agent-routing.md](13-multi-agent-routing.md) — задания с `target: <alias>`, управление `bridge:`, реестр, очереди, results/handoff; канон формата — [BRIDGE_PROTOCOL.md](../../BRIDGE_PROTOCOL.md).
- [14-production-storage.md](14-production-storage.md) — согласованные решения M0–M5, два источника данных (`--inbox`), backup через SQLite backup API, идентичность сущностей, защита цели, прерывание/повтор/откат, процедура переключения.
- [15-native-messaging-production.md](15-native-messaging-production.md) — канал Native Messaging для Production/Sandbox: независимость конфигов и привязок, эпохи binding, отсев устаревших команд и возвратов, единоличное владение, восстановление регистрации Windows.
- [16-production-service.md](16-production-service.md) — Production-сервис: фабрика без sandbox-маркера, эпоха на всём пути, карантин старых заданий, интеграционные проверки.
- [17-m05-switch-procedure.md](17-m05-switch-procedure.md) — инструкция реального переключения: остановка писателей до копии, фиксация регистрации, миграция, проверка, перепривязка, откат без потери новых данных.
- [18-multichat-02.md](18-multichat-02.md) — изолированная проверка нескольких чатов: идентичность, воспроизведённые границы текущей схемы, контракт MULTICHAT.03. Рабочая одноканальная реализация этим приложением не меняется.
- [19-multichat-03.1.md](19-multichat-03.1.md) — постоянный backend-реестр каналов. Не подключён к приёму команд и автовозврату.
- [20-multichat-03.2.md](20-multichat-03.2.md) — устойчивость реестра и явная идемпотентная миграция одноканальной привязки на временных данных. Живой Bridge миграцию не вызывает.
- [21-multichat-03.3.md](21-multichat-03.3.md) — временное владение документами каналов: хеш lease на диске, проверка из другого процесса, отказ устаревшим разрешениям. К живому приёму не подключено.
- [22-multichat-04.1.md](22-multichat-04.1.md) — проверка PID владельца против реального hello. Интеграция остановлена до решения владельца.
- [23-multichat-04.1-r1.md](23-multichat-04.1-r1.md) — владение документом: TTL и живое поколение Bridge. `hello` ещё не подключался.
- [24-multichat-04.1-r2.md](24-multichat-04.1-r2.md) — поколение не оживает между аварией и публикацией нового владельца.
- [25-multichat-04.1-r3.md](25-multichat-04.1-r3.md) — смена поколения атомарна: читатель не видит окно внутри `acquire`.
- [26-multichat-04.1-r4.md](26-multichat-04.1-r4.md) — изолированный `hello` подтверждает документы через реестр каналов.
- [27-multichat-04.2.md](27-multichat-04.2.md) — изолированный приём команд двух каналов в inbox.
- [28-multichat-04.3.md](28-multichat-04.3.md) — изолированная диспетчеризация заданий двух каналов.
- [29-multichat-05.1.md](29-multichat-05.1.md) — изолированная адресная очередь автовозврата результатов двух каналов.
- [30-multichat-05.2.md](30-multichat-05.2.md) — независимая подготовка и подтверждение доставки результатов двух изолированных каналов.
- [31-multichat-05.3.md](31-multichat-05.3.md) — изоляция исходящих вложений и чанков между изолированными каналами.
- [32-multichat-05.4.md](32-multichat-05.4.md) — независимые разрешения автопередачи, автовозврата и STOP изолированных каналов.
- [33-multichat-06.1.md](33-multichat-06.1.md) — регистрация документов и жизненный цикл наблюдения нескольких бесед.
- [34-multichat-06.1-b.md](34-multichat-06.1-b.md) — приём команд с независимых наблюдений worker.
- [35-multichat-06.1-c.md](35-multichat-06.1-c.md) — автовозврат с независимых наблюдений расширения.
- [36-multichat-06.2-a.md](36-multichat-06.2-a.md) — подключение беседы через popup расширения в изолированном режиме.
- [37-multichat-06.2-b.md](37-multichat-06.2-b.md) — список подключённых чатов и переключатель мини-пульта в изолированном режиме.
- [38-bridge-return-fix-01.md](38-bridge-return-fix-01.md) — автовозврат изображений после смены формата и отложенной обработки карточек.
- [39-multichat-06.2-c.md](39-multichat-06.2-c.md) — автоматизация выбранного чата, STOP канала и аварийный STOP всех в мини-пульте.
- [40-multichat-06.2-d.md](40-multichat-06.2-d.md) — переименование и отключение изолированных чатов на странице «Чаты».
- [41-multichat-07.1.md](41-multichat-07.1.md) — сквозная изолированная проверка многоканальной цепочки до адресного возврата.
- [42-multichat-07.2.md](42-multichat-07.2.md) — штатный запуск изолированной сборки остановлен: Native Messaging и поколение Bridge.
- [43-multichat-07.2-a.md](43-multichat-07.2-a.md) — isolated-старт публикует поколение Bridge после захвата ChannelLease.
- [44-multichat-07.2-c.md](44-multichat-07.2-c.md) — изолированный стенд Native Messaging с отдельным тестовым host.
- [45-multichat-07.2-d1.md](45-multichat-07.2-d1.md) — допуск изолированного канала по его собственной привязке вместо единственной в config.json.
