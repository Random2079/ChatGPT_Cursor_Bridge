"""Discover bindable ChatGPT (/c/) and Cursor workbench targets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from bridge.cdp.client import SyncCdp, list_targets

# Read-only: titles + /c/ ids from the left history panel. Never opens a chat,
# never reads message bodies, never clicks Send.
_SIDEBAR_LIST_JS = r"""
(() => {
  const href = location.href || '';
  const hostOk = /chatgpt\.com|chat\.openai\.com/i.test(href);
  if (!hostOk) {
    return {ok:false, reason:'not_chatgpt_page', href: href.slice(0,160)};
  }
  const aside = document.querySelector('aside');
  const nav = document.querySelector('nav');
  const roots = [];
  if (aside) roots.push(aside);
  if (nav) roots.push(nav);
  if (!roots.length) {
    return {
      ok:false,
      reason:'sidebar_missing',
      href: href.slice(0,160),
      hint: 'Боковая панель ChatGPT не найдена (вход, узкое окно или другая страница).'
    };
  }
  const seen = new Set();
  const chats = [];
  for (const root of roots) {
    for (const a of root.querySelectorAll('a[href*="/c/"]')) {
      const raw = a.getAttribute('href') || '';
      const m = raw.match(/\/c\/([a-zA-Z0-9_-]+)/i);
      if (!m) continue;
      const id = m[1];
      if (seen.has(id)) continue;
      seen.add(id);
      const title = (a.getAttribute('aria-label') || a.innerText || a.textContent || '')
        .trim().replace(/\s+/g, ' ').slice(0, 120);
      if (!title) continue;
      chats.push({
        conversation_id: id,
        title,
        url: raw.startsWith('http') ? raw : ('https://chatgpt.com/c/' + id),
        source: 'sidebar'
      });
    }
  }
  return {
    ok: true,
    href: href.slice(0,160),
    asidePresent: !!aside,
    navPresent: !!nav,
    chats
  };
})()
"""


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


def _chatgpt_pages(port: int) -> list[dict]:
    pages = []
    for t in list_targets(port):
        if t.get("type") != "page":
            continue
        url = (t.get("url") or "").lower()
        if "chatgpt.com" not in url and "chat.openai.com" not in url:
            continue
        if "/uc/" in url:
            continue
        if not t.get("webSocketDebuggerUrl"):
            continue
        pages.append(t)
    # Prefer a loaded chat/home page; any chatgpt page can expose the sidebar.
    pages.sort(
        key=lambda t: (
            0 if "chatgpt.com" in (t.get("url") or "").lower() else 1,
            0 if "/c/" in (t.get("url") or "") else 1,
            t.get("url") or "",
        )
    )
    return pages


def discover_chatgpt_sidebar(port: int = 9222) -> dict[str, Any]:
    """List conversations from the ChatGPT sidebar without opening each chat.

    Success may return an empty ``chats`` list (sidebar readable, no /c/ links).
    Unreadable sidebar / CDP failures set ``ok=False`` with an explanatory
    ``error`` — callers must not treat that as “user has zero chats”.
    """
    try:
        pages = _chatgpt_pages(port)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "chrome_connected": False,
            "chats": [],
            "source": "sidebar",
            "error": f"Не удалось получить список вкладок Chrome: {type(exc).__name__}: {exc}",
        }
    if not pages:
        return {
            "ok": False,
            "chrome_connected": True,
            "chats": [],
            "source": "sidebar",
            "error": (
                "Chrome с CDP доступен, но нет открытой вкладки ChatGPT. "
                "Откройте chatgpt.com в Bridge Chrome и обновите список."
            ),
        }

    last_error = "Не удалось прочитать боковую панель."
    for page in pages:
        ws = page.get("webSocketDebuggerUrl")
        cdp = None
        try:
            cdp = SyncCdp(ws, enable_runtime=True)
            data = cdp.evaluate(_SIDEBAR_LIST_JS, await_promise=False, timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            last_error = (
                f"CDP-чтение вкладки не удалось ({type(exc).__name__}: {exc}). "
                "Содержимое чатов не открывалось."
            )
            continue
        finally:
            if cdp is not None:
                try:
                    cdp.close()
                except Exception:  # noqa: BLE001
                    pass

        if not isinstance(data, dict):
            last_error = "Боковая панель вернула некорректный ответ CDP."
            continue
        if not data.get("ok"):
            reason = str(data.get("reason") or "unknown")
            hint = str(data.get("hint") or "").strip()
            if reason == "sidebar_missing":
                last_error = hint or (
                    "Боковая панель ChatGPT не найдена. Проверьте вход и ширину окна Bridge Chrome."
                )
            elif reason == "not_chatgpt_page":
                last_error = "Активная вкладка не ChatGPT."
            else:
                last_error = hint or f"Не удалось прочитать список разговоров ({reason})."
            continue

        raw_chats = data.get("chats") if isinstance(data.get("chats"), list) else []
        chats: list[dict[str, Any]] = []
        for item in raw_chats:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("conversation_id") or "").strip()
            title = str(item.get("title") or "").strip() or "ChatGPT"
            if not cid:
                continue
            url = str(item.get("url") or "").strip() or f"https://chatgpt.com/c/{cid}"
            chats.append(
                {
                    "conversation_id": cid,
                    "title": title,
                    "url": url,
                    "source": "sidebar",
                    "target_id": page.get("id"),
                }
            )
        return {
            "ok": True,
            "chrome_connected": True,
            "chats": chats,
            "source": "sidebar",
            "page_url": (page.get("url") or "")[:160],
            "error": None,
            "empty_reason": (
                None
                if chats
                else (
                    "Боковая панель прочитана, но ссылок на разговоры (/c/…) нет. "
                    "История может быть свёрнута или пуста — это не сбой чтения."
                )
            ),
        }

    return {
        "ok": False,
        "chrome_connected": True,
        "chats": [],
        "source": "sidebar",
        "error": last_error,
    }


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
