"""Read subprocess stdout with idle timeout — detect stalls without auto-retry."""

from __future__ import annotations

import queue
import threading
import time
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
    on_idle: Callable[[], bool] | None = None,
    process_exited: Callable[[], bool] | None = None,
    on_eof: Callable[[], None] | None = None,
) -> Iterator[str]:
    """Yield lines until EOF, stop, or idle stall.

    Raises StreamStall on silence unless the caller explicitly keeps waiting.
    If the caller observes process exit, allow a quiet read interval to drain
    buffered lines even when a descendant still holds the pipe open.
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
        else:
            if on_eof:
                on_eof()
        finally:
            q.put(("eof", None))

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    deadline = time.monotonic() + idle_timeout
    while True:
        if should_stop and should_stop():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if not on_idle or not on_idle():
                raise StreamStall(idle_timeout) from None
            deadline = time.monotonic() + idle_timeout
            continue
        try:
            kind, payload = q.get(timeout=min(remaining, 0.25))
        except queue.Empty:
            if process_exited and process_exited():
                return
            continue
        if kind == "eof":
            return
        if kind == "err":
            raise OSError(payload or "stdout read failed")
        if kind == "line" and payload is not None:
            deadline = time.monotonic() + idle_timeout
            yield payload
