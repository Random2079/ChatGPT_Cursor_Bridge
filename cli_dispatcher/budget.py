"""Budget / economy prefs for Dispatcher — local counters only.

Never invent remaining ChatGPT/Codex/Cursor quotas. We only track what we
observe locally (request attempts) and hard policy flags (no auto-escalation).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cli_dispatcher.session_store import default_data_dir

PROVIDERS = ("Codex", "Cursor", "Chrome GPT")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class BudgetPrefs:
    """Manual routing + soft accounting. No auto upgrade to expensive models."""

    # Hard policy: Queue / Relay / helpers must not silently switch to a costlier provider.
    allow_auto_escalation: bool = False
    # Preferred cheap provider for future queue routing (manual still wins in Single).
    preferred_provider: str = "Chrome GPT"
    # Local counters — not server remaining limits.
    request_counts: dict[str, int] = field(
        default_factory=lambda: {p: 0 for p in PROVIDERS}
    )
    # Chrome GPT pin (conversation id from /c/{id})
    chrome_pin: str | None = None
    chrome_port: int = 9222
    updated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BudgetPrefs:
        counts_raw = raw.get("request_counts") or {}
        counts = {p: 0 for p in PROVIDERS}
        if isinstance(counts_raw, dict):
            for p in PROVIDERS:
                try:
                    counts[p] = max(0, int(counts_raw.get(p, 0)))
                except (TypeError, ValueError):
                    counts[p] = 0
        pref = str(raw.get("preferred_provider") or "Chrome GPT")
        if pref not in PROVIDERS:
            pref = "Chrome GPT"
        pin = raw.get("chrome_pin")
        pin_s = str(pin).strip() if pin else None
        try:
            port = int(raw.get("chrome_port") or 9222)
        except (TypeError, ValueError):
            port = 9222
        return cls(
            allow_auto_escalation=bool(raw.get("allow_auto_escalation", False)),
            preferred_provider=pref,
            request_counts=counts,
            chrome_pin=pin_s or None,
            chrome_port=port,
            updated_at=str(raw.get("updated_at") or _utc_now()),
        )


class BudgetStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "budget.json")
        self.prefs = BudgetPrefs()
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(raw, dict):
            self.prefs = BudgetPrefs.from_dict(raw)

    def save(self) -> None:
        self.prefs.updated_at = _utc_now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(self.prefs.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def record_request(self, provider: str, *, ok: bool = True) -> int:
        """Increment local attempt counter. Returns new count for provider."""
        key = provider if provider in self.prefs.request_counts else provider
        if key not in self.prefs.request_counts:
            self.prefs.request_counts[key] = 0
        self.prefs.request_counts[key] = int(self.prefs.request_counts[key]) + 1
        self.save()
        return self.prefs.request_counts[key]

    def set_pin(self, conversation_id: str | None, *, port: int | None = None) -> None:
        self.prefs.chrome_pin = (conversation_id or "").strip() or None
        if port is not None:
            self.prefs.chrome_port = int(port)
        self.save()

    def set_preferred(self, provider: str) -> None:
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider: {provider}")
        self.prefs.preferred_provider = provider
        self.save()

    def set_auto_escalation(self, allowed: bool) -> None:
        self.prefs.allow_auto_escalation = bool(allowed)
        self.save()

    def can_auto_escalate(self) -> bool:
        """Always False unless user explicitly enables (default off)."""
        return bool(self.prefs.allow_auto_escalation)

    def summary_line(self) -> str:
        parts = [f"{k}={v}" for k, v in self.prefs.request_counts.items()]
        esc = "ON" if self.prefs.allow_auto_escalation else "OFF"
        pin = (self.prefs.chrome_pin or "—")[:12]
        return (
            f"budget req [{' '.join(parts)}] · escalate={esc} · "
            f"prefer={self.prefs.preferred_provider} · pin={pin}"
        )
