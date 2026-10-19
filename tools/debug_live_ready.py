"""Quick readiness dump for ChatGPT + Cursor composers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.cdp.client import SyncCdp, list_targets
from bridge.cdp.discover import list_chatgpt_chats, list_chatgpt_home, list_cursor_workbenches

CG_JS = r"""
(() => {
  const els = [...document.querySelectorAll('textarea, [contenteditable="true"], #prompt-textarea, #mobile-composer-prompt')];
  return {
    href: location.href,
    title: document.title,
    bodyPreview: (document.body.innerText||'').slice(0,300),
    composers: els.slice(0,12).map(el => ({
      tag: el.tagName, id: el.id, role: el.getAttribute('role'),
      aria: el.getAttribute('aria-label'),
      testid: el.getAttribute('data-testid'),
      cls: (el.className||'').toString().slice(0,60),
      visible: !!(el.offsetWidth||el.offsetHeight)
    })),
    sendish: [...document.querySelectorAll('button')].filter(b => /send|отправ/i.test((b.getAttribute('aria-label')||'')+(b.innerText||'')+(b.getAttribute('data-testid')||''))).map(b => ({
      aria: b.getAttribute('aria-label'), testid: b.getAttribute('data-testid'), disabled: !!b.disabled, text: (b.innerText||'').slice(0,40)
    })).slice(0,10)
  };
})()
"""

CU_JS = r"""
(() => {
  const prompts = [...document.querySelectorAll('[aria-label="Prompt"], [aria-label*="Chat"], textarea, [contenteditable="true"]')].map(el => ({
    aria: el.getAttribute('aria-label'),
    cls: (el.className||'').toString().slice(0,80),
    readonly: (el.className||'').includes('readonly'),
    visible: !!(el.offsetWidth||el.offsetHeight),
    text: (el.innerText||el.value||'').slice(0,60)
  }));
  const buttons = [...document.querySelectorAll('button')].map(b => ({
    aria: b.getAttribute('aria-label'),
    disabled: !!b.disabled,
    text: (b.innerText||'').trim().slice(0,40)
  })).filter(b => b.aria || b.text).slice(0,60);
  return { title: document.title, prompts: prompts.slice(0,20), buttons };
})()
"""


def main() -> None:
    out = {"chatgpt": [], "cursor": []}
    for c in list_chatgpt_home(9222) + list_chatgpt_chats(9222):
        s = SyncCdp(c.ws_url)
        try:
            out["chatgpt"].append({"target": c.label(), "url": c.url, "dom": s.evaluate(CG_JS)})
        finally:
            s.close()
    # also any chatgpt page
    if not out["chatgpt"]:
        for t in list_targets(9222):
            if t.get("type") == "page" and "chatgpt.com" in (t.get("url") or ""):
                s = SyncCdp(t["webSocketDebuggerUrl"])
                try:
                    out["chatgpt"].append({"url": t.get("url"), "dom": s.evaluate(CG_JS)})
                finally:
                    s.close()
    for w in list_cursor_workbenches(9226):
        s = SyncCdp(w.ws_url)
        try:
            out["cursor"].append({"target": w.label(), "dom": s.evaluate(CU_JS)})
        finally:
            s.close()
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
