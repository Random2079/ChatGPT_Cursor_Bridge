# Bridge — продолжение работы · 30 декабря 2026

## Текущая работа — MULTICHAT.07.2-A

В isolated-режиме штатный `make_production_service()` после успешного `ChannelLease.acquire()` публикует поколение через `publish_bridge_generation()`. Перезапуск снимает leftover и выдаёт новый токен; старые lease недействительны. Без флага поколение не публикуется. Проверено на временном Production-каталоге: [part 43](docs/parts/43-multichat-07.2-a.md), `tests/test_gpt_channel_generation_launch.py` 3 passed. DOM и живой Send не проверялись.

## Git на момент передачи — 2026-12-30

| Поле | Значение |
|---|---|
| Workdir | `C:\Dev\DS\ChatGPT_Cursor_Bridge` |
| Branch | `cursor/autonomous-project-loop-f69a` |
| HEAD local | `fe0079f941c69095cfaf46cd73215001f35ecbd0` (до коммита 07.2-A) |
| HEAD origin | `ee8df6d9db40347596e18621b29034fa5db4ff78` |
| Upstream | `origin/cursor/autonomous-project-loop-f69a` |
| WIP | код и документы 07.2-A до коммита |
| Next | Не начинать следующий этап. Native Messaging не решать без нового задания |
| Blockers | Единственная регистрация host ведёт в Production. Push запрещён |

## Что проверено

- [07.2-A](docs/parts/43-multichat-07.2-a.md): isolated старт публикует поколение, hello A/B проходит, перезапуск отвергает старый lease, одноканальный старт поколение не пишет.
- [07.2](docs/parts/42-multichat-07.2.md): Native Messaging по-прежнему ведёт только в Production. Не выдавать стенд за живую приёмку.

## Решения и границы

Сохранять адрес исходной беседы, проверку документа, привязки и эпохи, STOP, защиту черновика и дедупликацию. При неопределённом исходе не повторять исполнение или отправку автоматически.

Без отдельного разрешения не переключать Production, не менять регистрацию host, профиль Chrome и установленный пакет, не отправлять задания, не начинать следующий этап или M5. Push запрещён.

[План](plan.md) — верх и нужный этап. [Архитектура](ARCHITECTURE.md) — по затронутым контрактам. MAP — архив. Порядок — [AGENTS.md](AGENTS.md).
