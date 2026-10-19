"""Foreground window snapshots — detect accidental focus steal."""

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


class FgGuard:
    def __init__(self) -> None:
        self.baseline = foreground()
        self.changed = False
        self.events: list[str] = []

    def check(self, step: str) -> bool:
        cur = foreground()
        if cur.hwnd != self.baseline.hwnd:
            self.changed = True
            self.events.append(
                f"{step}: {self.baseline.title!r} → {cur.title!r}"
            )
            return False
        return True
