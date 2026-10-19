"""Probe EVERY chatgpt.com page on 9222 for assistant replies. No focus steal."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cdp_probe import (  # noqa: E402
    CHROME_PORT,
    CdpSession,
    foreground_hwnd,
    hwnd_title,
    list_targets,
    measure,
)

READ_JS = r"""
(() => {
  const body = (document.body && document.body.innerText) || '';
  const assistants = [...document.querySelectorAll(
    '[data-message-author-role="assistant"], [data-turn="assistant"], article[data-testid^="conversation-turn"]'
  )];
  const users = [...document.querySelectorAll('[data-message-author-role="user"], [data-turn="user"]')];
  const texts = assistants.map((el, i) => {
    const t = (el.innerText || '').trim();
    return { i, len: t.length, preview: t.slice(0, 320) };
  }).filter(x => x.len > 0);

  const copyBtns = [...document.querySelectorAll(
    'button[data-testid="copy-turn-action-button"], button[aria-label="Copy response"], button[aria-label="Копировать ответ"], button[aria-label*="Copy"], button[aria-label*="Копировать"]'
  )];

  // Prefer desktop composer markers
  const desktop = document.querySelector('#prompt-textarea, [data-testid="prompt-textarea"]');
  const mobile = document.querySelector('#mobile-composer-prompt');
  const navUser = document.querySelector('img[alt*="profile" i], button[aria-label*="Open profile"], [data-testid="profile-button"], button[aria-label*="Account"]');

  return {
    href: location.href,
    title: document.title,
    bodyPreview: body.slice(0, 500),
    bodyLen: body.length,
    assistantCount: texts.length,
    userCount: users.length,
    lastAssistant: texts.slice(-1)[0] || null,
    last3: texts.slice(-3),
    copyCount: copyBtns.length,
    hasDesktopComposer: !!desktop,
    hasMobileComposer: !!mobile,
    composer: desktop ? ('desktop:' + desktop.tagName + (desktop.id ? '#'+desktop.id : ''))
              : (mobile ? ('mobile:' + mobile.tagName + '#' + mobile.id) : null),
    looksLoggedIn: !!(desktop || (users.length + texts.length > 0) || navUser)
      && !/Войдите в систему, чтобы получать ответы/i.test(body),
    streaming: !!document.querySelector('.result-streaming, button[data-testid="stop-button"], button[aria-label*="Stop streaming"], button[aria-label*="Остановить"]')
  };
})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    report = {"fg0": {"hwnd": fg0, "title": hwnd_title(fg0)}, "pages": []}

    targets = [
        t for t in list_targets(CHROME_PORT)
        if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or "").lower()
    ]
    if not targets:
        report["ok"] = False
        report["blocker"] = "No chatgpt.com tabs"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    best = None
    for t in targets:
        item = {"title": t.get("title"), "url": t.get("url"), "id": t.get("id")}
        session = CdpSession(t["webSocketDebuggerUrl"])
        try:
            await session.connect()
            await session.call("Runtime.enable")
            data = await session.evaluate(READ_JS)
            item["read"] = data
            if data and data.get("assistantCount", 0) > 0:
                best = item
            elif data and data.get("looksLoggedIn") and best is None:
                best = item
        except Exception as exc:  # noqa: BLE001
            item["error"] = str(exc)
        finally:
            try:
                await session.close()
            except Exception:
                pass
        report["pages"].append(item)

    report["focus_after"] = measure("read_all", fg0)
    report["best"] = best
    fg_ok = not report["focus_after"]["changed"]
    has_reply = bool(best and best.get("read", {}).get("assistantCount"))
    logged = bool(best and best.get("read", {}).get("looksLoggedIn"))
    report["ok"] = fg_ok and has_reply
    report["checks"] = {
        "foreground_unchanged": fg_ok,
        "found_logged_in_tab": logged,
        "found_assistant_reply": has_reply,
    }
    if not has_reply:
        report["blocker"] = (
            "No assistant message nodes on any chatgpt.com tab. "
            "Open a conversation with at least one completed ChatGPT reply in the debug Chrome."
        )

    path = ROOT / "tools" / "cdp_probe_chatgpt_read_all_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
