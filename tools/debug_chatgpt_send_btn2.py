import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.cdp.client import SyncCdp
from bridge.cdp.discover import list_chatgpt_home

JS = r"""
(async () => {
  const el = [...document.querySelectorAll('[contenteditable="true"][role="textbox"]')]
    .find(e => e.offsetWidth || e.offsetHeight);
  el.focus();
  document.execCommand('selectAll', false, null);
  document.execCommand('insertText', false, 'smoke3 please reply with word OK only');
  await new Promise(r => setTimeout(r, 700));

  const near = [];
  let root = el;
  for (let i = 0; i < 8 && root; i++) {
    const clickables = [...root.querySelectorAll('button, [role="button"], a')].map(b => ({
      depth: i,
      tag: b.tagName,
      role: b.getAttribute('role'),
      aria: b.getAttribute('aria-label'),
      testid: b.getAttribute('data-testid'),
      disabled: b.getAttribute('aria-disabled') || b.disabled,
      text: (b.innerText || '').trim().slice(0, 40),
      cls: (b.className || '').toString().slice(0, 60)
    }));
    near.push(...clickables);
    root = root.parentElement;
  }

  // Also any element with send-ish attrs anywhere
  const sendish = [...document.querySelectorAll('[data-testid*="send" i], [aria-label*="send" i], [aria-label*="Отправ" i], [aria-label*="отправ" i]')].map(b => ({
    tag: b.tagName,
    aria: b.getAttribute('aria-label'),
    testid: b.getAttribute('data-testid'),
    cls: (b.className || '').toString().slice(0, 60)
  }));

  return {
    href: location.href,
    composer: (el.innerText || '').slice(0, 80),
    nearUnique: near.filter((v,i,a) => a.findIndex(x => x.aria===v.aria && x.testid===v.testid && x.text===v.text)===i).slice(0, 40),
    sendish
  };
})()
"""


def main() -> None:
    s = SyncCdp(list_chatgpt_home(9222)[0].ws_url)
    try:
        print(json.dumps(s.evaluate(JS), ensure_ascii=False, indent=2))
    finally:
        s.close()


if __name__ == "__main__":
    main()
