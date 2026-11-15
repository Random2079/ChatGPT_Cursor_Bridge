# Baseline: явная установка границы без переигрывания истории

## Причина

В прежнем connect baseline создавался автоматически: rows первого GPT snapshot и
anchor=последний native ID. Он жил только в памяти. Observe требовал его присутствия
в каждом следующем DOM snapshot и при исчезновении останавливался. Поэтому текст
«Нет baseline anchor» не доказывал, что baseline никогда не создавался.

ChatGPT использует виртуализацию/перемонтаж DOM. Read-only снимки этой серии работ
показывают разный загруженный набор native IDs в том же Main target. Точный ID
потерянного старого anchor не сохранялся, поэтому ретроспективно он не установлен.
В пользовательском state до правки baseline receipt отсутствовал; старая попытка
по-прежнему stopped/abandoned. При текущем live RO чтении Main streaming=true,
последние rows ещё не complete: baseline не устанавливался и тексты не отправлялись.

## Реализация

Новое подключение требует owner action «Установить baseline — только новые задания».
Проверяются два свежих одинаковых GPT snapshot, последний завершённый assistant,
pin обоих чатов, cursor idle, legacy и journal, отсутствие worker/active grant.
Текущие загруженные native IDs становятся seen, текущие @Cursor SHA становятся
baseline_ignored_payloads; сохраняются receipt и audit. Ничего не выдаёт Send grant.

Новый snapshot показывает baseline_required/can_initialize_baseline/anchor, после
успеха — «Готов к новым заданиям». Только более новые явные текстовые команды могут
стать новым preview. Старый тест №2 пропускается. Тот же игнорируемый body нельзя
подготовить даже с новым message ID. Старые journal/abandoned/used payloads остаются.

Restart/смена чата не возобновляют наблюдение автоматически. Потеря anchor требует
нового owner action, а не автоматического rebase. Сброс pin из-за baseline-error
устранён: identity пары и граница наблюдения — разные проверки.

Пользовательский baseline не применялся автоматически. Его обновление допустимо
только после явного клика владельца; рабочая история на диске не правилась вручную.

## Проверки

104 backend/core/RPC/closure теста PASS, затем 13 focused baseline/revoked тестов
PASS с дополнительной регрессией revoked auth. 21 React PASS, production build PASS.
Проверены явное согласие, test №2/повтор body с новым ID, только новое задание,
missing anchor, restart, другой pin, pending/uncertain, worker, Stop, streaming,
draft и сбой сохранения. Все command/report доставки в тестах искусственные.

SHA настоящих journal/lane совпали с work/baseline-init-check/protected.json.
Live snapshot (только ID/роль/длина/complete) — live-rows.json рядом. Backup WIP там
же в before/. Без Live Send/ARM/E2E/очистки журналов/commit/push.

Действия владельца: переоткрыть Bridge → подтвердить подключение выбранной пары →
дождаться ответа GPT → установить baseline → дождаться ready → написать новое
задание. Уже написанный до baseline тест №2 заново не запускать.
