"""JSON session + chat history — separate from Bridge SQLite."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def default_data_dir() -> Path:
    return Path.home() / ".cli_chat_dispatcher"


@dataclass
class ChatMessage:
    role: str  # user | assistant | system
    text: str
    provider: str = ""
    ts: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ProviderSession:
    session_id: str | None = None
    messages: list[ChatMessage] = field(default_factory=list)


class SessionStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "sessions.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {"providers": {}}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = raw
                self._data.setdefault("providers", {})
        except (OSError, json.JSONDecodeError):
            self._data = {"providers": {}}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_session_id(self, provider: str) -> str | None:
        p = self._data["providers"].get(provider) or {}
        sid = p.get("session_id")
        return str(sid) if sid else None

    def set_session_id(self, provider: str, session_id: str | None) -> None:
        bucket = self._data["providers"].setdefault(provider, {})
        bucket["session_id"] = session_id
        self.save()

    def clear_session(self, provider: str) -> None:
        bucket = self._data["providers"].setdefault(provider, {})
        bucket["session_id"] = None
        bucket["messages"] = []
        self.save()

    def get_messages(self, provider: str) -> list[ChatMessage]:
        p = self._data["providers"].get(provider) or {}
        out: list[ChatMessage] = []
        for m in p.get("messages") or []:
            if isinstance(m, dict) and m.get("text"):
                out.append(
                    ChatMessage(
                        role=str(m.get("role") or "assistant"),
                        text=str(m["text"]),
                        provider=str(m.get("provider") or provider),
                        ts=str(m.get("ts") or ""),
                    )
                )
        return out

    def append_message(self, provider: str, msg: ChatMessage) -> None:
        bucket = self._data["providers"].setdefault(provider, {})
        msgs = bucket.setdefault("messages", [])
        msgs.append(asdict(msg))
        # keep last 200
        if len(msgs) > 200:
            bucket["messages"] = msgs[-200:]
        self.save()

    def get_relay_sessions(self) -> dict[str, str | None]:
        """Codex/Cursor session ids for Relay test history (separate from Single)."""
        p = self._data["providers"].get("Relay") or {}
        nested = p.get("sessions") or {}
        return {
            "Codex": (str(nested["Codex"]) if nested.get("Codex") else None),
            "Cursor": (str(nested["Cursor"]) if nested.get("Cursor") else None),
        }

    def set_relay_sessions(self, sessions: dict[str, str | None]) -> None:
        bucket = self._data["providers"].setdefault("Relay", {})
        bucket["sessions"] = {
            "Codex": sessions.get("Codex"),
            "Cursor": sessions.get("Cursor"),
        }
        self.save()

    def clear_relay(self) -> None:
        self._data["providers"]["Relay"] = {
            "session_id": None,
            "sessions": {"Codex": None, "Cursor": None},
            "messages": [],
        }
        self.save()
