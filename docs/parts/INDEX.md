# parts — индекс (техника)

Концепции, этапы и очередь → **[plan.md](../../plan.md)**. Контекст агентов и история → [MAP.md](../../MAP.md).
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
- [13-multi-agent-routing.md](13-multi-agent-routing.md) — несколько Cursor-агентов по `target: <alias>`, реестр, очереди, results/handoff; без Live в этом слое.
- [14-production-storage.md](14-production-storage.md) — согласованные решения M0–M5, два источника данных (`--inbox`), backup через SQLite backup API, идентичность сущностей, защита цели, прерывание/повтор/откат, процедура переключения.
- [15-native-messaging-production.md](15-native-messaging-production.md) — канал Native Messaging для Production/Sandbox: независимость конфигов и привязок, эпохи binding, отсев устаревших команд и возвратов, единоличное владение, восстановление регистрации Windows.
- [16-production-service.md](16-production-service.md) — Production-сервис: фабрика без sandbox-маркера, эпоха на всём пути, карантин старых заданий, интеграционные проверки.
- [17-m05-switch-procedure.md](17-m05-switch-procedure.md) — инструкция реального переключения: остановка писателей до копии, фиксация регистрации, миграция, проверка, перепривязка, откат без потери новых данных.
