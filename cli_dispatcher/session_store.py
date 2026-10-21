"""JSON session + chat history — separate from Bridge SQLite.

v2 adds a durable ``chats`` catalog so New chat / restart does not wipe history.
Legacy ``providers`` buckets stay in sync for Single/Relay/Safe task keys.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def default_data_dir() -> Path:
    return Path.home() / ".cli_chat_dispatcher"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ChatMessage:
    role: str  # user | assistant | system
    text: str
    provider: str = ""
    ts: str = field(default_factory=_utc_now)


@dataclass
class ChatMeta:
    id: str
    title: str
    key: str  # Codex | Cursor | Relay | SafeTask
    provider: str
    mode: str
    session_id: str | None
    updated_at: str
    message_count: int


class SessionStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (default_data_dir() / "sessions.json")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {
            "version": 2,
            "providers": {},
            "chats": [],
            "active": {},
        }
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = raw
                self._data.setdefault("providers", {})
                self._data.setdefault("chats", [])
                self._data.setdefault("active", {})
                self._migrate_v1_if_needed()
        except (OSError, json.JSONDecodeError):
            self._data = {
                "version": 2,
                "providers": {},
                "chats": [],
                "active": {},
            }

    def _migrate_v1_if_needed(self) -> None:
        """Import legacy provider buckets into chats without deleting them."""
        chats: list[dict] = list(self._data.get("chats") or [])
        if chats and int(self._data.get("version") or 1) >= 2:
            # Still import any provider that has messages but no chat yet.
            pass
        providers = self._data.get("providers") or {}
        existing_keys = {
            (c.get("key"), c.get("session_id"), len(c.get("messages") or []))
            for c in chats
        }
        changed = False
        for chat in chats:
            if chat.get("key") == "Chrome GPT" and chat.get("provider") != "Chrome GPT":
                chat["provider"] = "Chrome GPT"
                changed = True
        for key, bucket in providers.items():
            if not isinstance(bucket, dict):
                continue
            msgs = bucket.get("messages") or []
            sid = bucket.get("session_id")
            nested = bucket.get("sessions")
            if not msgs and not sid and not nested:
                continue
            # Skip if we already have a chat with same key+session and similar size
            fingerprint = (key, sid, len(msgs))
            if fingerprint in existing_keys:
                continue
            if any(c.get("key") == key and c.get("session_id") == sid for c in chats):
                continue
            chat = self._new_chat_dict(
                key=str(key),
                provider=self._default_provider_for_key(str(key)),
                mode=self._mode_for_key(str(key)),
                session_id=str(sid) if sid else None,
                messages=list(msgs),
                relay_sessions=nested if isinstance(nested, dict) else None,
                title=self._title_from_messages(msgs, fallback=str(key)),
            )
            chats.append(chat)
            self._data.setdefault("active", {})
            self._data["active"].setdefault(str(key), chat["id"])
            changed = True
        self._data["chats"] = chats
        self._data["version"] = 2
        if changed:
            self.save()

    @staticmethod
    def _mode_for_key(key: str) -> str:
        if key == "Relay":
            return "Relay test"
        if key == "SafeTask":
            return "Safe task"
        return "Single"

    @staticmethod
    def _default_provider_for_key(key: str) -> str:
        if key in ("Codex", "Cursor", "Chrome GPT"):
            return key
        return "Codex"

    @staticmethod
    def _title_from_messages(msgs: list[Any], *, fallback: str) -> str:
        for m in msgs:
            if isinstance(m, dict) and m.get("role") == "user" and m.get("text"):
                t = str(m["text"]).strip().replace("\n", " ")
                return (t[:48] + "…") if len(t) > 48 else t
        return fallback

    def _new_chat_dict(
        self,
        *,
        key: str,
        provider: str,
        mode: str,
        session_id: str | None = None,
        messages: list[Any] | None = None,
        relay_sessions: dict[str, Any] | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        return {
            "id": str(uuid.uuid4()),
            "title": title or f"{key} chat",
            "key": key,
            "provider": provider,
            "mode": mode,
            "session_id": session_id,
            "relay_sessions": relay_sessions
            or ({"Codex": None, "Cursor": None} if key == "Relay" else None),
            "messages": list(messages or []),
            "created_at": now,
            "updated_at": now,
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # atomic-ish write to reduce corruption / loss on crash
        tmp = self.path.with_suffix(".json.tmp")
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.path)

    def _chats(self) -> list[dict[str, Any]]:
        chats = self._data.setdefault("chats", [])
        assert isinstance(chats, list)
        return chats

    def _find_chat(self, chat_id: str) -> dict[str, Any] | None:
        for c in self._chats():
            if c.get("id") == chat_id:
                return c
        return None

    def _ensure_active(self, key: str, *, provider: str | None = None) -> dict[str, Any]:
        active = self._data.setdefault("active", {})
        cid = active.get(key)
        chat = self._find_chat(cid) if cid else None
        if chat is None:
            chat = self._new_chat_dict(
                key=key,
                provider=provider or self._default_provider_for_key(key),
                mode=self._mode_for_key(key),
            )
            self._chats().append(chat)
            active[key] = chat["id"]
            self._mirror_chat_to_provider(chat)
            self.save()
        return chat

    def _mirror_chat_to_provider(self, chat: dict[str, Any]) -> None:
        key = str(chat.get("key") or "")
        bucket = self._data.setdefault("providers", {}).setdefault(key, {})
        bucket["session_id"] = chat.get("session_id")
        bucket["messages"] = list(chat.get("messages") or [])
        if key == "Relay":
            bucket["sessions"] = chat.get("relay_sessions") or {
                "Codex": None,
                "Cursor": None,
            }

    def list_chats(self, *, key: str | None = None, include_archived: bool = False) -> list[ChatMeta]:
        out: list[ChatMeta] = []
        for c in self._chats():
            if c.get("archived") and not include_archived:
                continue
            if key and c.get("key") != key:
                continue
            msgs = c.get("messages") or []
            out.append(
                ChatMeta(
                    id=str(c.get("id")),
                    title=str(c.get("title") or c.get("key") or "chat"),
                    key=str(c.get("key") or ""),
                    provider=str(c.get("provider") or ""),
                    mode=str(c.get("mode") or ""),
                    session_id=(str(c["session_id"]) if c.get("session_id") else None),
                    updated_at=str(c.get("updated_at") or ""),
                    message_count=len(msgs),
                )
            )
        out.sort(key=lambda m: m.updated_at, reverse=True)
        return out

    def get_active_chat_id(self, key: str) -> str | None:
        cid = (self._data.get("active") or {}).get(key)
        return str(cid) if cid else None

    def start_new_chat(self, key: str, *, provider: str | None = None) -> str:
        """Create a fresh chat for key; previous chats remain in the catalog."""
        chat = self._new_chat_dict(
            key=key,
            provider=provider or self._default_provider_for_key(key),
            mode=self._mode_for_key(key),
        )
        self._chats().append(chat)
        self._data.setdefault("active", {})[key] = chat["id"]
        self._mirror_chat_to_provider(chat)
        self.save()
        return str(chat["id"])

    def open_chat(self, chat_id: str) -> ChatMeta | None:
        chat = self._find_chat(chat_id)
        if not chat:
            return None
        key = str(chat.get("key") or "")
        self._data.setdefault("active", {})[key] = chat_id
        self._mirror_chat_to_provider(chat)
        self.save()
        return ChatMeta(
            id=str(chat["id"]),
            title=str(chat.get("title") or key),
            key=key,
            provider=str(chat.get("provider") or ""),
            mode=str(chat.get("mode") or ""),
            session_id=(str(chat["session_id"]) if chat.get("session_id") else None),
            updated_at=str(chat.get("updated_at") or ""),
            message_count=len(chat.get("messages") or []),
        )

    def open_chrome_conversation(self, conversation_id: str) -> str:
        """Bind explicit browser selection without mixing different conversations."""
        if not conversation_id.strip():
            raise ValueError("Chrome conversation id is required")
        for meta in self.list_chats(key="Chrome GPT", include_archived=True):
            if meta.session_id == conversation_id:
                self.archive_chat(meta.id, False)
                self.open_chat(meta.id)
                return meta.id
        active = self._ensure_active("Chrome GPT")
        if active.get("session_id") or active.get("messages"):
            self.start_new_chat("Chrome GPT")
        self.set_session_id("Chrome GPT", conversation_id)
        return str(self.get_active_chat_id("Chrome GPT"))

    def rename_chat(self, chat_id: str, title: str) -> None:
        chat = self._find_chat(chat_id)
        if chat and title.strip():
            chat["title"] = title.strip()[:120]
            self.save()

    def archive_chat(self, chat_id: str, archived: bool = True) -> None:
        chat = self._find_chat(chat_id)
        if chat:
            chat["archived"] = archived
            self.save()

    def chrome_begin(self, cid: str, prompt: str) -> str:
        import hashlib
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        ops = self._data.setdefault("chrome_operations", {})
        op = ops.get(cid) or {}
        if op.get("state") in ("pending", "uncertain") or digest in op.get("blocked", []):
            raise RuntimeError("SEND_UNCERTAIN: сначала проверьте результат в браузере. Повтор исходного сообщения заблокирован.")
        ops[cid] = {"state": "pending", "digest": digest, "started": _utc_now(),
                    "blocked": op.get("blocked", []), "detail": "Отправка начата; результат ещё не подтверждён"}
        self.save()
        return digest

    def chrome_finish(self, cid: str, *, confirmed: bool, detail: str) -> None:
        op = self._data.setdefault("chrome_operations", {}).get(cid)
        if not op:
            return
        op["state"] = "ok" if confirmed else "uncertain"
        op["detail"] = detail
        if not confirmed and op["digest"] not in op["blocked"]:
            op["blocked"].append(op["digest"])
        self.save()

    def chrome_checked(self, cid: str) -> None:
        op = self._data.setdefault("chrome_operations", {}).get(cid)
        if op and op.get("state") in ("pending", "uncertain"):
            if op["digest"] not in op["blocked"]:
                op["blocked"].append(op["digest"])
            op["state"] = "manually_checked"  # NOT delivered; never submits anything.
            self.save()

    def get_session_id(self, provider: str) -> str | None:
        chat = self._ensure_active(provider)
        sid = chat.get("session_id")
        return str(sid) if sid else None

    def set_session_id(self, provider: str, session_id: str | None) -> None:
        chat = self._ensure_active(provider)
        chat["session_id"] = session_id
        chat["updated_at"] = _utc_now()
        self._mirror_chat_to_provider(chat)
        self.save()

    def clear_session(self, provider: str) -> None:
        """Start a new empty chat (does not delete prior chats from catalog)."""
        self.start_new_chat(provider)

    def get_messages(self, provider: str) -> list[ChatMessage]:
        chat = self._ensure_active(provider)
        out: list[ChatMessage] = []
        for m in chat.get("messages") or []:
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
        chat = self._ensure_active(provider, provider=msg.provider or None)
        msgs = chat.setdefault("messages", [])
        msgs.append(asdict(msg))
        # keep last 500 per chat (history must survive restarts)
        if len(msgs) > 500:
            chat["messages"] = msgs[-500:]
        if msg.role == "user" and (
            not chat.get("title")
            or chat.get("title") in (provider, f"{provider} chat", "Relay", "SafeTask")
        ):
            chat["title"] = self._title_from_messages(chat["messages"], fallback=provider)
        chat["updated_at"] = _utc_now()
        if msg.provider and provider in ("Relay", "SafeTask"):
            # keep starting provider hint on SafeTask/Relay chats
            pass
        elif msg.provider in ("Codex", "Cursor"):
            chat["provider"] = msg.provider
        self._mirror_chat_to_provider(chat)
        self.save()

    def get_relay_sessions(self) -> dict[str, str | None]:
        chat = self._ensure_active("Relay")
        nested = chat.get("relay_sessions") or {}
        return {
            "Codex": (str(nested["Codex"]) if nested.get("Codex") else None),
            "Cursor": (str(nested["Cursor"]) if nested.get("Cursor") else None),
        }

    def set_relay_sessions(self, sessions: dict[str, str | None]) -> None:
        chat = self._ensure_active("Relay")
        chat["relay_sessions"] = {
            "Codex": sessions.get("Codex"),
            "Cursor": sessions.get("Cursor"),
        }
        chat["updated_at"] = _utc_now()
        self._mirror_chat_to_provider(chat)
        self.save()

    def clear_relay(self) -> None:
        self.start_new_chat("Relay")
