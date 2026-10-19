"""Bridge relay engine — direction, markers, dedup, max relays, pause-on-doubt."""

from __future__ import annotations

import threading
import time
from enum import Enum, auto
from typing import Callable

from bridge.adapters.base import AdapterAmbiguity, AgentAdapter
from bridge.logging_util import BridgeLogger
from bridge.markers import parse_response
from bridge.safety import DedupStore, SafetyConfig


class BridgeState(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()
    STOPPED = auto()


Direction = str  # "chatgpt_to_cursor" | "cursor_to_chatgpt" | "a_to_b" | "b_to_a"


class BridgeEngine:
    def __init__(
        self,
        source: AgentAdapter,
        target: AgentAdapter,
        *,
        safety: SafetyConfig | None = None,
        logger: BridgeLogger | None = None,
        on_state: Callable[[BridgeState], None] | None = None,
    ) -> None:
        self.source = source
        self.target = target
        self.safety = safety or SafetyConfig()
        self.logger = logger or BridgeLogger()
        self.on_state = on_state
        self.dedup = DedupStore()
        self.state = BridgeState.IDLE
        self.relays = 0
        self._thread: threading.Thread | None = None
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._pause.set()  # not paused

    def _set_state(self, state: BridgeState) -> None:
        self.state = state
        if self.on_state:
            self.on_state(state)

    def start(self, *, bootstrap_from_source: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.dedup.clear()
        self.relays = 0
        self._stop.clear()
        self._pause.set()
        self._set_state(BridgeState.RUNNING)
        self.logger.log("SYS", "START", f"{self.source.name} → {self.target.name}")
        self._thread = threading.Thread(
            target=self._run,
            kwargs={"bootstrap_from_source": bootstrap_from_source},
            daemon=True,
        )
        self._thread.start()

    def pause(self) -> None:
        self._pause.clear()
        self._set_state(BridgeState.PAUSED)
        self.logger.log("SYS", "PAUSE", "")

    def resume(self) -> None:
        if self.state == BridgeState.PAUSED:
            self._pause.set()
            self._set_state(BridgeState.RUNNING)
            self.logger.log("SYS", "RESUME", "")

    def stop(self, reason: str = "manual") -> None:
        self._stop.set()
        self._pause.set()
        self._set_state(BridgeState.STOPPED)
        self.logger.log("SYS", "STOP", reason)

    def emergency_stop(self) -> None:
        self.stop(reason="emergency hotkey")

    def _wait_if_paused(self) -> bool:
        """Return False if stop requested while waiting."""
        while not self._pause.is_set():
            if self._stop.is_set():
                return False
            time.sleep(0.1)
        return not self._stop.is_set()

    def _run(self, *, bootstrap_from_source: bool) -> None:
        current = self.source
        other = self.target
        first = True
        try:
            while not self._stop.is_set():
                if not self._wait_if_paused():
                    break

                if self.relays >= self.safety.max_relays:
                    self.logger.log("SYS", "LIMIT", f"max_relays={self.safety.max_relays}")
                    self.stop(reason="max relays")
                    break

                try:
                    if first and not bootstrap_from_source:
                        # Target starts: wait for its reply first by swapping roles
                        current, other = other, current
                    first = False

                    self._wait_generation(current)
                    if self._stop.is_set():
                        break

                    raw = current.copy_last_response()
                    parsed = parse_response(raw)

                    if parsed.stop:
                        self.logger.log(current.name, "STOP_MARKER", _preview(parsed.payload))
                        self.stop(reason="[[BRIDGE:STOP]]")
                        break

                    if not parsed.send:
                        self.logger.log(
                            current.name,
                            "NO_MARKER",
                            "missing [[BRIDGE:SEND]] — pause",
                        )
                        self.pause()
                        continue

                    if not parsed.payload:
                        self.logger.log(current.name, "EMPTY", "payload empty after strip")
                        self.pause()
                        continue

                    if self.dedup.already_sent(parsed.payload):
                        self.logger.log(current.name, "DEDUP", "same payload — pause")
                        self.pause()
                        continue

                    direction = f"{current.name}→{other.name}"
                    self.logger.log(direction, "RELAY", _preview(parsed.payload))

                    if other.is_generating():
                        self.logger.log(other.name, "BUSY", "target still generating")
                        self.pause()
                        continue

                    other.paste_and_send(parsed.payload)
                    self.dedup.remember(parsed.payload)
                    self.relays += 1
                    self.logger.log(direction, "OK", f"relay #{self.relays}")

                    # Next: wait for other to finish, then swap
                    current, other = other, current

                except AdapterAmbiguity as exc:
                    self.logger.log("SYS", "AMBIGUITY", str(exc))
                    self.pause()
                    continue
                except Exception as exc:  # noqa: BLE001 — UI path; always pause
                    self.logger.log("SYS", "ERROR", str(exc))
                    self.pause()
                    continue

        finally:
            if self.state != BridgeState.STOPPED:
                self._set_state(BridgeState.STOPPED)

    def _wait_generation(self, agent: AgentAdapter) -> None:
        """Wait until not generating, with settle. Ambiguity → pause via raise."""
        deadline = time.monotonic() + self.safety.generate_timeout_seconds
        saw_busy = False
        while time.monotonic() < deadline:
            if self._stop.is_set():
                return
            if not self._wait_if_paused():
                return
            try:
                busy = agent.is_generating()
            except AdapterAmbiguity:
                raise
            if busy:
                saw_busy = True
                time.sleep(self.safety.poll_interval_seconds)
                continue
            # idle
            time.sleep(self.safety.settle_seconds)
            if not agent.is_generating():
                return
        raise AdapterAmbiguity(
            f"{agent.name}: timeout waiting for generation to finish"
        )


def _preview(text: str, n: int = 80) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= n else one[: n - 1] + "…"
