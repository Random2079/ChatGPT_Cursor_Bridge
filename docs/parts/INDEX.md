# parts — индекс (техника)

Статус слоёв → **[MAP.md](../../MAP.md)**. Ниже только tech-приложения к [TZ.md](../TZ.md).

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
