"""Inspect message DOM shape on the logged-in ChatGPT conversation tab."""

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

JS = r"""
(() => {
  const attrs = {};
  const sample = [];
  for (const el of document.querySelectorAll('[data-message-author-role], [data-turn], [data-testid*="conversation"], [data-testid*="message"], article, [class*="agent"], [class*="assistant"]')) {
    const key = [
      el.tagName,
      el.getAttribute('data-message-author-role'),
      el.getAttribute('data-turn'),
      el.getAttribute('data-testid'),
      (el.className || '').toString().slice(0, 60)
    ].join('|');
    attrs[key] = (attrs[key] || 0) + 1;
    if (sample.length < 25) {
      sample.push({
        tag: el.tagName,
        role: el.getAttribute('data-message-author-role'),
        turn: el.getAttribute('data-turn'),
        testid: el.getAttribute('data-testid'),
        aria: el.getAttribute('aria-label'),
        cls: (el.className || '').toString().slice(0, 80),
        textLen: (el.innerText || '').trim().length,
        preview: (el.innerText || '').trim().slice(0, 120)
      });
    }
  }

  // Heuristic: blocks after "ChatGPT сказал" / assistant headings
  const all = [...document.querySelectorAll('div, article, section')];
  const long = all
    .map(el => ({ cls: (el.className||'').toString().slice(0,60), testid: el.getAttribute('data-testid'), len: (el.innerText||'').trim().length, preview: (el.innerText||'').trim().slice(0,160) }))
    .filter(x => x.len > 80 && x.len < 4000)
    .slice(0, 20);

  // Copy buttons near replies
  const copies = [...document.querySelectorAll('button')].filter(b => {
    const a = (b.getAttribute('aria-label') || '') + (b.getAttribute('data-testid') || '');
    return /copy|копир/i.test(a);
  }).map(b => ({ aria: b.getAttribute('aria-label'), testid: b.getAttribute('data-testid') }));

  // Parse body turns by UI labels (RU/EN)
  const body = document.body.innerText || '';
  const parts = body.split(/\n(?=Вы сказали:|You said:|ChatGPT сказал:|ChatGPT said:)/);
  const labeled = parts.slice(0, 12).map(p => p.slice(0, 200));

  return {
    href: location.href,
    title: document.title,
    attrHistogram: attrs,
    sample,
    longBlocks: long,
    copyButtons: copies.slice(0, 10),
    labeledTurnCount: parts.length,
    labeledPreview: labeled,
    markdownCount: document.querySelectorAll('.markdown, .prose, [class*="markdown"]').length
  };
})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    targets = [
        t for t in list_targets(CHROME_PORT)
        if t.get("type") == "page"
        and "chatgpt.com" in (t.get("url") or "").lower()
        and "/c/" in (t.get("url") or "")
    ]
    if not targets:
        targets = [
            t for t in list_targets(CHROME_PORT)
            if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or "").lower() and "/uc/" not in (t.get("url") or "")
        ]
    if not targets:
        print(json.dumps({"ok": False, "blocker": "no chat tab"}, ensure_ascii=False, indent=2))
        return

    page = targets[0]
    session = CdpSession(page["webSocketDebuggerUrl"])
    await session.connect()
    try:
        await session.call("Runtime.enable")
        data = await session.evaluate(JS)
        report = {
            "fg0": {"hwnd": fg0, "title": hwnd_title(fg0)},
            "page": {"url": page.get("url"), "title": page.get("title")},
            "dom": data,
            "focus_after": measure("dom_shape", fg0),
        }
        # Success criteria for "can read replies": body has ChatGPT said / copy buttons / long blocks
        can_read = bool(
            data
            and (
                (data.get("copyButtons") and len(data["copyButtons"]) > 0)
                or (data.get("labeledTurnCount") or 0) > 1
                or (data.get("longBlocks") and len(data["longBlocks"]) > 0)
            )
        )
        report["ok"] = can_read and not report["focus_after"]["changed"]
        report["checks"] = {
            "foreground_unchanged": not report["focus_after"]["changed"],
            "can_read_reply_text": can_read,
            "classic_role_attrs": any("assistant" in k for k in (data or {}).get("attrHistogram", {})),
        }
    finally:
        await session.close()

    path = ROOT / "tools" / "cdp_probe_chatgpt_dom_shape_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
