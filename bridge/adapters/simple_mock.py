"""Headless mock adapters (no tkinter) for automated bridge tests."""

from __future__ import annotations

import threading
import time

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter, AgentRole
from bridge.markers import SEND_MARKER, STOP_MARKER


class SimpleMockAgent(AgentAdapter):
    def __init__(
        self,
        name: str,
        role: AgentRole,
        script: list[str],
        *,
        seed: str | None = None,
        delay: float = 0.15,
    ) -> None:
        self.name = name
        self.role = role
        self.script = list(script)
        self.delay = delay
        self._i = 0
        self._generating = False
        self._last = (seed or "").strip()
        self._lock = threading.Lock()

    def focus(self) -> None:
        return

    def describe(self) -> str:
        return f"simple-mock:{self.name}"

    def is_generating(self) -> bool:
        return self._generating

    def idle_evidence(self) -> dict:
        last = self._last or ""
        return {
            "busy": self._generating,
            "busy_reason": "mock_generating" if self._generating else "",
            "visible_stop_count": 1 if self._generating else 0,
            "response_len": len(last),
            "has_prompt": True,
            "last_preview": last[:120],
        }

    def copy_last_response(self) -> str:
        with self._lock:
            if self._generating:
                raise AdapterAmbiguity(f"{self.name}: generating")
            if not self._last:
                raise AdapterAmbiguity(f"{self.name}: empty")
            return self._last

    def paste_and_send(self, text: str) -> None:
        with self._lock:
            if self._generating:
                raise AdapterAmbiguity(f"{self.name}: busy")
            if self._i >= len(self.script):
                # stay silent — missing marker / idle case
                return
            reply = self.script[self._i]
            self._i += 1

        def worker() -> None:
            self._generating = True
            time.sleep(self.delay)
            with self._lock:
                self._last = reply
                self._generating = False

        threading.Thread(target=worker, daemon=True).start()


def demo_pair_limit3() -> tuple[SimpleMockAgent, SimpleMockAgent]:
    """A starts; 3 relays then STOP on A's second reply after B's second — actually max 3 relays."""
    a = SimpleMockAgent(
        "MockA",
        AgentRole.MOCK_A,
        script=[
            f"A-reply-1 ping {SEND_MARKER}",
            f"A-reply-2 done {STOP_MARKER}",
        ],
        seed=f"A-seed hello {SEND_MARKER}",
    )
    b = SimpleMockAgent(
        "MockB",
        AgentRole.MOCK_B,
        script=[
            f"B-reply-1 pong {SEND_MARKER}",
            f"B-reply-2 pong2 {SEND_MARKER}",
        ],
    )
    return a, b
