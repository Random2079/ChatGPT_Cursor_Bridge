"""
On logged-in chatgpt.com home: open a recent chat via JS click, read assistant.
No OS focus/mouse/keys.
"""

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

SNAPSHOT_JS = r"""
(() => {
  const body = (document.body && document.body.innerText) || '';
  const links = [...document.querySelectorAll('a, button, div[role="button"]')]
    .map(el => ({
      tag: el.tagName,
      href: el.getAttribute('href'),
      text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 80)
    }))
    .filter(x => x.text && x.text.length > 2 && x.text.length < 80);
  const recentish = links.filter(x =>
    /github|cursor|chatgpt|лимит|жалоб|сравнен|помощ/i.test(x.text)
    || (x.href || '').includes('/c/')
  );
  const assistants = [...document.querySelectorAll(
    '[data-message-author-role="assistant"], [data-turn="assistant"]'
  )].map(el => (el.innerText || '').trim()).filter(Boolean);
  return {
    href: location.href,
    title: document.title,
    bodyPreview: body.slice(0, 400),
    accountHint: /Yan Tyo|Plus|ChatGPT Plus/i.test(body),
    assistantCount: assistants.length,
    lastAssistantPreview: (assistants.slice(-1)[0] || '').slice(0, 300),
    recentCandidates: recentish.slice(0, 15),
    cLinks: links.filter(x => (x.href || '').includes('/c/')).slice(0, 10)
  };
})()
"""

OPEN_RECENT_JS = r"""
(() => {
  // Prefer real conversation links
  const anchors = [...document.querySelectorAll('a[href*="/c/"]')];
  if (anchors.length) {
    const a = anchors[0];
    a.click();
    return { ok: true, method: 'a[href*=/c/]', href: a.getAttribute('href'), text: (a.innerText||'').trim().slice(0,80) };
  }
  // Fallback: click sidebar row by known recent title from home body
  const wanted = ['Помощь с фильтром GitHub', 'Сравнение GPT Astra Cursor', 'Бесплатный лимит ChatGPT'];
  for (const title of wanted) {
    const el = [...document.querySelectorAll('a, div, span, button')]
      .find(n => (n.innerText || '').trim() === title);
    if (el) {
      const clickable = el.closest('a') || el;
      clickable.click();
      return { ok: true, method: 'text-match', text: title };
    }
  }
  return { ok: false, reason: 'no /c/ links and no recent title match', anchorCount: anchors.length };
})()
"""

READ_JS = r"""
(() => {
  const assistants = [...document.querySelectorAll(
    '[data-message-author-role="assistant"], [data-turn="assistant"]'
  )];
  const texts = assistants.map((el, i) => {
    const t = (el.innerText || '').trim();
    return { i, len: t.length, preview: t.slice(0, 350) };
  }).filter(x => x.len > 0);
  const copy = [...document.querySelectorAll(
    'button[data-testid="copy-turn-action-button"], button[aria-label="Copy response"], button[aria-label="Копировать ответ"]'
  )];
  return {
    href: location.href,
    title: document.title,
    assistantCount: texts.length,
    last: texts.slice(-1)[0] || null,
    last2: texts.slice(-2),
    copyCount: copy.length,
    hasDesktopComposer: !!document.querySelector('#prompt-textarea, [data-testid="prompt-textarea"]'),
  };
})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    report: dict = {"fg0": {"hwnd": fg0, "title": hwnd_title(fg0)}}

    targets = [
        t for t in list_targets(CHROME_PORT)
        if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or "").lower()
    ]
    # Prefer non-/uc/ tab
    page = next((t for t in targets if "/uc/" not in (t.get("url") or "")), None) or (
        targets[0] if targets else None
    )
    if not page:
        report["ok"] = False
        report["blocker"] = "No chatgpt.com page"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    report["page"] = {"url": page.get("url"), "title": page.get("title"), "id": page.get("id")}
    session = CdpSession(page["webSocketDebuggerUrl"])
    await session.connect()
    try:
        await session.call("Runtime.enable")
        snap = await session.evaluate(SNAPSHOT_JS)
        report["before"] = snap

        if (snap or {}).get("assistantCount", 0) > 0:
            report["opened"] = {"ok": True, "method": "already_in_chat"}
        else:
            opened = await session.evaluate(OPEN_RECENT_JS)
            report["opened"] = opened
            # wait for navigation / render
            for _ in range(15):
                await asyncio.sleep(0.8)
                cur = await session.evaluate(READ_JS)
                if cur and cur.get("assistantCount", 0) > 0:
                    break
            report["focus_after_open"] = measure("open", fg0)

        # final double-read
        r1 = await session.evaluate(READ_JS)
        await asyncio.sleep(1.0)
        r2 = await session.evaluate(READ_JS)
        report["read1"] = r1
        report["read2"] = r2
        report["focus_after_read"] = measure("read", fg0)

        fg_ok = (not report.get("focus_after_open", {}).get("changed", False)) and (
            not report["focus_after_read"]["changed"]
        )
        has = bool((r2 or {}).get("assistantCount"))
        stable = bool(
            r1 and r2 and r1.get("last") and r2.get("last")
            and r1["last"].get("preview") == r2["last"].get("preview")
        )
        report["ok"] = fg_ok and has
        report["checks"] = {
            "foreground_unchanged": fg_ok,
            "assistant_reply_read": has,
            "read_stable_1s": stable,
            "copy_buttons": ((r2 or {}).get("copyCount") or 0) > 0,
            "account_hint_before": bool((snap or {}).get("accountHint")),
        }
        if not has:
            report["blocker"] = "Could not open/read an assistant reply via CDP DOM"
    finally:
        await session.close()

    path = ROOT / "tools" / "cdp_probe_chatgpt_open_read_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
