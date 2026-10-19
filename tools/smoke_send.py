"""Smoke: send one TEST line to ChatGPT home + Cursor Prompt. No bridge."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.cdp_cursor import CursorCdpAdapter
from bridge.cdp.discover import ChatTarget, list_chatgpt_home, list_cursor_workbenches
from bridge.fg_guard import FgGuard
from tools.run_live_test import open_fresh_chatgpt_home_ws


def main() -> None:
    fg = FgGuard()
    print("FG", fg.baseline.title)
    ws = open_fresh_chatgpt_home_ws()
    home = ChatTarget(9222, "home", "home", "https://chatgpt.com/", ws, "chatgpt_home")
    cg = ChatGPTCdpAdapter(home, require_conversation=False)
    try:
        cg.paste_and_send("BRIDGE_SMOKE_CHATGPT say hi in 3 words only")
        print("ChatGPT send OK")
        time.sleep(3)
        print("chats", [(c.title, c.url) for c in __import__('bridge.cdp.discover', fromlist=['list_chatgpt_chats']).list_chatgpt_chats(9222)][:5])
    finally:
        cg.close()
    fg.check("after_chatgpt")

    wb = list_cursor_workbenches(9226)[0]
    cu = CursorCdpAdapter(wb)
    try:
        cu.open_new_agent()
        time.sleep(1)
        cu.paste_and_send("BRIDGE_SMOKE_CURSOR reply BRIDGE_READY only")
        print("Cursor send OK")
    except Exception as exc:
        print("Cursor send FAIL", exc)
    finally:
        cu.close()
    fg.check("after_cursor")
    print("fg_changed", fg.changed, fg.events)


if __name__ == "__main__":
    main()
