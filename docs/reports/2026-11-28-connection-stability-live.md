# Bridge connection / catalog stability — live report 2026-11-28

## Исправлено
- Единый GPT-каталог: open tabs + sidebar + saved pin, dedup по conversation id, статусы `open` / `sidebar-only` / `saved-unavailable` / `ambiguous`; single-flight refresh с generation guard.
- Cursor Desktop CDP отделён от CLI/ACP: источник `desktop-cdp` не маскируется под «пустой список» при отсутствии `:9226`.
- Read-only каталог CLI-сессий из `~/.cursor/chats/*/meta.json`; выбор сессии персистится; resume только через `--resume` / `session/load`, без auto-new.
- `diagnose_cursor`: на живой сборке без CDP → `desktop_cdp_unsupported`, `action=null` (без restart-loop).
- Per-lane async workers в `MultiAgentHub.process_ready(wait=False)`: stalled lane A не HOL-блокирует lane B; probe/cache Codex и Cursor разделены; UI показывает `source` / `unavailable_reason` / `checked_at_ms`.

## Подтверждено живьём (без Codex / без session/prompt)
- GPT CDP `:9222` отвечает; Cursor 3.32.10 запущен из `AppData\Local\Programs\cursor`, `:9226` недоступен.
- `diagnose_cursor` → `desktop_cdp_unsupported`, `action=None`.
- CLI sessions listed (8+); `agent status` → logged in.
- ACP `initialize` OK; `session/load` известной сессии → **fail-closed** (`AcpSessionNotRestored`, новая сессия не создаётся).
- Bridge restart: `pythonw launch_react_r2.py` 16000→26360; Cursor processes остались (17); inbox counts неизменны (`captured=12`, `sent=43`, pin тот же); `journal_blocking=None`; старые captured не ушли в Send (автоотправка после рестарта disarm).
- После рестарта GPT-каталог: `open=1` + `saved-unavailable=1` (сохранённый pin виден отдельно).

## Официальные ограничения Cursor Desktop
- Desktop CDP на текущей сборке Cursor **не поддержан / недоступен**. Это не баг Bridge-листинга «пустых чатов».
- CLI/ACP resume продолжает **свою** CLI-сессию; это **не** присоединение к произвольному IDE DOM-чату Agents.

## Оставшиеся риски
- ACP `session/load` для старых meta.json id может fail-closed даже при наличии файла — нужна явная приёмка resume на свежей CLI-сессии Bridge.
- GPT sidebar пуст, пока в Bridge Chrome нет вкладки ChatGPT; обычный Chrome ≠ CDP `:9222`.
- Старые `captured` в inbox остаются на диске; после arm могут снова рассматриваться шлюзом по правилам свежести — не трогали и не replay-или при проверке.
- Native-host transactional `rebind` vs прямой `write_pin` из mini confirm — прежняя граница; disarm / cancel return / observe_required сохранены на RPC-пути.

## Проверки офлайн
- Python профильный набор + новые catalog/CLI/isolation тесты: PASS (disconnect/CLI после ослабления resume-token).
- Vitest 106 PASS; Vite build + CSS isolation PASS.
