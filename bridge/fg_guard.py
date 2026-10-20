"""Foreground window snapshots — detect focus steal *by Bridge*, not user Alt-Tab."""

from __future__ import annotations

from ctypes import create_unicode_buffer, windll
from dataclasses import dataclass


@dataclass
class FgSnapshot:
    hwnd: int
    title: str


def foreground() -> FgSnapshot:
    hwnd = int(windll.user32.GetForegroundWindow())
    title = ""
    if hwnd:
        n = windll.user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = create_unicode_buffer(n + 1)
            windll.user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
    return FgSnapshot(hwnd=hwnd, title=title)


def is_send_begin_step(step: str) -> bool:
    return (step or "").lower().startswith("before_send")


def is_send_end_step(step: str) -> bool:
    return (step or "").lower().startswith("after_send")


def focus_stolen_during_action(pre: FgSnapshot, post: FgSnapshot) -> bool:
    """True only if hwnd changed across our action (pre → post)."""
    return int(pre.hwnd) != int(post.hwnd)


class FgGuard:
    """
    Session baseline is informational (FG_WARN on wait).

    Steal detection: snapshot immediately before paste/send, compare after.
    User already on anime/game before send, still there after → OK.
    Bridge CDP raises Chrome/Cursor during send → hwnd change → FG_STEAL.
    """

    def __init__(self) -> None:
        self.baseline = foreground()
        self.changed = False
        self.events: list[str] = []
        self._action_pre: FgSnapshot | None = None

    def check(self, step: str) -> bool:
        """
        Legacy baseline check. Does NOT mean pause — callers decide.
        Returns False if current FG differs from session baseline.
        """
        cur = foreground()
        if cur.hwnd != self.baseline.hwnd:
            self.changed = True
            self.events.append(f"{step}: {self.baseline.title!r} → {cur.title!r}")
            return False
        return True

    def begin_action(self, step: str) -> FgSnapshot:
        """Call immediately before Bridge input action (paste/send)."""
        pre = foreground()
        self._action_pre = pre
        return pre

    def end_action(self, step: str) -> bool:
        """
        Call immediately after Bridge input action.
        Returns True if FG hwnd unchanged (no steal).
        Returns False if Bridge (or concurrent switch) changed FG during the action.
        """
        pre = self._action_pre
        self._action_pre = None
        post = foreground()
        if pre is None:
            return True
        if not focus_stolen_during_action(pre, post):
            return True
        self.changed = True
        self.events.append(f"{step}: steal {pre.title!r} → {post.title!r}")
        return False
