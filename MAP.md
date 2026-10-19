# MAP — ChatGPT ↔ Cursor Bridge

## Статус

**CDP-probe (2026-10-20): foreground OK.** Bannerlord оставался foreground при open/read/send.

| | Read | Send (DOM) | FG не сменился |
|--|------|------------|----------------|
| ChatGPT CDP | частично (нужен логин для нормального чата) | да (`#mobile-composer-prompt` + button) | да |
| Cursor CDP | да | да (`[aria-label=Prompt]` + `Send Now`) | да |

Блокер моста снят по критерию «не мешать игре». Остаются продуктовые: логин ChatGPT в debug-Chrome, стабильные селекторы, не слать в чужой/текущий агент-чат по ошибке.

`LiveHotkeyAdapter` по-прежнему **запрещён** для live.

## Цель

Локальный мост ChatGPT ↔ Cursor **без** переключения окон, мыши и глобальных клавиш, пока пользователь в игре.

## Вердикт реализуемости (фон)

| Сторона | Фон без фокуса? | Как | Условие |
|---------|-----------------|-----|---------|
| **ChatGPT (Chrome)** | **Да, реалистично** | CDP / Playwright `connectOverCDP` → DOM: читать ответ, жать Copy или `innerText`, писать в `#prompt-textarea`, клик Send через JS | Chrome с `--remote-debugging-port=…` (отдельный профиль желателен). Без CDP — **нет**. |
| **Cursor** | **Условно да, не доказано на этой машине** | Тот же CDP на Electron: `--remote-debugging-port=…`, `Runtime.evaluate` / DOM poll чата | Cursor **должен быть перезапущен** с флагом. Селекторы чата **не API**, ломаются между версиями. |
| **UIA / pyautogui** | **Нет** | Focus, клики, Ctrl+V | Отклонено для live. |

Сейчас на машине порты `9222/9226/…` **закрыты** — ни Chrome, ни Cursor не в debug-режиме. Живой probe фона без рестарта Cursor здесь не сделать.

## Критерий готовности (обязательный)

Пользователь играет → мост **не** забирает foreground, **не** двигает мышь, **не** шлёт OS-hotkeys в систему.

Доказательство: оба направления read+send через CDP/DOM, без `set_focus` / `pyautogui` / `keyboard.send`.

## Цепочка (целевая, ещё не реализована)

```
app.py
  └─ BridgeEngine
        ├─ ChatGPTCdpAdapter  (CDP page chatgpt.com)
        └─ CursorCdpAdapter   (CDP Electron workbench)
```

Старая цепочка live HWND+hotkey — deprecated для production path.

## Файлы сейчас

| Путь | Роль |
|------|------|
| `app.py` / `bridge/engine.py` / markers / safety / mock | Лаборатория |
| `bridge/adapters/uia_live.py` | **Не использовать для игры** |
| `tools/inspect_windows.py` | UIA probe (фон не подтверждает) |

## Очередь

1. ~~Репозиторий + mock~~
2. **Стоп реализации live**, пока не будет CDP-probe обоих сторон
3. Пользователь: отдельный Chrome с debug-port + (отдельный) Cursor с debug-port
4. Короткий probe-скрипт: read/send без focus-steal → лог «game focus retained»
5. Только после зелёного probe — писать CDP-адаптеры

## Риски Cursor (почему «условно»)

- Нужен полный quit/relaunch с `--remote-debugging-port`.
- Много webview/targets — надо найти именно Agent/Chat panel.
- Composer/Chat DOM нестабилен; send через JS click обычно **не** крадёт OS-focus, но это надо **измерить** на Windows (GetForegroundWindow до/после).
- Если send потребует `Input.dispatchMouseEvent` с активацией окна — **fail**, не маскировать Alt+Tab.
