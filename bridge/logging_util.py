"""Simple session log sink for UI and file."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable


LogCallback = Callable[[str], None]


@dataclass
class BridgeLogger:
    on_line: LogCallback | None = None
    lines: list[str] | None = None

    def __post_init__(self) -> None:
        if self.lines is None:
            self.lines = []

    def log(self, direction: str, status: str, detail: str = "") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        parts = [ts, direction, status]
        if detail:
            parts.append(detail)
        line = " | ".join(parts)
        assert self.lines is not None
        self.lines.append(line)
        if self.on_line:
            self.on_line(line)
