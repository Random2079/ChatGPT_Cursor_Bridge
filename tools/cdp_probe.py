"""
One-shot CDP probe: ChatGPT (9222) + Cursor (9226).
No OS focus steal by design: Runtime.evaluate / JS click only.
Measures foreground HWND before/after each action.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.request
from ctypes import windll
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROBE_TAG = "[[BRIDGE_PROBE]]"
CHROME_PORT = 9222
CURSOR_PORT = 9226


def foreground_hwnd() -> int:
    return int(windll.user32.GetForegroundWindow())


def hwnd_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    buf = (256 * "\0")
    # GetWindowTextW
    length = windll.user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    from ctypes import create_unicode_buffer

    b = create_unicode_buffer(length + 1)
    windll.user32.GetWindowTextW(hwnd, b, length + 1)
    return b.value


def list_targets(port: int) -> list[dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
        return json.load(r)


def find_chatgpt_page(targets: list[dict]) -> dict | None:
    for t in targets:
        url = (t.get("url") or "").lower()
        if t.get("type") == "page" and (
            "chatgpt.com" in url or "chat.openai.com" in url
        ):
            return t
    return None


def summarize_targets(targets: list[dict], limit: int = 30) -> list[str]:
    lines = []
    for t in targets[:limit]:
        lines.append(
            f"{t.get('type')!s:10} | {(t.get('title') or '')[:50]!r} | {(t.get('url') or '')[:100]}"
        )
    if len(targets) > limit:
        lines.append(f"... +{len(targets) - limit} more")
    return lines


class CdpSession:
    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.ws = None
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}

    async def connect(self) -> None:
        import websockets

        self.ws = await websockets.connect(self.ws_url, max_size=16 * 1024 * 1024)

        async def reader() -> None:
            assert self.ws is not None
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg and msg["id"] in self._pending:
                    self._pending[msg["id"]].set_result(msg)

        self._reader = asyncio.create_task(reader())

    async def close(self) -> None:
        if self._reader:
            self._reader.cancel()
        if self.ws:
            await self.ws.close()

    async def call(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        assert self.ws is not None
        self._id += 1
        msg_id = self._id
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[msg_id] = fut
        payload = {"id": msg_id, "method": method, "params": params or {}}
        await self.ws.send(json.dumps(payload))
        try:
            resp = await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(msg_id, None)
        if "error" in resp:
            raise RuntimeError(f"{method}: {resp['error']}")
        return resp.get("result") or {}

    async def evaluate(self, expression: str, await_promise: bool = True) -> object:
        result = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(str(result["exceptionDetails"]))
        return (result.get("result") or {}).get("value")


def measure(label: str, before: int) -> dict:
    after = foreground_hwnd()
    return {
        "step": label,
        "before": before,
        "after": after,
        "changed": before != after,
        "before_title": hwnd_title(before),
        "after_title": hwnd_title(after),
    }


async def open_chatgpt_background() -> dict | None:
    """Open chatgpt.com as a background tab via browser CDP (no OS focus APIs)."""
    ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CHROME_PORT}/json/version", timeout=5))
    browser_ws = ver["webSocketDebuggerUrl"]
    session = CdpSession(browser_ws)
    await session.connect()
    try:
        result = await session.call(
            "Target.createTarget",
            {"url": "https://chatgpt.com/", "background": True},
        )
        target_id = result.get("targetId")
        await asyncio.sleep(4)
        targets = list_targets(CHROME_PORT)
        for t in targets:
            if t.get("id") == target_id or (
                t.get("type") == "page"
                and "chatgpt.com" in (t.get("url") or "").lower()
            ):
                return t
        return find_chatgpt_page(targets)
    finally:
        await session.close()


async def probe_chatgpt() -> dict:
    out: dict = {"side": "chatgpt", "port": CHROME_PORT, "ok": False}
    targets = list_targets(CHROME_PORT)
    out["target_count"] = len(targets)
    out["targets_sample"] = summarize_targets(targets, 15)
    page = find_chatgpt_page(targets)
    if not page:
        fg_open = foreground_hwnd()
        try:
            page = await open_chatgpt_background()
            out["opened_background_tab"] = bool(page)
            out["focus_after_open"] = measure("chatgpt_open_tab", fg_open)
        except Exception as exc:  # noqa: BLE001
            out["opened_background_tab"] = False
            out["open_error"] = str(exc)
        if not page:
            out["blocker"] = (
                "No chatgpt.com page on 9222 after background Target.createTarget. "
                "Open ChatGPT manually in THIS debug Chrome."
            )
            return out
        if out.get("focus_after_open", {}).get("changed"):
            out["blocker"] = "Foreground changed while opening ChatGPT background tab"
            return out

    out["page"] = {"title": page.get("title"), "url": page.get("url"), "id": page.get("id")}
    fg0 = foreground_hwnd()
    session = CdpSession(page["webSocketDebuggerUrl"])
    await session.connect()
    try:
        await session.call("Runtime.enable")
        # Read last assistant-ish text without focus steal
        read_js = r"""
(() => {
  const nodes = [
    ...document.querySelectorAll('[data-message-author-role="assistant"]'),
    ...document.querySelectorAll('[data-turn="assistant"]'),
    ...document.querySelectorAll('article')
  ];
  const last = nodes[nodes.length - 1];
  const text = last ? (last.innerText || '').trim() : '';
  const input = document.querySelector('#prompt-textarea, [contenteditable="true"]');
  const send = document.querySelector('button[data-testid="send-button"], button[aria-label*="Send"], button[aria-label*="Отправить"]');
  return {
    lastLen: text.length,
    lastPreview: text.slice(0, 240),
    hasInput: !!input,
    hasSend: !!send,
    title: document.title,
    href: location.href
  };
})()
"""
        info = await session.evaluate(read_js)
        out["read"] = info
        out["focus_after_read"] = measure("chatgpt_read", fg0)

        fg1 = foreground_hwnd()
        # Fill composer via DOM only (no Input.dispatch*, no mouse)
        send_js = f"""
(async () => {{
  const marker = {json.dumps(PROBE_TAG + " chatgpt " + str(int(time.time())))};
  const el = document.querySelector('#prompt-textarea')
    || document.querySelector('div[contenteditable="true"]#prompt-textarea')
    || document.querySelector('[contenteditable="true"]');
  if (!el) return {{ ok: false, reason: 'no input' }};
  el.focus();
  if (el.tagName === 'TEXTAREA') {{
    el.value = marker;
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  }} else {{
    el.textContent = '';
    el.dispatchEvent(new InputEvent('input', {{ bubbles: true, inputType: 'deleteContentBackward' }}));
    el.textContent = marker;
    el.dispatchEvent(new InputEvent('input', {{ bubbles: true, data: marker, inputType: 'insertText' }}));
  }}
  await new Promise(r => setTimeout(r, 200));
  const btn = document.querySelector('button[data-testid="send-button"]')
    || document.querySelector('button[aria-label*="Send"]')
    || document.querySelector('button[aria-label*="Отправить"]');
  if (btn && !btn.disabled) {{
    btn.click();
    return {{ ok: true, method: 'button.click', marker }};
  }}
  // fallback: form requestSubmit if present
  const form = el.closest('form');
  if (form && form.requestSubmit) {{
    form.requestSubmit();
    return {{ ok: true, method: 'form.requestSubmit', marker }};
  }}
  return {{ ok: false, reason: 'no send control', marker, hasBtn: !!btn }};
}})()
"""
        sent = await session.evaluate(send_js)
        out["send"] = sent
        out["focus_after_send"] = measure("chatgpt_send", fg1)
        out["ok"] = bool((sent or {}).get("ok")) and not out["focus_after_read"]["changed"] and not out["focus_after_send"]["changed"]
        if out["focus_after_read"]["changed"] or out["focus_after_send"]["changed"]:
            out["blocker"] = "Foreground window changed during ChatGPT CDP action"
        elif not (sent or {}).get("ok"):
            out["blocker"] = f"ChatGPT send failed: {sent}"
    finally:
        await session.close()
    return out


CURSOR_DISCOVER_JS = r"""
(() => {
  const all = [...document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]')];
  const inputs = all.slice(0, 20).map((el, i) => ({
    i,
    tag: el.tagName,
    role: el.getAttribute('role'),
    aria: el.getAttribute('aria-label'),
    placeholder: el.getAttribute('placeholder'),
    cls: (el.className || '').toString().slice(0, 80),
    visible: !!(el.offsetWidth || el.offsetHeight)
  }));
  const text = (document.body && document.body.innerText || '').slice(0, 500);
  return {
    href: location.href,
    title: document.title,
    inputCount: all.length,
    inputs,
    bodyPreview: text
  };
})()
"""


async def probe_cursor() -> dict:
    out: dict = {"side": "cursor", "port": CURSOR_PORT, "ok": False}
    targets = list_targets(CURSOR_PORT)
    out["target_count"] = len(targets)

    # Prefer workbench / empty url pages with large DOM
    candidates = []
    for t in targets:
        typ = t.get("type")
        url = t.get("url") or ""
        title = t.get("title") or ""
        if typ not in ("page", "webview"):
            continue
        score = 0
        low = (url + " " + title).lower()
        if "workbench" in low or url.startswith("vscode-file://") or "cursor" in low:
            score += 5
        if "chat" in low or "composer" in low or "agent" in low:
            score += 8
        if typ == "page":
            score += 1
        if url.startswith("devtools://") or url.startswith("chrome-extension://"):
            score -= 10
        candidates.append((score, t))
    candidates.sort(key=lambda x: x[0], reverse=True)
    out["targets_sample"] = summarize_targets(
        [t for _, t in candidates[:20]], 20
    )

    fg0 = foreground_hwnd()
    best = None
    best_info = None
    tried = []

    for score, t in candidates[:12]:
        if score < 0:
            continue
        ws = t.get("webSocketDebuggerUrl")
        if not ws:
            continue
        session = CdpSession(ws)
        try:
            await session.connect()
            await session.call("Runtime.enable")
            info = await session.evaluate(CURSOR_DISCOVER_JS)
            tried.append(
                {
                    "score": score,
                    "title": t.get("title"),
                    "url": (t.get("url") or "")[:120],
                    "inputCount": (info or {}).get("inputCount"),
                    "inputs": (info or {}).get("inputs"),
                }
            )
            if info and (info.get("inputCount") or 0) > 0:
                best = (t, session, info)
                best_info = info
                break
            await session.close()
        except Exception as exc:  # noqa: BLE001
            tried.append({"title": t.get("title"), "error": str(exc)})
            try:
                await session.close()
            except Exception:
                pass

    out["tried"] = tried
    out["focus_after_discover"] = measure("cursor_discover", fg0)

    if not best:
        out["blocker"] = (
            "No Cursor target with textarea/contenteditable found via CDP. "
            "Open an Agent/Chat panel and keep it visible (window can stay unfocused)."
        )
        return out

    page, session, info = best
    out["page"] = {"title": page.get("title"), "url": page.get("url"), "id": page.get("id")}
    out["read_discover"] = {
        "inputCount": info.get("inputCount"),
        "bodyPreview": (info.get("bodyPreview") or "")[:240],
        "inputs": info.get("inputs"),
    }

    # Read last sizable text blocks as proxy for "response"
    read_js = r"""
(() => {
  const blocks = [...document.querySelectorAll('[class*="message"], [class*="chat"], [data-message], markdown-block, .composer-messages-container, [class*="markdown"]')];
  const texts = blocks.map(b => (b.innerText || '').trim()).filter(t => t.length > 40);
  const last = texts[texts.length - 1] || (document.body.innerText || '').trim().slice(-500);
  return { blockCount: blocks.length, textCount: texts.length, lastPreview: (last || '').slice(0, 300), lastLen: (last || '').length };
})()
"""
    fg1 = foreground_hwnd()
    try:
        out["read"] = await session.evaluate(read_js)
        out["focus_after_read"] = measure("cursor_read", fg1)

        fg2 = foreground_hwnd()
        send_js = f"""
(async () => {{
  const marker = {json.dumps(PROBE_TAG + " cursor " + str(int(time.time())))};
  const candidates = [...document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]')];
  const el = candidates.reverse().find(e => e.offsetWidth || e.offsetHeight) || candidates[candidates.length - 1];
  if (!el) return {{ ok: false, reason: 'no input' }};
  el.focus();
  if (el.tagName === 'TEXTAREA') {{
    const proto = window.HTMLTextAreaElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, marker); else el.value = marker;
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  }} else {{
    document.execCommand('selectAll', false, null);
    const okIns = document.execCommand('insertText', false, marker);
    if (!okIns) {{
      el.textContent = marker;
      el.dispatchEvent(new InputEvent('input', {{ bubbles: true, data: marker, inputType: 'insertText' }}));
    }}
  }}
  await new Promise(r => setTimeout(r, 250));
  const buttons = [...document.querySelectorAll('button')];
  const sendBtn = buttons.find(b => {{
    const al = (b.getAttribute('aria-label') || '').toLowerCase();
    const tx = (b.innerText || '').toLowerCase();
    return al.includes('send') || al.includes('submit') || tx === 'send'
      || al.includes('отправить') || al.includes('send message');
  }});
  if (sendBtn && !sendBtn.disabled) {{
    sendBtn.click();
    return {{ ok: true, method: 'button.click', marker, aria: sendBtn.getAttribute('aria-label') }};
  }}
  el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }}));
  el.dispatchEvent(new KeyboardEvent('keyup', {{ key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }}));
  return {{
    ok: false,
    reason: 'send button not found; synthesized Enter dispatched (may be noop)',
    marker,
    buttonCount: buttons.length,
    sampleArias: buttons.slice(0, 15).map(b => b.getAttribute('aria-label'))
  }};
}})()
"""
        sent = await session.evaluate(send_js)
        out["send"] = sent
        out["focus_after_send"] = measure("cursor_send", fg2)
        focus_ok = (
            not out["focus_after_discover"]["changed"]
            and not out["focus_after_read"]["changed"]
            and not out["focus_after_send"]["changed"]
        )
        out["ok"] = bool((sent or {}).get("ok")) and focus_ok
        if not focus_ok:
            out["blocker"] = "Foreground window changed during Cursor CDP action"
        elif not (sent or {}).get("ok"):
            out["blocker"] = f"Cursor send incomplete: {sent}"
    finally:
        await session.close()
    return out


async def main() -> None:
    report = {
        "fg_initial": {"hwnd": foreground_hwnd(), "title": hwnd_title(foreground_hwnd())},
        "chatgpt": None,
        "cursor": None,
    }
    report["chatgpt"] = await probe_chatgpt()
    report["cursor"] = await probe_cursor()
    report["fg_final"] = {"hwnd": foreground_hwnd(), "title": hwnd_title(foreground_hwnd())}
    report["fg_unchanged_overall"] = report["fg_initial"]["hwnd"] == report["fg_final"]["hwnd"]

    out_path = ROOT / "tools" / "cdp_probe_result.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
