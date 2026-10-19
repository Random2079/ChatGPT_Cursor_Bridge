"""Bridge protocol markers. Markers never travel in the payload."""

from __future__ import annotations

SEND_MARKER = "[[BRIDGE:SEND]]"
STOP_MARKER = "[[BRIDGE:STOP]]"

_MARKERS = (SEND_MARKER, STOP_MARKER)


class MarkerResult:
    __slots__ = ("payload", "send", "stop", "raw")

    def __init__(self, *, payload: str, send: bool, stop: bool, raw: str) -> None:
        self.payload = payload
        self.send = send
        self.stop = stop
        self.raw = raw


def parse_response(text: str) -> MarkerResult:
    """Parse agent reply. STOP wins over SEND. Markers stripped from payload."""
    raw = text or ""
    stop = STOP_MARKER in raw
    send = SEND_MARKER in raw
    payload = raw
    for marker in _MARKERS:
        payload = payload.replace(marker, "")
    payload = payload.strip()
    return MarkerResult(payload=payload, send=send and not stop, stop=stop, raw=raw)


def has_any_marker(text: str) -> bool:
    raw = text or ""
    return SEND_MARKER in raw or STOP_MARKER in raw
