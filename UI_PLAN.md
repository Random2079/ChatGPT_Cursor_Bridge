# UI_PLAN — мини-окно Bridge (рефактор по макетам)

Обновлено: **2026-11-27**. Канон статуса — MAP.md.

## Источники

- Пользовательские макеты: основной пульт / История / Агенты / Настройки (скрины в чате).
- Pinterest-пины: открытие дало только метаданные (403/login). По названиям и общим dark-app паттернам:
  - тёмный tool-UI, минимальные emoji/иконки;
  - soft glow на активных toggle (двойной box-shadow, 200–300 ms);
  - spring thumb / hover press без постоянного GPU-шума;
  - `prefers-reduced-motion` → без glow/spring.

## Навигация

Одна страница за раз (`page`): `home` | `history` | `agents` | `settings` | settings-sub.

- Home: статусы, toggle, режим/последняя задача, footer История/Агенты/Логи/STOP, ⚙ в шапке.
- История / Агенты / Настройки — отдельные экраны с «←», не overlay на home.
- Клики внутри панели: `stopPropagation` + no-drag зоны; autohide не от клика по записи.

## Функции

| Зона | Поведение |
|------|-----------|
| Toggle автоотправка/автовозврат | Prefs на диск + process auth; gates (pin/draft/STOP) без ослабления |
| История | Название, время, исполнитель, статус; expand задание/ответ; copy; ID в details |
| Агенты | Карточки alias/status/repo/chat; + исполнитель; Codex — только placeholder |
| Настройки | Подключения (GPT/Cursor), Автоматизация, Внешний вид, Контекст, Диагностика |

## Не трогать

Расширение, native-host, pin, inbox, CDP transport, gpt_return очередь/формат, multi-agent routing, текущие привязки агентов.

## Порядок

1. ✅ Checkpoint `9827a0f` (транспорт WIP)
2. ✅ Компоновка + навигация (`page` shell)
3. ✅ История + настройки (5 подразделов) + prefs режимов
4. ✅ CSS polish / soft glow toggle / reduced-motion
5. 🟡 Vitest PASS → build → отчёт в GPT; ручная приёмка в живом мини
