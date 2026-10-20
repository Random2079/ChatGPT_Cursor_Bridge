"""
Safe preparation for live pin-test — diagnose + optional CDP actions.

Never starts BridgeEngine. Never kills processes. Never uses OS mouse/keys.
Selecting a Cursor agent via DOM click is refused while another agent is generating.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from bridge.adapters.base import AdapterAmbiguity
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.durable_submit import (
    durable_paste_and_send,
    find_progress_blocker,
    live_send_journal,
)
from bridge.adapters.cdp_cursor import CursorCdpAdapter
from bridge.adapters.chatgpt_guard import extract_conversation_id
from bridge.adapters.chatgpt_turns import (
    last_assistant_has_marker,
    parse_chatgpt_assistant_turns,
)
from bridge.cdp.discover import ChatTarget, list_chatgpt_chats, list_cursor_workbenches
from bridge.cdp.launch import diagnose_cursor, probe_cdp
from bridge.markers import SEND_MARKER
from bridge.send_journal import SendJournal

BRIDGE_CHATGPT_TITLE_RE = re.compile(r"bridge\s*test", re.I)
BRIDGE_CURSOR_AGENT = "Bridge test protocol"
LAST_UNMARKED = (
    "ChatGPT last assistant has no [[BRIDGE:SEND]] "
    "(older marker does not count; Start would pause)"
)

_FIND_AGENT_JS_TMPL = r"""
(() => {{
  const want = {want};
  const norm = (s) => (s || '').trim().split(/\n/)[0].trim();
  const buttons = [...document.querySelectorAll('div[role="button"], [role="tab"]')];
  const el = buttons.find(n => norm(n.innerText) === want || norm(n.getAttribute('aria-label') || '') === want);
  if (!el) {{
    const names = buttons.map(n => norm(n.innerText)).filter(t => /bridge|test|protocol|agent/i.test(t) && t.length < 80).slice(0, 20);
    return {{ found: false, reason: 'agent_not_found', names }};
  }}
  const cls = (el.className || '').toString();
  const cur = (el.getAttribute('aria-current') || '').trim().toLowerCase();
  // Sidebar row is current via aria-current="page", not aria-selected (that flag is on the tab).
  const already = el.getAttribute('aria-selected') === 'true'
    || el.getAttribute('data-state') === 'active'
    || (cur && cur !== 'false')
    || /selected|active|current/i.test(cls);
  return {{
    found: true,
    already,
    text: norm(el.innerText),
    busyStop: [...document.querySelectorAll('button')].some(b =>
      /^stop generation$/i.test((b.getAttribute('aria-label') || '').trim()))
  }};
}})()
"""

_CLICK_AGENT_JS_TMPL = r"""
(() => {{
  const want = {want};
  const norm = (s) => (s || '').trim().split(/\n/)[0].trim();
  const el = [...document.querySelectorAll('div[role="button"], [role="tab"]')]
    .find(n => norm(n.innerText) === want || norm(n.getAttribute('aria-label') || '') === want);
  if (!el) return {{ ok: false, reason: 'agent_not_found' }};
  el.click();
  return {{ ok: true, text: norm(el.innerText) }};
}})()
"""

CHATGPT_SEED = (
    "[BRIDGE TEST ONLY — not a work task]\n"
    "Reply with exactly one short sentence: test ping 1\n"
    f"Then on its own line write {SEND_MARKER}\n"
    "Do not use tools. Do not edit files. Do not run commands.\n"
)

CURSOR_SEED = (
    "[BRIDGE TEST ONLY — not a work task]\n"
    "First reply with exactly: BRIDGE_READY\n"
    "(Do not put bridge markers on that first reply.)\n"
    "Afterwards, for new bridge messages: one short sentence like "
    f'"test pong 1" then {SEND_MARKER} on its own line.\n'
    "No tools, no file edits, no shell, no git.\n"
)


@dataclass
class PrepReport:
    ok: bool = False
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    chrome_ok: bool = False
    cursor_cdp_ok: bool = False
    chatgpt: dict[str, Any] | None = None
    cursor_agent: dict[str, Any] | None = None
    preset: dict[str, Any] = field(default_factory=dict)
    actions_done: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "blockers": self.blockers,
            "notes": self.notes,
            "chrome_ok": self.chrome_ok,
            "cursor_cdp_ok": self.cursor_cdp_ok,
            "chatgpt": self.chatgpt,
            "cursor_agent": self.cursor_agent,
            "preset": self.preset,
            "actions_done": self.actions_done,
        }


def find_bridge_chatgpt(port: int = 9222) -> ChatTarget | None:
    chats = list_chatgpt_chats(port)
    for t in chats:
        if BRIDGE_CHATGPT_TITLE_RE.search(t.title or ""):
            return t
    return None


def diagnose_pin_prep(*, chrome_port: int = 9222, cursor_port: int = 9226) -> PrepReport:
    """Read-only diagnosis — no clicks, no sends."""
    rep = PrepReport()
    chrome = probe_cdp(chrome_port)
    cursor = probe_cdp(cursor_port)
    rep.chrome_ok = bool(chrome.get("cdp_ok"))
    rep.cursor_cdp_ok = bool(cursor.get("cdp_ok"))
    if not rep.chrome_ok:
        rep.blockers.append("Chrome CDP :9222 unavailable")
    if not rep.cursor_cdp_ok:
        rep.blockers.append("Cursor CDP :9226 unavailable")

    cg = find_bridge_chatgpt(chrome_port)
    if not cg:
        rep.blockers.append("ChatGPT Bridge test /c/ not found (title must match /bridge test/i)")
    else:
        info: dict[str, Any] = {
            "title": cg.title,
            "id": extract_conversation_id(cg.url),
            "url": cg.url,
            "target_id": cg.target_id,
        }
        try:
            ad = ChatGPTCdpAdapter(cg)
            try:
                info["busy"] = ad.is_generating()
                state = ad._page_state()
                body = str(state.get("body") or "")
                info["pin"] = ad.pinned_conversation_id
                info["has_send"] = last_assistant_has_marker(body, SEND_MARKER)
                info["draft"] = (state.get("composerDraft") or "")[:80]
                if info["busy"]:
                    rep.blockers.append("ChatGPT Bridge test is BUSY")
                if not info["has_send"]:
                    if parse_chatgpt_assistant_turns(body):
                        rep.blockers.append(LAST_UNMARKED)
                    else:
                        rep.notes.append(
                            "ChatGPT seed with [[BRIDGE:SEND]] missing — Prep can send on Bridge test only"
                        )
            finally:
                ad.close()
        except Exception as exc:  # noqa: BLE001
            info["err"] = str(exc)
            rep.blockers.append(f"ChatGPT Bridge test probe failed: {exc}")
        rep.chatgpt = info

    wbs = list_cursor_workbenches(cursor_port)
    if not wbs:
        rep.blockers.append("No Cursor Agents workbench on :9226")
    else:
        wb = next((w for w in wbs if "agent" in w.title.lower()), wbs[0])
        ad = CursorCdpAdapter(wb)
        try:
            import json

            find_js = _FIND_AGENT_JS_TMPL.format(want=json.dumps(BRIDGE_CURSOR_AGENT))
            found = ad._cdp.evaluate(find_js)
            busy = ad.is_generating()
            rep.cursor_agent = {
                "workbench": wb.title,
                "target_id": wb.target_id,
                "find": found,
                "busy": busy,
                "diag": diagnose_cursor(cursor_port).get("state"),
            }
            if not isinstance(found, dict) or not found.get("found"):
                rep.blockers.append(
                    f"Cursor agent {BRIDGE_CURSOR_AGENT!r} not found in sidebar"
                )
            elif busy and not found.get("already"):
                rep.blockers.append(
                    "Cursor has active generation on another agent — "
                    "refusing auto-switch (would interrupt coding agent). "
                    "Wait until IDLE, then Prep again or select Bridge test protocol yourself."
                )
            elif busy and found.get("already"):
                rep.notes.append("Already on Bridge test protocol but still BUSY — wait IDLE")
                if busy:
                    rep.blockers.append("Bridge test protocol is BUSY")
            else:
                if found.get("already"):
                    rep.notes.append("Cursor already on Bridge test protocol")
                else:
                    rep.notes.append(
                        "Cursor agent selectable via CDP click when IDLE (Prep will switch)"
                    )
        finally:
            ad.close()

    rep.preset = {
        "mode": "live",
        "max_relays": 2,
        "chatgpt_title_match": "Bridge test",
        "cursor_title_match": "Cursor Agents",
        "cursor_agent": BRIDGE_CURSOR_AGENT,
        "who_starts": "a",
    }
    interrupt = any("refusing auto-switch" in b or "interrupt" in b.lower() for b in rep.blockers)
    missing_agent = any("not found in sidebar" in b for b in rep.blockers)
    cdp_down = not (rep.chrome_ok and rep.cursor_cdp_ok)
    no_cg = rep.chatgpt is None
    busy_blocker = any(b.endswith("is BUSY") or "is BUSY" in b for b in rep.blockers)
    has_send = bool((rep.chatgpt or {}).get("has_send"))
    # "ok" = safe to press Start (CDP + targets + seed + not interrupting busy agent)
    rep.ok = (
        not cdp_down
        and not no_cg
        and not interrupt
        and not missing_agent
        and not busy_blocker
        and has_send
    )
    if interrupt:
        rep.notes.append(
            "LIMIT: cannot safely CDP-click another agent while Stop generation is visible"
        )
    return rep


def select_cursor_agent_safe(
    adapter: CursorCdpAdapter,
    agent_name: str = BRIDGE_CURSOR_AGENT,
    *,
    journal: SendJournal | None = None,
) -> dict[str, Any]:
    """
    DOM click to select agent. Refuses if UI is generating and target not already active.
    """
    import json

    blocked = find_progress_blocker(journal)
    if blocked:
        return {"ok": False, "reason": "send_blocked", "message": blocked}
    find_js = _FIND_AGENT_JS_TMPL.format(want=json.dumps(agent_name))
    found = adapter._cdp.evaluate(find_js)
    if not isinstance(found, dict) or not found.get("found"):
        return {"ok": False, "reason": "agent_not_found", "detail": found}

    busy = adapter.is_generating()
    if busy and not found.get("already"):
        return {
            "ok": False,
            "reason": "refuse_interrupt_busy_agent",
            "detail": found,
            "message": (
                "Another Cursor agent is generating (Stop visible). "
                "Auto-switch would leave that run and is refused."
            ),
        }

    if found.get("already") and not busy:
        return {"ok": True, "already": True, "clicked": False}

    if found.get("already") and busy:
        return {
            "ok": False,
            "reason": "target_busy",
            "already": True,
            "message": f"{agent_name} is selected but still BUSY — wait IDLE",
        }

    click_js = _CLICK_AGENT_JS_TMPL.format(want=json.dumps(agent_name))
    clicked = adapter._cdp.evaluate(click_js)
    time.sleep(1.5)
    busy2 = adapter.is_generating()
    return {
        "ok": bool(isinstance(clicked, dict) and clicked.get("ok")),
        "already": False,
        "clicked": True,
        "detail": clicked,
        "busy_after": busy2,
    }


def ensure_chatgpt_bridge_seed(
    target: ChatTarget,
    *,
    seed_text: str = CHATGPT_SEED,
    journal: SendJournal | None = None,
) -> dict[str, Any]:
    """Send seed only into pinned Bridge-test chat; never touch other /c/."""
    if not BRIDGE_CHATGPT_TITLE_RE.search(target.title or ""):
        return {"ok": False, "reason": "refuse_non_bridge_title", "title": target.title}

    j = journal if journal is not None else live_send_journal()
    try:
        blocked = find_progress_blocker(j)
        if blocked:
            return {"ok": False, "reason": "send_blocked", "sent": False, "message": blocked}
        ad = ChatGPTCdpAdapter(target)
        try:
            state = ad._page_state()
            body = str(state.get("body") or "")
            pin = ad.pinned_conversation_id
            if last_assistant_has_marker(body, SEND_MARKER):
                return {"ok": True, "already": True, "sent": False, "pin": pin}
            if state.get("streaming"):
                return {"ok": False, "reason": "busy", "sent": False, "pin": pin}
            if parse_chatgpt_assistant_turns(body):
                return {
                    "ok": False,
                    "already": False,
                    "sent": False,
                    "reason": "last_assistant_unmarked",
                    "pin": pin,
                    "message": LAST_UNMARKED,
                }
            draft = str(state.get("draft") or state.get("composerDraft") or "").strip()
            if draft:
                return {
                    "ok": False,
                    "reason": "composer_draft",
                    "draft": draft[:80],
                    "message": "Bridge test composer has a draft — clear it or send manually",
                }
            blocked = find_progress_blocker(j)
            if blocked:
                return {
                    "ok": False,
                    "reason": "send_blocked",
                    "sent": False,
                    "message": blocked,
                }
            outcome = durable_paste_and_send(
                ad,
                seed_text,
                action="prep.chatgpt_seed",
                journal=j,
            )
            if outcome.blocked:
                return {
                    "ok": False,
                    "reason": "send_blocked",
                    "sent": False,
                    "message": outcome.message,
                }
            if outcome.uncertain:
                return {
                    "ok": False,
                    "reason": "send_uncertain",
                    "sent": False,
                    "pin": ad.pinned_conversation_id,
                    "message": outcome.message or "ChatGPT seed send uncertain",
                }
            return {"ok": True, "already": False, "sent": True, "pin": ad.pinned_conversation_id}
        except AdapterAmbiguity as exc:
            return {"ok": False, "reason": "ambiguity", "message": str(exc)}
        finally:
            ad.close()
    finally:
        if journal is None:
            j.close()


def _run_prep(
    *,
    switch_cursor_agent: bool = True,
    send_chatgpt_seed: bool = True,
    send_cursor_seed: bool = False,
    journal: SendJournal | None = None,
) -> PrepReport:
    """
    Diagnose + safe actions. Does not start the bridge loop.
    Cursor switch skipped if busy-other-agent.
    ChatGPT seed only on Bridge test title.
    Cursor seed default off (needs agent selected + IDLE; optional).
    """
    j = journal if journal is not None else live_send_journal()
    blocked_msg = find_progress_blocker(j)
    if blocked_msg:
        return PrepReport(ok=False, blockers=[blocked_msg])
    rep = diagnose_pin_prep()
    if not rep.chrome_ok or not rep.cursor_cdp_ok:
        return rep

    cursor_seed_uncertain = False

    # Cursor switch
    if switch_cursor_agent and rep.cursor_agent and rep.cursor_agent.get("find", {}).get("found"):
        interrupt = any("refusing auto-switch" in b for b in rep.blockers)
        if interrupt:
            rep.notes.append("Skipped Cursor agent switch — busy other agent")
        else:
            wbs = list_cursor_workbenches(9226)
            wb = next((w for w in wbs if "agent" in w.title.lower()), wbs[0])
            ad = CursorCdpAdapter(wb)
            try:
                sel = select_cursor_agent_safe(ad, BRIDGE_CURSOR_AGENT, journal=j)
                rep.actions_done.append(f"cursor_select:{sel}")
                if not sel.get("ok"):
                    rep.blockers.append(sel.get("message") or sel.get("reason") or "cursor select failed")
                else:
                    rep.notes.append(
                        "Cursor on Bridge test protocol"
                        + (" (already)" if sel.get("already") else " (clicked)")
                    )
                    # refresh blockers related to switch
                    rep.blockers = [
                        b
                        for b in rep.blockers
                        if "auto-switch" not in b and "coding agent" not in b.lower()
                    ]
                    if send_cursor_seed and not ad.is_generating():
                        try:
                            last = ""
                            try:
                                last = ad.copy_last_response()
                            except AdapterAmbiguity:
                                last = ""
                            if last.strip() != "BRIDGE_READY" and SEND_MARKER not in last:
                                outcome = durable_paste_and_send(
                                    ad,
                                    CURSOR_SEED,
                                    action="prep.cursor_seed",
                                    journal=j,
                                )
                                if outcome.blocked:
                                    rep.blockers.append(outcome.message)
                                    rep.ok = False
                                    return rep
                                if outcome.uncertain:
                                    rep.blockers.append(
                                        outcome.message or "Cursor seed send uncertain"
                                    )
                                    cursor_seed_uncertain = True
                                    rep.actions_done.append("cursor_seed_uncertain")
                                else:
                                    rep.actions_done.append("cursor_seed_sent")
                                    rep.notes.append(
                                        "Cursor seed sent (wait for BRIDGE_READY)"
                                    )
                            else:
                                rep.notes.append("Cursor already has READY/SEND reply")
                        except AdapterAmbiguity as exc:
                            rep.blockers.append(f"Cursor seed: {exc}")
                            cursor_seed_uncertain = True
            finally:
                ad.close()

    if cursor_seed_uncertain:
        rep.ok = False
        return rep

    if send_chatgpt_seed:
        cg = find_bridge_chatgpt(9222)
        if cg:
            seed = ensure_chatgpt_bridge_seed(cg, journal=j)
            rep.actions_done.append(f"chatgpt_seed:{seed}")
            if seed.get("ok"):
                if seed.get("already"):
                    rep.notes.append("ChatGPT already has [[BRIDGE:SEND]]")
                else:
                    rep.notes.append("ChatGPT seed sent to Bridge test — wait for reply with SEND")
                rep.blockers = [b for b in rep.blockers if "[[BRIDGE:SEND]]" not in b]
            else:
                reason = seed.get("reason") or ""
                if reason in ("send_blocked", "send_uncertain"):
                    rep.blockers.append(seed.get("message") or reason)
                    rep.ok = False
                    return rep
                else:
                    rep.blockers.append(
                        seed.get("message") or f"ChatGPT seed failed: {reason}"
                    )

    # Re-diagnose lightly
    final = diagnose_pin_prep()
    # merge notes/actions
    final.notes = rep.notes + final.notes
    final.actions_done = rep.actions_done
    final.blockers = list(dict.fromkeys(final.blockers + [
        b for b in rep.blockers if b not in final.blockers
    ]))
    # ready if CDP + bridge chat + no interrupt + has send (or seed just sent — may still wait)
    has_send = bool((final.chatgpt or {}).get("has_send"))
    interrupt = any("refusing auto-switch" in b or "interrupt" in b.lower() for b in final.blockers)
    journal_block = find_progress_blocker(j)
    if journal_block:
        final.blockers.append(journal_block)
    final.ok = (
        final.chrome_ok
        and final.cursor_cdp_ok
        and final.chatgpt is not None
        and not interrupt
        and has_send
        and not any("BUSY" in b for b in final.blockers)
        and journal_block is None
        and not final.blockers
    )
    if not has_send and any("seed sent" in n.lower() for n in final.notes):
        final.notes.append("Wait for ChatGPT to finish seed reply, then Refresh / Prep again")
    return final


def run_prep(
    *, switch_cursor_agent: bool = True, send_chatgpt_seed: bool = True,
    send_cursor_seed: bool = False, journal: SendJournal | None = None,
) -> PrepReport:
    """Prepare using one shared durable journal; never start the relay loop."""
    j = journal if journal is not None else live_send_journal()
    try:
        return _run_prep(switch_cursor_agent=switch_cursor_agent,
            send_chatgpt_seed=send_chatgpt_seed, send_cursor_seed=send_cursor_seed, journal=j)
    finally:
        if journal is None:
            j.close()
