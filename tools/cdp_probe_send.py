"""Targeted send probe: Cursor Send Now + ChatGPT mobile composer. No OS input."""

from __future__ import annotations

import asyncio
import json
import sys
import time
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

MARKER = f"[[BRIDGE_PROBE]] ping {int(time.time())}"


CURSOR_SEND = f"""
(async () => {{
  const marker = {json.dumps(MARKER)};
  const prompt = document.querySelector('[aria-label="Prompt"]');
  if (!prompt) return {{ ok: false, reason: 'no aria=Prompt' }};
  if ((prompt.className || '').includes('readonly')) {{
    return {{ ok: false, reason: 'prompt is readonly class' }};
  }}
  prompt.focus();
  document.execCommand('selectAll', false, null);
  const inserted = document.execCommand('insertText', false, marker);
  await new Promise(r => setTimeout(r, 300));
  const send = document.querySelector('button[aria-label="Send Now"]');
  if (!send) return {{ ok: false, reason: 'no Send Now', inserted, text: (prompt.innerText||'').slice(0,100) }};
  if (send.disabled) return {{ ok: false, reason: 'Send Now disabled', inserted }};
  send.click();
  await new Promise(r => setTimeout(r, 500));
  return {{
    ok: true,
    method: 'Send Now click',
    inserted,
    promptText: (prompt.innerText || '').slice(0, 120),
    stopVisible: !!document.querySelector('button[aria-label="Stop generation"], button[aria-label*="Stop Ctrl"]')
  }};
}})()
"""

CHATGPT_SEND = f"""
(async () => {{
  const marker = {json.dumps(MARKER + ' chatgpt')};
  const el = document.querySelector('#prompt-textarea')
    || document.querySelector('#mobile-composer-prompt')
    || document.querySelector('textarea[aria-label*="ChatGPT"]')
    || document.querySelector('textarea[aria-label*="Чат"]');
  if (!el) return {{ ok: false, reason: 'no composer', login: /войти|log in|sign up/i.test(document.body.innerText||'') }};
  el.focus();
  const proto = window.HTMLTextAreaElement.prototype;
  const desc = Object.getOwnPropertyDescriptor(proto, 'value');
  if (desc && desc.set) desc.set.call(el, marker); else el.value = marker;
  el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  await new Promise(r => setTimeout(r, 300));
  const btn = document.querySelector('button[data-testid="send-button"]')
    || [...document.querySelectorAll('button')].find(b => /send|отправить/i.test((b.getAttribute('aria-label')||'') + (b.innerText||'')));
  if (btn && !btn.disabled) {{
    btn.click();
    return {{ ok: true, method: 'button', value: el.value.slice(0,80) }};
  }}
  return {{ ok: false, reason: 'no send', value: (el.value||'').slice(0,80), hasBtn: !!btn }};
}})()
"""


async def main() -> None:
    fg0 = foreground_hwnd()
    report = {"fg0": {"hwnd": fg0, "title": hwnd_title(fg0)}, "marker": MARKER}

    # Cursor
    targets = list_targets(CURSOR_PORT)
    wb = next((t for t in targets if t.get("type") == "page" and "workbench" in (t.get("url") or "")), None)
    if wb:
        s = CdpSession(wb["webSocketDebuggerUrl"])
        await s.connect()
        try:
            await s.call("Runtime.enable")
            report["cursor_send"] = await s.evaluate(CURSOR_SEND)
        finally:
            await s.close()
    report["focus_after_cursor"] = measure("cursor", fg0)

    # ChatGPT
    page = find_chatgpt_page(list_targets(CHROME_PORT))
    if page:
        s = CdpSession(page["webSocketDebuggerUrl"])
        await s.connect()
        try:
            await s.call("Runtime.enable")
            report["chatgpt_send"] = await s.evaluate(CHATGPT_SEND)
        finally:
            await s.close()
    report["focus_after_chatgpt"] = measure("chatgpt", foreground_hwnd())
    report["fg_unchanged"] = (
        not report["focus_after_cursor"]["changed"]
        and not report["focus_after_chatgpt"]["changed"]
        and report["focus_after_cursor"]["before"] == report["focus_after_chatgpt"]["after"]
    )

    path = ROOT / "tools" / "cdp_probe_send_result.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
