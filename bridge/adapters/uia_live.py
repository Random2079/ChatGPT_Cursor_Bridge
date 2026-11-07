"""
Live adapters for ChatGPT (browser) and Cursor (Electron).

Feasibility notes (MVP honesty):
- ChatGPT in Chrome/Edge: reliable UIA needs the browser started with
  --force-renderer-accessibility. Without it, Copy / Stop controls are often
  invisible to UI Automation. Fallback: focus + Ctrl+V / Enter for send;
  for copy we try UIA "Copy" / "Copy response" buttons, then pause.
- Cursor chat is a webview inside Electron. UIA tree is partial. Same strategy:
  try named Copy/Stop buttons; never invent OCR.

Priority: stop on ambiguity rather than guess.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pyautogui
import pyperclip

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter, AgentRole, WindowRef
from bridge.clipboard_util import read_clipboard, wait_clipboard_change

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

# Name fragments for Copy / Stop controls (EN + RU where common).
COPY_NAME_HINTS = (
    "copy response",
    "copy message",
    "copy turn",
    "copy",
    "копировать ответ",
    "копировать",
)
STOP_NAME_HINTS = (
    "stop generating",
    "stop streaming",
    "stop",
    "отменить",
    "остановить",
)


@dataclass
class TopWindow:
    title: str
    handle: int


def list_top_windows(limit: int = 40) -> list[TopWindow]:
    """Visible top-level windows suitable for binding."""
    from pywinauto import Desktop

    out: list[TopWindow] = []
    try:
        desktop = Desktop(backend="uia")
        for w in desktop.windows():
            try:
                title = (w.window_text() or "").strip()
                if not title or title == "Program Manager":
                    continue
                if not w.is_visible():
                    continue
                handle = int(w.handle)
                out.append(TopWindow(title=title[:120], handle=handle))
            except Exception:
                continue
    except Exception:
        return []
    # Prefer unique titles; keep order
    seen: set[int] = set()
    unique: list[TopWindow] = []
    for item in out:
        if item.handle in seen:
            continue
        seen.add(item.handle)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def _window_by_handle(handle: int):
    from pywinauto import Desktop

    desktop = Desktop(backend="uia")
    for w in desktop.windows():
        try:
            if int(w.handle) == handle:
                return w
        except Exception:
            continue
    raise AdapterAmbiguity(f"window handle {handle} not found")


def _descendants_safe(wrapper, depth: int = 0, max_depth: int = 4):
    """Shallow walk — deep UIA walks on Electron/Chrome are slow and flaky."""
    if depth > max_depth:
        return
    try:
        children = wrapper.children()
    except Exception:
        return
    for child in children:
        yield child
        yield from _descendants_safe(child, depth + 1, max_depth)


def _norm(name: str) -> str:
    return " ".join((name or "").casefold().split())


def _name_matches(name: str, hints: tuple[str, ...]) -> bool:
    n = _norm(name)
    if not n:
        return False
    for hint in hints:
        if hint in n:
            return True
    return False


def _find_buttons(wrapper, hints: tuple[str, ...]) -> list:
    found = []
    for el in _descendants_safe(wrapper, max_depth=5):
        try:
            ctype = ""
            try:
                ctype = el.element_info.control_type or ""
            except Exception:
                pass
            if ctype and ctype not in ("Button", "Hyperlink", "MenuItem", "ListItem"):
                # Still check — some Copy controls report oddly
                if ctype not in ("Button", "Hyperlink"):
                    name = el.window_text() or ""
                    if not _name_matches(name, hints):
                        continue
            name = ""
            try:
                name = el.window_text() or ""
            except Exception:
                pass
            if not name:
                try:
                    name = getattr(el.element_info, "name", "") or ""
                except Exception:
                    name = ""
            if _name_matches(name, hints):
                found.append(el)
        except Exception:
            continue
    return found


class LiveHotkeyAdapter(AgentAdapter):
    """
    Bound HWND + keyboard/clipboard path with optional UIA Copy/Stop probes.
    """

    def __init__(
        self,
        ref: WindowRef,
        role: AgentRole,
        *,
        settle_seconds: float = 2.5,
        prefer_uia_copy: bool = True,
    ) -> None:
        if not ref.handle:
            raise ValueError("Live adapter needs a window handle")
        self.ref = ref
        self.role = role
        self.name = ref.title or role.name
        self.settle_seconds = settle_seconds
        self.prefer_uia_copy = prefer_uia_copy
        self._last_copied = ""

    def describe(self) -> str:
        return f"live:{self.name} hwnd={self.ref.handle}"

    def focus(self) -> None:
        try:
            w = _window_by_handle(int(self.ref.handle))
            w.set_focus()
            time.sleep(0.25)
        except AdapterAmbiguity:
            raise
        except Exception as exc:
            raise AdapterAmbiguity(f"{self.name}: cannot focus ({exc})") from exc

    def _root(self):
        return _window_by_handle(int(self.ref.handle))

    def is_generating(self) -> bool:
        """
        Best-effort: if a Stop-generating control is visible → still streaming.
        If we cannot see Stop at all, return False and rely on settle + marker.
        """
        try:
            root = self._root()
            stops = _find_buttons(root, STOP_NAME_HINTS)
            # Filter overly generic "Stop" matches by requiring generate-ish names
            # when possible; still treat any Stop* as busy if only one.
            busyish = []
            for el in stops:
                try:
                    name = _norm(el.window_text() or getattr(el.element_info, "name", "") or "")
                except Exception:
                    name = ""
                if any(h in name for h in ("generat", "stream", "ответ", "генерац")):
                    busyish.append(el)
                elif name in ("stop", "остановить", "отменить"):
                    busyish.append(el)
            return bool(busyish)
        except Exception:
            # Ambiguous tree → do not claim generating; caller uses settle timer.
            return False

    def copy_last_response(self) -> str:
        if self.is_generating():
            raise AdapterAmbiguity(f"{self.name}: still generating (Stop control visible)")

        self.focus()
        before = read_clipboard()
        clicked = False

        if self.prefer_uia_copy:
            try:
                root = self._root()
                copies = _find_buttons(root, COPY_NAME_HINTS)
                # Prefer longer / more specific names
                copies.sort(
                    key=lambda el: len(
                        _norm(el.window_text() or getattr(el.element_info, "name", "") or "")
                    ),
                    reverse=True,
                )
                for el in copies[:5]:
                    try:
                        el.click_input()
                        clicked = True
                        break
                    except Exception:
                        continue
            except Exception:
                clicked = False

        if not clicked:
            raise AdapterAmbiguity(
                f"{self.name}: Copy button not found via UI Automation. "
                "Start Chrome/Edge with --force-renderer-accessibility, "
                "or confirm the chat exposes a Copy control. Bridge paused."
            )

        changed = wait_clipboard_change(before, timeout=3.0)
        if changed is None:
            # Clipboard may already equal new text
            current = read_clipboard()
            if current and current != self._last_copied:
                text = current
            else:
                raise AdapterAmbiguity(
                    f"{self.name}: Copy clicked but clipboard did not change"
                )
        else:
            text = changed

        text = (text or "").strip()
        if not text:
            raise AdapterAmbiguity(f"{self.name}: empty clipboard after Copy")
        self._last_copied = text
        return text

    def paste_and_send(self, text: str) -> None:
        from bridge import host_send_gate
        host_send_gate.assert_granted_submit(text)
        if self.is_generating():
            raise AdapterAmbiguity(f"{self.name}: still generating — refuse paste")

        self.focus()
        time.sleep(0.15)
        previous = read_clipboard()
        try:
            pyperclip.copy(text)
            time.sleep(0.05)
            # Clear composer focus path: Ctrl+V then Enter
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.2)
            pyautogui.press("enter")
            time.sleep(self.settle_seconds * 0.3)
        finally:
            # Restore previous clipboard to reduce leaking bridge payloads
            try:
                pyperclip.copy(previous)
            except Exception:
                pass

    def wait_until_idle(self, timeout: float, poll: float = 0.8) -> None:
        deadline = time.monotonic() + timeout
        saw_busy = False
        while time.monotonic() < deadline:
            busy = self.is_generating()
            if busy:
                saw_busy = True
            elif saw_busy:
                # Was busy, now idle
                time.sleep(self.settle_seconds)
                return
            else:
                # Never saw Stop — wait settle then accept (weak signal)
                time.sleep(self.settle_seconds)
                if not self.is_generating():
                    return
            time.sleep(poll)
        raise AdapterAmbiguity(f"{self.name}: generate timeout / still busy")
