# UI_PLAN — Bridge mini (Галька + Матрица)

Обновлено: **2026-11-27**. План этапов — [plan.md](../../../plan.md). Фактическое состояние — [MAP.md](../../../MAP.md).\
Транспортный якорь: **не трогать** код на/после `5b5f151` (extension, native-host, streaming, pin, gpt_return queue).

## Источники

- Согласованный гибрид Astra: «Галька» (формы/карточки) + «Матрица» (точечная графика Nothing OS).
- Макеты: `docs/design-previews/sidebar-study/` + скрины пользователя в чате.
- Шрифт: один современный sans (без Georgia).

## Палитра

| Токен | Hex |
|-------|-----|
| Фон | `#202320` |
| Карточки | `#303530` |
| Текст | `#F5F2E9` |
| Вторичный | `#B7BDB2` |
| Акцент | `#F3B692` |
| Подключение | `#B7D5A8` |
| STOP текст | `#FFAD9F` |
| STOP фон | `#422F2B` |

## Home

- Logo Bridge слева · ⚙ справа.
- Карточка активности: графит в ожидании, персик при работе; точечная графика; **реальное** состояние + elapsed (без фейкового %).
- Компактные GPT/Cursor.
- Автоотправка / автовозврат: подпись слева, switch справа.
- Последняя задача + статус доставки.
- Nav: История / Агенты / Логи.
- Широкий STOP снизу (всегда в зоне видимости footer).

## Внутренние страницы

Компоновка «Гальки», компактнее заголовки/отступы. Функции history / agents / settings / logs без потерь.

## Адаптив

- База **338 CSS px**, диапазон **280–400**.
- `min-width:0`, `box-sizing:border-box`, flex/grid без горизонтального overflow.
- Скролл только у `.mini-page`; STOP в footer.
- Проверка WebView2 + DPI Windows при скриншотах 280 / 338 / 400.

## Motion

Hover 100 ms · press 70 ms · toggle 140 ms · page 150 ms.\
Точечная анимация только при `active`. Pause при `document.hidden`. `prefers-reduced-motion`.

## Порядок

1. ✅ UI_PLAN
2. ✅ TransferMini + CSS astra (`.mini-astra`, палитра, STOP footer, DotMatrix)
3. ✅ Vitest 15 PASS + build `index-Bfrc82Yd.js` / `main-Cddypiem.css`
4. 🟡 Превью `docs/design-previews/sidebar-study/astra-hybrid.html` (280/338/400 + inner pages); живые скрины WebView после рестарта Bridge
5. ⬜ Ручная визуальная приёмка (без новых фич)
