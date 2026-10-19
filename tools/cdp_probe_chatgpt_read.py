"""Read ChatGPT assistant replies via CDP only. No OS focus/mouse/keys."""

from __future__ import annotations

import asyncio
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cdp_probe import (  # noqa: E402
    CHROME_PORT,
    CdpSession,
    find_chatgpt_page,
    foreground_hwnd,
    hwnd_title,
    list_targets,
    measure,
)

READ_JS = r"""
(() => {
  const body = (document.body && document.body.innerText) || '';
  const loginWall = /войдите в систему|log in|sign up to|зарегистрироваться/i.test(body)
    && !document.querySelector('[data-message-author-role="assistant"], [data-turn="assistant"]');

  const assistants = [
    ...document.querySelectorAll('[data-message-author-role="assistant"]'),
    ...document.querySelectorAll('[data-turn="assistant"]'),
    ...document.querySelectorAll('section[data-testid^="conversation-turn-"][data-turn="assistant"]'),
  ];
  // dedupe by node
  const uniq = [...new Set(assistants)];
  const texts = uniq.map((el, i) => {
    const t = (el.innerText || '').trim();
    return { i, len: t.length, preview: t.slice(0, 280), hasSendMarker: t.includes('[[BRIDGE:SEND]]'), hasStopMarker: t.includes('[[BRIDGE:STOP]]') };
  }).filter(x => x.len > 0);

  const copyBtns = [...document.querySelectorAll(
    'button[data-testid="copy-turn-action-button"], button[aria-label*="Copy"], button[aria-label*="Копировать"]'
  )].map(b => ({
    testid: b.getAttribute('data-testid'),
    aria: b.getAttribute('aria-label'),
    disabled: !!b.disabled
  }));

  const streaming = !!(
    document.querySelector('button[aria-label*="Stop"], button[data-testid="stop-button"], .result-streaming')
  );

  const input = document.querySelector('#prompt-textarea, #mobile-composer-prompt, [data-testid="prompt-textarea"], div.ProseMirror#prompt-textarea');

  return {
    href: location.href,
    title: document.title,
    ready: document.readyState,
    loginWall,
    assistantCount: texts.length,
    last: texts.length ? texts[texts.length - 1] : null,
    allPreviews: texts.slice(-3),
    copyButtonCount: copyBtns.length,
    copyButtons: copyBtns.slice(-5),
    streaming,
    hasComposer: !!input,
    composerTag: input ? input.tagName + (input.id ? '#' + input.id : '') : null,
    bodyLen: body.length
  };
})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    report: dict = {
        "fg0": {"hwnd": fg0, "title": hwnd_title(fg0)},
        "port": CHROME_PORT,
    }

    try:
        targets = list_targets(CHROME_PORT)
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["blocker"] = f"CDP 9222 unreachable: {exc}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    page = find_chatgpt_page(targets)
    pages = [
        t for t in targets
        if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or "").lower()
    ]
    report["chatgpt_pages"] = [
        {"title": t.get("title"), "url": t.get("url"), "id": t.get("id")} for t in pages
    ]

    if not page:
        report["ok"] = False
        report["blocker"] = "No chatgpt.com page on port 9222"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    session = CdpSession(page["webSocketDebuggerUrl"])
    await session.connect()
    try:
        await session.call("Runtime.enable")
        # Two reads spaced apart — stability check without focus
        r1 = await session.evaluate(READ_JS)
        await asyncio.sleep(1.2)
        r2 = await session.evaluate(READ_JS)
        report["read1"] = r1
        report["read2"] = r2
        report["focus_after"] = measure("chatgpt_read", fg0)

        stable = False
        if r1 and r2 and r1.get("last") and r2.get("last"):
            stable = r1["last"].get("preview") == r2["last"].get("preview")

        logged_in = not (r2 or {}).get("loginWall", True)
        has_reply = bool((r2 or {}).get("assistantCount"))
        fg_ok = not report["focus_after"]["changed"]

        report["ok"] = logged_in and has_reply and fg_ok
        report["checks"] = {
            "logged_in": logged_in,
            "has_assistant_reply": has_reply,
            "read_stable_1s": stable,
            "foreground_unchanged": fg_ok,
            "composer_present": bool((r2 or {}).get("hasComposer")),
            "copy_buttons_visible": ((r2 or {}).get("copyButtonCount") or 0) > 0,
            "streaming": bool((r2 or {}).get("streaming")),
        }
        if not logged_in:
            report["blocker"] = "Still looks like login wall"
        elif not has_reply:
            report["blocker"] = (
                "Logged in / composer may work, but no assistant message nodes found. "
                "Open a chat that already has an assistant reply."
            )
        elif not fg_ok:
            report["blocker"] = "Foreground window changed during read"
    finally:
        await session.close()

    path = ROOT / "tools" / "cdp_probe_chatgpt_read_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nWrote {path}")


if __name__ == "__main__":
    asyncio.run(main())
