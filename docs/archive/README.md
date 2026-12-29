# Архив документации Bridge

Сюда перенесены материалы, которые больше не являются действующими инструкциями.
Канон ролей не меняется: [README](../../README.md) — цель, [plan.md](../../plan.md) — план,
[MAP.md](../../MAP.md) — состояние, [DEV_HANDOFF.md](../../DEV_HANDOFF.md) — передача,
[docs/](../README.md) — техника.

## superseded — снятые дубли и старые handoff

| Файл | Почему в архиве |
|---|---|
| [superseded/plan-2026-11-16.txt](superseded/plan-2026-11-16.txt) | Старый текстовый план; действующий план — `plan.md` |
| [superseded/Bridge_plan_TZ-2026-11-24.txt](superseded/Bridge_plan_TZ-2026-11-24.txt) | Склейка устаревших PLAN и TZ |
| [superseded/TZ-cli-chat-dispatcher.txt](superseded/TZ-cli-chat-dispatcher.txt) | Текстовый дубль `docs/TZ.md` |
| [superseded/HANDOFF_CURRENT.md](superseded/HANDOFF_CURRENT.md) | Ноябрьский снимок передачи |
| [superseded/PROMPT_FOR_AGENT.md](superseded/PROMPT_FOR_AGENT.md) | Ноябрьский промпт песочницы |
| [superseded/UI_PLAN.md](superseded/UI_PLAN.md) | Исторический план мини-пульта 27 ноября |

## reports-2026-12 — отчёты M0, B и диагностики

Отчёты этапов Production/Sandbox, Architecture B и ACP. Это история проверок,
не текущее состояние. Актуальный статус — в MAP.

Полезная проектная документация, допустимая к будущей публикации:

- `BRIDGE_ARCHITECTURE_AUDIT.txt`, `BRIDGE_ARCHITECTURE_B_FINAL.txt`,
  `BRIDGE_ARCHITECTURE_B_VALIDATION.txt`
- `BRIDGE_M0_1_REPORT.txt`, `BRIDGE_M0_2_REPORT.txt`, `BRIDGE_M0_4_REPORT.txt`
- `BRIDGE_M0_5A_REPORT.txt`, `BRIDGE_M0_5A_FINAL_REPORT.txt`, `BRIDGE_M0_5C_REPORT.txt`

Локальные диагностические оригиналы остаются на диске и в публикацию не входят:
живые pin/binding/task/turn, домашние пути и следы авторизации. Их не индексировать.

- `ACP_AUTH_DIAGNOSTICS.txt`, `BRIDGE_ARCHITECTURE_B_LIVE.txt`
- `BRIDGE_M0_3_REPORT.txt`, `BRIDGE_M0_5B_PREP_REPORT.txt`, `BRIDGE_M0_5B_REPORT.txt`
- `BRIDGE_M0_5B_SWITCH_REPORT.txt`, `BRIDGE_M0_5C_RESTART_E2E_REPORT.txt`
- `BRIDGE_SEND_PERMIT_LIVE.txt`, `BRIDGE_P0_ARCHITECTURE_AUDIT.md`

Обезличенный вариант при необходимости: те же выводы без pin, binding_id,
task_id, turn_id и путей профиля; для P0 — пример пути без домашнего каталога.

Ноябрьские живые отчёты остаются в [docs/reports/](../reports/).

Тексты в `superseded/` — исторические снимки. Относительные ссылки внутри
`plan-2026-11-16.txt`, `Bridge_plan_TZ-2026-11-24.txt` и `TZ-cli-chat-dispatcher.txt`
сохранены как в оригинале. Действующие инструкции — только канон в корне и `docs/`.
