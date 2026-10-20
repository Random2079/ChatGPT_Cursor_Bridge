"""Offline SyncCdp stand-in for phased ChatGPT send protocol."""

from __future__ import annotations

import json
import re
from typing import Any

_PHASE_RE = re.compile(r"BRIDGE_CG_PHASE=(\w+)")


def _extract_json_const(expr: str, name: str) -> Any:
    m = re.search(rf"const {name} = (" + r'"(?:\\.|[^"\\])*"' + r");", expr)
    if not m:
        return None
    return json.loads(m.group(1))


def _extract_baseline(expr: str) -> list[dict]:
    m = re.search(r"const baseline = (\[.*?\]);", expr, re.DOTALL)
    if not m:
        return []
    return json.loads(m.group(1))


class PhasedFakeCdp:
    instances: list["PhasedFakeCdp"] = []

    def __init__(self, ws_url: str, *, enable_runtime: bool = True) -> None:
        self.ws_url = ws_url
        self.state: dict = {
            "href": "https://chatgpt.com/c/PINNED-ID-111",
            "conversationId": "PINNED-ID-111",
            "streaming": False,
            "draft": "",
            "body": "",
            "isConversation": True,
            "title": "Bridge only",
            "hasComposer": True,
        }
        self.user_turns: list[dict[str, str]] = []
        self.composer_text = ""
        self.op: dict | None = None
        self.send_ready = True
        self.send_disabled = False
        self.scoped_send_count = 1
        self.foreign_send_visible = False
        self.composer_count = 1
        self.click_count = 0
        self.lose_click_response = False
        self.lose_ack_until: int | None = None
        self.ack_eval_count = 0
        self.replace_composer_after_insert = False
        self.pin_after_insert: str | None = None
        self.probe_calls_before_ready = 0
        self._probe_seen = 0
        self.cancel_hook = None
        PhasedFakeCdp.instances.append(self)

    def evaluate(self, expression: str, await_promise: bool = True, timeout: float = 30.0):
        phase_m = _PHASE_RE.search(expression)
        if not phase_m:
            draft = self.state.get("draft") or self.composer_text
            return {
                "href": self.state["href"],
                "conversationId": self.state["conversationId"],
                "title": self.state["title"],
                "streaming": self.state["streaming"],
                "draft": draft,
                "hasComposer": self.state.get("hasComposer", True),
                "isConversation": bool(self.state.get("conversationId")),
                "body": self.state["body"],
            }

        phase = phase_m.group(1)
        pinned = _extract_json_const(expression, "pinned") or ""
        cur = self.state.get("conversationId") or ""
        if pinned and cur != pinned:
            return {
                "ok": False,
                "reason": "conversation_mismatch",
                "href": self.state["href"],
                "id": cur,
                "pinned": pinned,
            }

        if phase == "baseline":
            if self.state.get("draft"):
                return {"ok":False,"reason":"composer_draft"}
            if self.state.get("streaming"):
                return {"ok":False,"reason":"busy"}
            return {
                "ok": True,
                "phase": "baseline",
                "turns": [dict(t) for t in self.user_turns],
                "href": self.state["href"],
                "id": cur,
            }

        text = _extract_json_const(expression, "text") or _extract_json_const(expression, "expected") or ""
        op_token = _extract_json_const(expression, "opToken") or ""

        if phase == "insert":
            if self.composer_count != 1:
                return {"ok": False, "reason": "ambiguous_composer", "count": self.composer_count}
            if self.composer_text:
                return {"ok": False, "reason": "composer_draft", "draft": self.composer_text[:120]}
            self.composer_text = text
            self.op = {
                "token": op_token,
                "composerKey": "DIV|prompt|prompt-textarea|textbox",
                "scopeKey": "FORM|composer|",
                "text": text,
                "pinned": pinned,
            }
            if self.pin_after_insert:
                self.state["conversationId"] = self.pin_after_insert
                self.state["href"] = f"https://chatgpt.com/c/{self.pin_after_insert}"
            return {
                "ok": True,
                "phase": "insert",
                "opToken": op_token,
                "composerKey": self.op["composerKey"],
                "scopeKey": self.op["scopeKey"],
                "href": self.state["href"],
                "id": self.state["conversationId"],
            }

        if not self.op or self.op.get("token") != op_token:
            return {"ok": False, "reason": "op_missing", "phase": phase}

        if self.replace_composer_after_insert and phase in ("probe_send", "click_send"):
            return {"ok": False, "reason": "composer_replaced", "phase": phase}

        if phase == "probe_send":
            self._probe_seen += 1
            if self._probe_seen <= self.probe_calls_before_ready:
                return {"ok": True, "phase": "probe_send", "ready": False, "reason": "no_scoped_send"}
            if self.scoped_send_count == 0:
                return {"ok": True, "phase": "probe_send", "ready": False, "reason": "no_scoped_send"}
            if self.scoped_send_count > 1:
                return {"ok": False, "reason": "ambiguous_send", "phase": "probe_send", "count": self.scoped_send_count}
            if self.send_disabled:
                return {"ok": True, "phase": "probe_send", "ready": False, "reason": "send_disabled"}
            if self.composer_text != text:
                return {"ok": False, "reason": "composer_text_changed", "phase": "probe_send"}
            return {"ok": True, "phase": "probe_send", "ready": self.send_ready, "href": self.state["href"], "id": cur}

        if phase == "click_send":
            if self.scoped_send_count != 1:
                reason = "ambiguous_send" if self.scoped_send_count > 1 else "no_scoped_send"
                return {"ok": False, "reason": reason, "phase": "click_send", "clicked": False}
            if self.send_disabled:
                return {"ok": False, "reason": "send_disabled", "phase": "click_send", "clicked": False}
            if self.composer_text != text:
                return {"ok": False, "reason": "composer_text_changed", "phase": "click_send", "clicked": False}
            if self.lose_click_response:
                self.click_count += 1
                self.composer_text = ""
                self.user_turns.append({"id": f"u{len(self.user_turns)}", "text": text})
                raise RuntimeError("CDP lost click response")
            self.click_count += 1
            self.composer_text = ""
            self.user_turns.append({"id": f"u{len(self.user_turns)}", "text": text})
            return {
                "ok": True,
                "phase": "click_send",
                "clicked": True,
                "method": "scoped-send",
                "href": self.state["href"],
                "id": cur,
            }

        if phase == "ack":
            self.ack_eval_count += 1
            baseline = _extract_baseline(expression)
            base_ids = {t["id"] for t in baseline}
            novel = [t for t in self.user_turns if t["id"] not in base_ids]
            if self.lose_ack_until is not None and self.ack_eval_count < self.lose_ack_until:
                return {"ok": True, "confirmed": False, "phase": "ack", "reason": "no_new_user_turn", "novel": 0}
            if len(novel) == 0:
                return {"ok": True, "confirmed": False, "phase": "ack", "reason": "no_new_user_turn", "novel": 0}
            if len(novel) > 1:
                return {"ok": False, "phase": "ack", "reason": "multiple_new_user_turns", "novel": len(novel)}
            turn = novel[0]
            if turn["text"] != text:
                return {"ok": False, "phase": "ack", "reason": "new_turn_text_mismatch", "got": turn["text"][:80]}
            return {"ok": True, "confirmed": True, "phase": "ack", "turnId": turn["id"], "href": self.state["href"], "id": cur}

        return {"ok": False, "reason": f"unknown phase {phase}"}

    def close(self) -> None:
        return
