"""CDP helpers for background ChatGPT / Cursor automation."""

from bridge.cdp.client import SyncCdp, list_targets
from bridge.cdp.discover import ChatTarget, list_chatgpt_chats, list_cursor_workbenches

__all__ = [
    "SyncCdp",
    "list_targets",
    "ChatTarget",
    "list_chatgpt_chats",
    "list_cursor_workbenches",
]
