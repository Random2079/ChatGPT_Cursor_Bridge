# Bridge mini · Astra hybrid (Галька + Матрица)

Дата: 2026-11-27. Транспортный якорь не трогали (`5b5f151`+).

## Сделано

- Home: logo + ⚙, activity (графит idle / персик busy + elapsed + DotMatrix), GPT/Cursor chips, Автоотправка/Автовозврат (label left / switch right), последняя задача, nav История/Агенты/Логи, sticky STOP.
- Внутренние: history / agents / logs / settings(+subs) — функции сохранены, компоновка компактнее, один sans.
- Адаптив: resize clamp **280–400**, база 338; `min-width:0`, скролл только у `.mini-page`.
- Motion: hover 100 / press 70 / toggle 140 / page 150 ms; matrix pulse только busy; pause при `document.hidden`; `prefers-reduced-motion`.

## Проверено

- Vitest TransferMini **15 PASS**
- Build: `desktop_ui/dist/assets/index-Bfrc82Yd.js`, `main-Cddypiem.css`
- Превью ширины: `docs/design-previews/sidebar-study/astra-home-{280,338,400}.png` + `astra-inner-pages.png`

## Ограничения

- Живой WebView2 после рестарта Bridge ещё не снят (PrintWindow) — нужна ручная визуальная приёмка.
- Новых фич нет.

## Следующий шаг

Рестарт Bridge → глянуть пульт на 280/338/400 → ок / правки.
