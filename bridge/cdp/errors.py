"""CDP protocol error helpers (no retries — callers decide pause/uncertain)."""

from __future__ import annotations

from typing import Any


class CdpProtocolError(RuntimeError):
    """Raised when CDP returns ``error`` on a command (e.g. Runtime.evaluate)."""

    def __init__(
        self,
        method: str,
        error: dict[str, Any],
        *,
        await_promise: bool | None = None,
    ) -> None:
        self.method = method
        self.code = error.get("code")
        self.cdp_message = str(error.get("message") or "")
        self.await_promise = await_promise
        bits = [f"{method}: {error}"]
        if await_promise is not None:
            bits.append(f"awaitPromise={await_promise}")
        super().__init__(" | ".join(bits))

    @property
    def is_promise_collected(self) -> bool:
        return is_promise_collected_message(self.cdp_message)


def is_promise_collected_message(message: str | None) -> bool:
    return "promise was collected" in (message or "").lower()


def is_promise_collected_error(exc: BaseException) -> bool:
    if isinstance(exc, CdpProtocolError):
        return exc.is_promise_collected
    return is_promise_collected_message(str(exc))
