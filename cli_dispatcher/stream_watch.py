"""Read subprocess stdout with idle timeout — detect stalls without auto-retry."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator
from typing import IO


DEFAULT_IDLE_TIMEOUT_S = 120.0


class StreamStall(Exception):
    """No stdout lines for idle_timeout seconds while process still running."""

    def __init__(self, idle_timeout: float) -> None:
        self.idle_timeout = idle_timeout
        super().__init__(f"no CLI output for {idle_timeout:.0f}s")


def iter_stdout_lines(
    stdout: IO[str],
    *,
    idle_timeout: float = DEFAULT_IDLE_TIMEOUT_S,
    should_stop: Callable[[], bool] | None = None,
) -> Iterator[str]:
    """Yield lines until EOF, stop, or idle stall.

    Raises StreamStall if the process goes silent longer than ``idle_timeout``
    before EOF. Caller must kill the process and treat outcome as uncertain.
    """
    if idle_timeout <= 0:
        idle_timeout = DEFAULT_IDLE_TIMEOUT_S

    q: queue.Queue[tuple[str, str | None]] = queue.Queue()

    def _reader() -> None:
        try:
            for line in stdout:
                q.put(("line", line))
        except Exception as exc:  # noqa: BLE001
            q.put(("err", str(exc)))
        finally:
            q.put(("eof", None))

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    while True:
        if should_stop and should_stop():
            return
        try:
            kind, payload = q.get(timeout=idle_timeout)
        except queue.Empty:
            raise StreamStall(idle_timeout) from None
        if kind == "eof":
            return
        if kind == "err":
            raise OSError(payload or "stdout read failed")
        if kind == "line" and payload is not None:
            yield payload
