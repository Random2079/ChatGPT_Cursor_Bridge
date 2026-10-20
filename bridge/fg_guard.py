"""Foreground window snapshots — detect focus steal *by Bridge*, not user Alt-Tab."""

from __future__ import annotations

from ctypes import byref, create_unicode_buffer, windll, wintypes
from dataclasses import dataclass
from datetime import datetime


@dataclass
class FgSnapshot:
    hwnd: int
    title: str
    pid: int = 0
    taken_at: str = ""


def _stamp() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _window_pid(hwnd: int) -> int:
    """Owning process id. Read-only; 0 if the window is gone."""
    if not hwnd:
        return 0
    try:
        pid = wintypes.DWORD(0)
        windll.user32.GetWindowThreadProcessId(int(hwnd), byref(pid))
        return int(pid.value)
    except (OSError, ValueError, OverflowError):
        return 0


def foreground() -> FgSnapshot:
    hwnd = int(windll.user32.GetForegroundWindow())
    title = ""
    if hwnd:
        n = windll.user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = create_unicode_buffer(n + 1)
            windll.user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
    return FgSnapshot(hwnd=hwnd, title=title, pid=_window_pid(hwnd), taken_at=_stamp())


def format_fg_probe(step: str, snap: FgSnapshot) -> str:
    """One diagnostic line: hwnd, pid, title, time. No window activation."""
    title = (snap.title or "").replace("\n", " ")[:120]
    return (
        f"{step}: hwnd={int(snap.hwnd)} pid={int(snap.pid)} "
        f"title={title!r} at={snap.taken_at}"
    )


# In-page calls Chromium/Electron can turn into OS window activation.
# Python paste_and_send does not call SetForegroundWindow; these still can.
JS_ACTIVATION_MARKERS = (
    ".focus(",
    ".click(",
    "execCommand(",
    "dispatchEvent(new MouseEvent",
    "Input.dispatchMouseEvent",
)

OS_FOREGROUND_APIS = (
    "SetForegroundWindow",
    "BringWindowToTop",
    "SetWindowPos",
    "ShowWindow",
    "keybd_event",
    "SendInput",
    "AttachThreadInput",
)


def js_activation_calls(script: str) -> list[str]:
    text = script or ""
    return [marker for marker in JS_ACTIVATION_MARKERS if marker in text]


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
        self.probes: list[str] = []
        self.last_post: FgSnapshot | None = None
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
        self.probes.append(format_fg_probe(step, pre))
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
        self.last_post = post
        self.probes.append(format_fg_probe(step, post))
        if pre is None:
            return True
        if not focus_stolen_during_action(pre, post):
            return True
        self.changed = True
        self.events.append(f"{step}: steal {pre.title!r} → {post.title!r}")
        return False


def fg_step_logs(guard: FgGuard, step: str) -> list[tuple[str, str, bool]]:
    """
    One engine FG callback.

    Each item is (status, detail, pause).
    Send boundaries always emit FG_DIAG (hwnd/pid/title/time).
    HWND change across the send still emits FG_STEAL and asks for PAUSE.
    Wait/poll mismatch stays FG_WARN and does not pause.
    """
    if is_send_begin_step(step):
        pre = guard.begin_action(step)
        return [("FG_DIAG", format_fg_probe(step, pre), False)]
    if is_send_end_step(step):
        stolen = not guard.end_action(step)
        post = guard.last_post or FgSnapshot(0, "")
        logs = [("FG_DIAG", format_fg_probe(step, post), False)]
        if stolen:
            logs.append(("FG_STEAL", guard.events[-1], True))
        return logs
    if not guard.check(step):
        return [("FG_WARN", guard.events[-1], False)]
    return []
