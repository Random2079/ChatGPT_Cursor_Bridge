"""Deeper DOM dump for ChatGPT + Cursor send controls. No focus steal."""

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
    CURSOR_PORT,
    CdpSession,
    find_chatgpt_page,
    foreground_hwnd,
    hwnd_title,
    list_targets,
    measure,
)


CHATGPT_JS = r"""
(() => {
  const pick = (sel) => [...document.querySelectorAll(sel)].slice(0, 12).map(el => ({
    tag: el.tagName,
    id: el.id,
    role: el.getAttribute('role'),
    testid: el.getAttribute('data-testid'),
    aria: el.getAttribute('aria-label'),
    type: el.getAttribute('type'),
    disabled: !!el.disabled,
    text: (el.innerText || '').trim().slice(0, 60),
    cls: (el.className || '').toString().slice(0, 60)
  }));
  return {
    href: location.href,
    title: document.title,
    ready: document.readyState,
    bodyLen: (document.body && document.body.innerText || '').length,
    bodyPreview: (document.body && document.body.innerText || '').slice(0, 400),
    prompt: pick('#prompt-textarea, [data-testid="prompt-textarea"], div[contenteditable="true"], textarea'),
    buttons: pick('button').filter(b => /send|submit|log|sign|продолж|войти|google|copy|stop/i.test(
      JSON.stringify(b)
    )),
    loginHints: /log in|sign up|войти|continue with|email/i.test(document.body.innerText || '')
  };
})()
"""

CURSOR_JS = r"""
(() => {
  const prompt = document.querySelector('[aria-label="Prompt"], .ui-prompt-input-editor__input, .ProseMirror[contenteditable="true"]');
  const near = [];
  if (prompt) {
    let root = prompt.closest('form') || prompt.parentElement;
    for (let i = 0; i < 6 && root; i++) {
      near.push({
        depth: i,
        tag: root.tagName,
        cls: (root.className || '').toString().slice(0, 80),
        buttons: [...root.querySelectorAll('button')].map(b => ({
          aria: b.getAttribute('aria-label'),
          title: b.getAttribute('title'),
          testid: b.getAttribute('data-testid'),
          disabled: !!b.disabled,
          text: (b.innerText || '').trim().slice(0, 40),
          cls: (b.className || '').toString().slice(0, 60)
        }))
      });
      root = root.parentElement;
    }
  }
  const allInteresting = [...document.querySelectorAll('button')].map(b => ({
    aria: b.getAttribute('aria-label'),
    title: b.getAttribute('title'),
    testid: b.getAttribute('data-testid'),
    disabled: !!b.disabled,
    text: (b.innerText || '').trim().slice(0, 40)
  })).filter(b => /send|submit|agent|run|go|arrow|prompt|stop|cancel|enter/i.test(
    JSON.stringify(b)
  ));
  // Try insert into prompt without submitting
  let insert = { tried: false };
  if (prompt) {
    prompt.focus();
    document.execCommand('selectAll', false, null);
    const ok = document.execCommand('insertText', false, '[[BRIDGE_PROBE]] dom-only');
    insert = {
      tried: true,
      execOk: ok,
      text: (prompt.innerText || '').slice(0, 80)
    };
  }
  return {
    hasPrompt: !!prompt,
    promptAria: prompt && prompt.getAttribute('aria-label'),
    near,
    interestingButtons: allInteresting.slice(0, 40),
    insert
  };
})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    report = {"fg": {"hwnd": fg0, "title": hwnd_title(fg0)}}

    # ChatGPT
    page = find_chatgpt_page(list_targets(CHROME_PORT))
    if page:
        s = CdpSession(page["webSocketDebuggerUrl"])
        await s.connect()
        try:
            await s.call("Runtime.enable")
            report["chatgpt"] = await s.evaluate(CHATGPT_JS)
        finally:
            await s.close()
    else:
        report["chatgpt"] = {"blocker": "no chatgpt page"}

    report["focus_after_chatgpt"] = measure("chatgpt_dom", fg0)

    # Cursor workbench
    targets = list_targets(CURSOR_PORT)
    wb = next(
        (t for t in targets if t.get("type") == "page" and "workbench" in (t.get("url") or "")),
        None,
    )
    if wb:
        s = CdpSession(wb["webSocketDebuggerUrl"])
        await s.connect()
        try:
            await s.call("Runtime.enable")
            report["cursor"] = await s.evaluate(CURSOR_JS)
        finally:
            await s.close()
    else:
        report["cursor"] = {"blocker": "no workbench page"}

    report["focus_after_cursor"] = measure("cursor_dom", foreground_hwnd())
    report["fg_unchanged"] = report["focus_after_chatgpt"]["before"] == report["focus_after_cursor"]["after"] and not report["focus_after_chatgpt"]["changed"] and not report["focus_after_cursor"]["changed"]

    path = ROOT / "tools" / "cdp_probe_dom_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
