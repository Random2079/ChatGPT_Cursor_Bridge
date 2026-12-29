# FAIL: Mini Astra live ≠ макет (отчёт для GPT)

Дата: **2026-11-27** · ветка `cursor/autonomous-project-loop-f69a` · коммит UI `9b0e9d7` · build `index-Bfrc82Yd.js` / `main-Cddypiem.css`  
Транспорт **не трогать** (якорь `5b5f151`+): extension, host, pin, gpt_return queue/gates, streaming.

## Вердикт

Ручная приёмка **провалена**. Живой WebView2-пульт **не похож** на согласованный гибрид Галька+Матрица.  
Статический превью `http://127.0.0.1:8765/astra-hybrid` / `docs/design-previews/sidebar-study/astra-hybrid.html` выглядит как макет; **живой mini.html — нет**. Превью ≠ приёмка.

## Эталон (что должно быть)

- Макеты пользователя + PNG: `docs/design-previews/sidebar-study/astra-home-{280,338,400}.png`, `astra-inner-pages.png`
- HTML-эталон: `docs/design-previews/sidebar-study/astra-hybrid.html`
- План: `docs/archive/superseded/UI_PLAN.md` · палитра `#202320 / #303530 / #F5F2E9 / #B7BDB2 / #F3B692 / #B7D5A8 / #FFAD9F / #422F2B`
- Home: logo+⚙ · **карточка активности** (графит idle / персик busy + DotMatrix + elapsed) · чипы GPT/Cursor · switches label-left/track-right · последняя задача · nav **История / Агенты / Логи** · широкий STOP всегда виден
- Ширина 280–400, без гориз. overflow, один modern sans

## Что видно в живом пульте (скрин владельца)

1. ❌ Нет нормальной activity-карточки — вместо неё обрывок `BRIDGE TEST / BRIDGE` справа.
2. ❌ Нет DotMatrix / персикового busy-состояния.
3. ❌ У «Автоотправка / Автовозврат» **нет видимых switch-track** (только подписи в тёмном блоке).
4. ❌ **Пропал nav** История / Агенты / Логи (между last-task и STOP пустота).
5. ❌ Чип: **`Cursor Cursor недоступен`** — двойной префикс.
6. ⚠️ STOP есть, но общий layout «дырявый», не как макет.
7. Данные живые (last task «Изучаю макеты Astra…», GPT онлайн) → **новый TSX частично подхватился**, ломается в основном **CSS / композиция**, не «старый билд целиком».

## Вероятные причины (для фикса)

### A. Global CSS bleed на `<main>` / `<header>` / `button` — главный подозреваемый

В `desktop_ui/src/style.css` стили большого приложения:

```css
header { min-height:48px; padding:8px 18px; background:var(--sidebar); border-bottom:… }
main { padding:24px 32px 48px; … }
main > * { max-width:960px; margin-left:auto; margin-right:auto }
button { display:inline-flex; justify-content:center; border:1px solid; background:var(--surface-2); … }
```

`TransferMini` рендерит корень как `<main class="transfer-mini mini-astra">` и шапку как `<header class="mini-top">`.  
Статический `astra-hybrid.html` этих глобальных правил **не имеет** → поэтому превью ок, WebView нет.

**Фикс-направление:** либо сменить теги на `div`, либо в `.transfer-mini.mini-astra` жёстко перебить `main`/`header`/`button` (padding/max-width/border/background), либо вынести mini CSS в отдельный entry без large-app rules.

### B. Двойной «Cursor» в чипе

`TransferMini.tsx` ~310:

```tsx
Cursor {cursorOk ? 'онлайн' : cursorLabel}
```

`cursorLabel` = `automatic_cursor.status|detail` уже содержит «Cursor …» → получается `Cursor Cursor недоступен`.  
Нужна нормализация: не дублировать слово Cursor / брать short status.

### C. Flex / nav / switches

После bleed возможны: схлопнутый `.mini-page`, `margin-top:auto` у nav уводит кнопки из видимости, track `i` внутри `button` теряется на фоне global button styles. Проверить computed styles в WebView после фикса A.

## Что уже в репо (не пересобирать дизайн с нуля)

- `desktop_ui/src/TransferMini.tsx` — разметка Astra (классы есть)
- `desktop_ui/src/style.css` — блок `.transfer-mini.mini-astra` (но не изолирован от global)
- Vitest TransferMini **15 PASS** (jsdom не ловит visual bleed)
- Commit/push: `9b0e9d7`

## Задача GPT / исполнителю

1. Изолировать mini от global `main`/`header`/`button` (и проверить `label`/`h1`/`p` bleed).
2. Починить чип Cursor без дубля.
3. Добиться pixel-close к `astra-home-338.png` на home idle+busy; nav и switches видимы на 280/338/400.
4. Скрин/ручная приёмка **живого** WebView после рестарта Bridge — не HTML-превью.
5. **Не** менять транспорт / pin / gpt_return / extension.
6. Тесты обновить только если меняются aria/labels; build + короткий отчёт.

## Критерий DONE

Владелец говорит «похоже на макет» на живом пульте. Пока этого нет — **не FIXED**.
