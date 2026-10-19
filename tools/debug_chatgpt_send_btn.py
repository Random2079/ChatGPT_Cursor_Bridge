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
  if (!el) return { err: 'no el' };
  el.focus();
  document.execCommand('selectAll', false, null);
  document.execCommand('insertText', false, 'smoke2 bridge please reply OK');
  await new Promise(r => setTimeout(r, 600));
  const buttons = [...document.querySelectorAll('button')].map(b => ({
    aria: b.getAttribute('aria-label'),
    testid: b.getAttribute('data-testid'),
    disabled: !!b.disabled,
    text: (b.innerText || '').trim().slice(0, 40),
    type: b.getAttribute('type'),
    cls: (b.className || '').toString().slice(0, 50)
  }));
  return {
    href: location.href,
    composerText: (el.innerText || '').slice(0, 100),
    buttons: buttons.slice(0, 50)
  };
})()
"""


def main() -> None:
    ws = list_chatgpt_home(9222)[0].ws_url
    s = SyncCdp(ws)
    try:
        print(json.dumps(s.evaluate(JS), ensure_ascii=False, indent=2))
    finally:
        s.close()


if __name__ == "__main__":
    main()
