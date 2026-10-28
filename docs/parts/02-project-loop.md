# 02 · Project loop: cycle, persist, WIP

| | |
|---|---|
| **Код** | Ориентир stage1: core/engine `project_loop` рядом с queue; единый busy-lock с Chrome/CLI send. |
| **Слой** | 1 |
| **Статус** | ⬜ см. [MAP](../../MAP.md) |
| **Навигация** | [INDEX](INDEX.md) · [TZ](../TZ.md) |

## States (минимум)

`idle` → `consent` → `prepare` → `coordinator` → `executor` → `host_tests` → `review` → (`coordinator`… | `complete` | `needs_user` | `stopped`)

Переходы при ошибке/uncertain/timeout/deny/cancel → `needs_user` или `stopped` **без** autoretry/resend.

## Deadlines

- Wall-clock: 60 min от confirm.
- Max 6 executor invocations per consent.
- Per provider: ≤600s and ≤ residual wall-clock.
- Near deadline: не стартовать шаг, который заведомо не укладывается; → `needs_user` / stop.

## Persist (before side-effect)

Durable запись: `task_id`, `state`, `round`, `deadline`, coordinator session + cursor session, baseline/scoped file hashes, `last_safe_phase`, `pending_operation`.

Restart Dispatcher с active task → восстановить UI как `needs_user`; **запрет** автоматического resend pending Chrome/CLI payload.

## Concurrency

- Одна active `project_loop`.
- Тот же mutex/busy, что обычный Send / Queue worker: нельзя параллельно слать в Chrome «из чата» и крутить цикл.
- Stop: только процессы/ожидания **этого** task_id.

## WIP policy

- Default cwd = выбранный existing project (не обязательный новый worktree).
- Snapshot hashes forbidden/overlap paths до executor.
- Если hash drift на чужих файлах / overlap → pause `needs_user`, не stage/commit чужое.
- Commit закрывающего слоя: только после coordinator `complete` + review policy; исключить известный чужой WIP.

## Host tests

Только команды из consent allowlist. stdout/stderr/exit → данные в context pack. Не интерпретировать GPT-текст как новую команду.

## Проверка (после stage1)

Offline: fake coordinator JSON + fake executor + isolated state dir; restart mid-pending → needs_user; dual-send blocked.
