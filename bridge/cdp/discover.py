"""Discover bindable ChatGPT (/c/) and Cursor workbench targets."""

from __future__ import annotations

from dataclasses import dataclass

from bridge.cdp.client import list_targets


@dataclass
class ChatTarget:
    port: int
    target_id: str
    title: str
    url: str
    ws_url: str
    kind: str  # chatgpt | cursor

    def label(self) -> str:
        return f"{self.title[:60]}  [{self.kind}]"


def list_chatgpt_chats(port: int = 9222) -> list[ChatTarget]:
    """Only real conversation tabs (/c/...). Ignore /uc/ guest/promo."""
    out: list[ChatTarget] = []
    for t in list_targets(port):
        if t.get("type") != "page":
            continue
        url = t.get("url") or ""
        low = url.lower()
        if "chatgpt.com" not in low and "chat.openai.com" not in low:
            continue
        if "/uc/" in low:
            continue
        if "/c/" not in low:
            # home without conversation — skip for binding replies
            continue
        ws = t.get("webSocketDebuggerUrl")
        if not ws:
            continue
        out.append(
            ChatTarget(
                port=port,
                target_id=t["id"],
                title=(t.get("title") or "ChatGPT").strip(),
                url=url,
                ws_url=ws,
                kind="chatgpt",
            )
        )
    return out


def list_chatgpt_home(port: int = 9222) -> list[ChatTarget]:
    """Logged-in home pages (for opening a new test chat)."""
    out: list[ChatTarget] = []
    for t in list_targets(port):
        if t.get("type") != "page":
            continue
        url = t.get("url") or ""
        low = url.lower()
        if "chatgpt.com" not in low and "chat.openai.com" not in low:
            continue
        if "/uc/" in low or "/c/" in low:
            continue
        ws = t.get("webSocketDebuggerUrl")
        if not ws:
            continue
        out.append(
            ChatTarget(
                port=port,
                target_id=t["id"],
                title=(t.get("title") or "ChatGPT home").strip(),
                url=url,
                ws_url=ws,
                kind="chatgpt_home",
            )
        )
    return out


def list_cursor_workbenches(port: int = 9226) -> list[ChatTarget]:
    out: list[ChatTarget] = []
    for t in list_targets(port):
        if t.get("type") not in ("page", "webview"):
            continue
        url = t.get("url") or ""
        title = (t.get("title") or "").strip()
        if "workbench" not in url and "Cursor" not in title and "cursor" not in title.lower():
            continue
        if url.startswith("devtools://") or url.startswith("chrome-extension://"):
            continue
        ws = t.get("webSocketDebuggerUrl")
        if not ws:
            continue
        out.append(
            ChatTarget(
                port=port,
                target_id=t["id"],
                title=title or "Cursor",
                url=url,
                ws_url=ws,
                kind="cursor",
            )
        )
    # Prefer Agents / workbench pages
    out.sort(key=lambda x: (("agent" not in x.title.lower()), x.title))
    return out
