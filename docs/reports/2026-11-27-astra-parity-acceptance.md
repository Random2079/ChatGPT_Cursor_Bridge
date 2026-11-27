# Astra WebView parity — приёмка 2026-11-27

## Автоматика

| Проверка | Результат |
|----------|-----------|
| CSS isolation build-guard | PASS — `mini.html` → только `mini-*.css`; `index.html` → только `main-*.css` |
| Vitest (101) | PASS — Cursor chip без дубля; overflow 280/338/400 |
| `test_mini_geometry` + prefs + window_behavior | PASS |
| Browser visual (`test_astra_visual_browser`) | PASS — mean_abs ≤ 48 vs approved PNG |
| Native WebView2 (`smoke_astra_visual_native`) | PASS — mean_abs ≈ 35.4 @ 338×560, DPI 1.25; `no_focus_steal=true`; `scrollWidth<=clientWidth` |

Evidence: `work/astra-visual-native-*/report.json`, `work/astra-visual-browser/`.

## Ручная приёмка владельца

После рестарта Bridge открой живой mini на ширине 338:

1. Вид Home совпадает с `docs/design-previews/sidebar-study/astra-home-338.png` (activity, matrix, switches, nav, STOP).
2. Чип Cursor без «Cursor Cursor …».
3. 280 / 400 — без горизонтального скролла, контролы на месте.
4. Dock / auto-hide / resize не сбрасывают размер на 330×420.

Отметь здесь: ⬜ принято / ⬜ правки.
