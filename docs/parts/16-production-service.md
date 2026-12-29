# M0.4 — Production-сервис и интеграционная приёмка

Приложение к [part14](14-production-storage.md) и [part15](15-native-messaging-production.md).
План — [plan.md](../../plan.md). Состояние — [MAP.md](../../MAP.md).

## Что такое Production-сервис

`cli_dispatcher/desktop_production.py` собирает полноценный Bridge из компонентов
M0.1–M0.3. Это **не** второй раннер и не копия `DesktopService`: это тот же
`DesktopService` с четырьмя отличиями.

| Отличие | Sandbox (R2/R3) | Production |
|---|---|---|
| Маркер корня | `BRIDGE_R2_SANDBOX` | `BRIDGE_PRODUCTION` |
| `sandbox_root` | путь sandbox | `None` |
| `_guard_project_path` | только внутри sandbox | обычные пути реестра |
| Канал NM | `work\chrome-handoff-install` | подготовленный канал `--inbox` |
| Send journal | общий `bridge/` | `state/send_journal.sqlite3` |
| Владение каналом | нет | `ChannelLease` |

`make_production_service(root, channel_dir=…)` отказывает:

- `sandbox_channel_conflict` — если корень или канал лежит внутри sandbox
  (temp-состояние или `work/chrome-handoff-install`) либо наоборот;
- `production_root_not_initialized` — нет маркера `BRIDGE_PRODUCTION` или есть
  маркер sandbox;
- `production_path_redirected` — путь разрешается не туда (симлинк/junction);
- `native_channel_inside_state` — канал внутри `state/`;
- `native_channel_epoch_unverified` — `config.json` и `native-channel.json`
  расходятся по эпохе, binding, pin или пути inbox;
- `channel_owned_by_another_instance` — канал уже занят;
- `production_return_endpoint_unavailable` — relay не поднялся.

## Эпоха на всём пути

`binding_id` и `binding_epoch` идут сквозь транспорт:

| Звено | Что передаётся |
|---|---|
| content script | `binding_epoch` в `candidate` |
| worker → native host | `hello` возвращает `binding_epoch`; сессия хранит `bindingEpoch` |
| native host → inbox | `source_epoch` (lease_hash, binding_id, epoch) |
| `bridge_gate` | `screen_capture(event, channel)` + `source_epoch_matches` |
| хаб (admission) | `_check_production_task` → `screen_capture` по задаче |
| очередь возврата | `screen_return` + `archive_stale_returns` при старте |
| relay → worker | `offer.binding_epoch` сверяется с сессией |

**Старым сообщениям новая эпоха не присваивается.** Захват без штампа при
существующей эпохе → `unstamped_after_rebind`. Захват со старой эпохой →
`epoch_stale`. Результат для отречённого binding → `binding_retired`.

## Карантин вместо потери

Проверка M0.5a выявила аварийное окно. После сохранения очереди и до записи
карантина полная запись уже отсутствует в очереди. Прерывание процесса
оставляет только digest. Описанные ниже гарантии хранения справедливы
после успешной записи карантина. См. [отчёт M0.5a](../archive/reports-2026-12/BRIDGE_M0_5A_REPORT.txt).

Задача, отказанная **до** вызова исполнителя (устаревшая привязка, чужая эпоха),
не исполняется, но и не выбрасывается:

- тело, идентичность, `gpt_binding`, `binding_epoch` и причина пишутся в
  `state/multi_agent/quarantine.json`;
- результат получает статус `quarantined` с той же причиной;
- задача удаляется из живой очереди — она не должна выполниться позже;
- `quarantined()` даёт read-only список для разбора;
- повторная запись того же `task_id` не дублируется, первая причина сохраняется;
- при перезапуске карантин не возобновляется.

## Что сохраняется из существующего

STOP, дедупликация, история, сессии, автоотправка и автовозврат не переписаны:

- STOP — `automatic_send_auth`/`gpt_return_auth` + `global_stop`, как раньше;
- дедупликация — `delivery_seen.json` + `sent_digests`, как раньше;
- история — `results/`, `activity/`, `contexts/`, без изменений формата;
- сессии — ACP/Codex сессии в реестре, без изменений;
- автоотправка/автовозврат — те же модули, добавлены только проверки эпохи.

## Проверки

`tests/test_production_runtime.py` — 5 тестов:

1. `test_production_restart_and_native_delivery` — полный цикл через реальную
   фабрику, реальный native host по wire-протоколу и HTTP relay:
   миграция → пересоздание привязки → старт → `hello` → захват → исполнение →
   возврат → квитанция → перезапуск → переподключение → STOP → смена привязки.
   Счётчики `executor`, `offers`, `transport` сверяются на каждом шаге.
2. `test_production_launcher_and_sandbox_channel_conflict` — `--dry-ui` поднимает
   backend, маркер sandbox не появляется, sandbox-канал отвергается.
3–5. Карантин: отказ без вызова исполнителя, устойчивость и идемпотентность,
   статус `quarantined` в результате.

`work/release3/m04_first_launch.py` — первый запуск после миграции на синтетике:
старая lane-задача, готовый ответ и несостоявшееся ожидание. Доказывает
счётчиками, что исполнитель и транспорт не вызывались, а всё старое сохранено.

`work/release3/m04_isolated_build.py` — сборка расширения в отдельный каталог:
эпоха присутствует во всех точках отправки, живая сборка не изменена.

`work/release3/m04_channel_conflict.py` — один ключ реестра = один активный
канал; Production отказывается от sandbox-путей.

## Что осталось на M0.5

M0.4.1 добавляет устойчивый JSON-переход из очереди. Реестр Windows не
переключает уже работающий stdio-хост. Реальная миграция требует отдельного
GO, отсутствия старого native host и активных задач. PowerShell, порядок
проверок перепривязки и откат с сохранением новых данных описаны в [part17](17-m05-switch-procedure.md).

## Восстановление приёма и возврата (вариант B)

Lane сохраняет привязку к исходной записи inbox. При восстановлении
captured проверяется прежний lease. Для уже принятого pending с той же
эпохой можно подтвердить нового владельца, если задача ещё была в очереди
и запуск не начался. Сомнительные исходы остаются под защитой M0.

Новые подтверждённые результаты хранят намерение возврата в файле
результата. Startup восстанавливает его через обычную очередь. Сохранённые
квитанции и попытки исключают повтор. STOP включает не только текущую
очередь, но и ещё не поставленные в неё результаты уже принятых задач.
Чужая эпоха прекращает восстановление. Подробная проверка приведена в
[итоговом отчёте B](../archive/reports-2026-12/BRIDGE_ARCHITECTURE_B_FINAL.txt).
