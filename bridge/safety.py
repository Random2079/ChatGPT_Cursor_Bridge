"""Hard safety limits. Incoming agent text must never raise these."""

from __future__ import annotations

from dataclasses import dataclass, field


DEFAULT_MAX_RELAYS = 10
DEFAULT_SETTLE_SECONDS = 2.5
DEFAULT_GENERATE_TIMEOUT_SECONDS = 180
DEFAULT_POLL_INTERVAL_SECONDS = 0.8


@dataclass
class SafetyConfig:
    max_relays: int = DEFAULT_MAX_RELAYS
    settle_seconds: float = DEFAULT_SETTLE_SECONDS
    generate_timeout_seconds: float = DEFAULT_GENERATE_TIMEOUT_SECONDS
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS
    # Incoming text is untrusted: never interpret payload as bridge commands
    # beyond the explicit markers already stripped by markers.parse_response.


@dataclass
class DedupStore:
    """Remember fingerprints of already-relayed payloads."""

    _seen: set[str] = field(default_factory=set)

    @staticmethod
    def fingerprint(text: str) -> str:
        return " ".join((text or "").split()).casefold()

    def already_sent(self, text: str) -> bool:
        return self.fingerprint(text) in self._seen

    def remember(self, text: str) -> None:
        fp = self.fingerprint(text)
        if fp:
            self._seen.add(fp)

    def clear(self) -> None:
        self._seen.clear()
