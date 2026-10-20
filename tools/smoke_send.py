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
from bridge.durable_submit import durable_paste_and_send, find_progress_blocker, live_send_journal
from bridge.fg_guard import FgGuard
from tools.run_live_test import open_fresh_chatgpt_home_ws


def main() -> None:
    blocked = find_progress_blocker()
    if blocked:
        print("SEND_BLOCKED:", blocked, file=sys.stderr)
        raise SystemExit(2)

    fg = FgGuard()
    journal = live_send_journal()
    print("FG", fg.baseline.title)
    ws = open_fresh_chatgpt_home_ws()
    home = ChatTarget(9222, "home", "home", "https://chatgpt.com/", ws, "chatgpt_home")
    cg = ChatGPTCdpAdapter(home, require_conversation=False)
    try:
        out = durable_paste_and_send(
            cg,
            "BRIDGE_SMOKE_CHATGPT say hi in 3 words only",
            action="smoke.chatgpt",
            journal=journal,
            fg_guard=fg,
            fg_step="smoke_chatgpt",
        )
        if out.blocked or out.uncertain:
            print("ChatGPT send blocked:", out.message, file=sys.stderr)
            raise SystemExit(2)
        print("ChatGPT send OK")
        time.sleep(3)
        print(
            "chats",
            [
                (c.title, c.url)
                for c in __import__(
                    "bridge.cdp.discover", fromlist=["list_chatgpt_chats"]
                ).list_chatgpt_chats(9222)
            ][:5],
        )
    finally:
        cg.close()
    fg.check("after_chatgpt")

    blocked = find_progress_blocker(journal)
    if blocked:
        print("SEND_BLOCKED:", blocked, file=sys.stderr)
        raise SystemExit(2)
    wb = list_cursor_workbenches(9226)[0]
    cu = CursorCdpAdapter(wb)
    try:
        cu.open_new_agent()
        time.sleep(1)
        out = durable_paste_and_send(
            cu,
            "BRIDGE_SMOKE_CURSOR reply BRIDGE_READY only",
            action="smoke.cursor",
            journal=journal,
            fg_guard=fg,
            fg_step="smoke_cursor",
        )
        if out.blocked or out.uncertain:
            print("Cursor send blocked:", out.message, file=sys.stderr)
            raise SystemExit(2)
        print("Cursor send OK")
    except Exception as exc:
        print("Cursor send FAIL", exc)
    finally:
        cu.close()
    fg.check("after_cursor")
    print("fg_changed", fg.changed, fg.events)


if __name__ == "__main__":
    main()
