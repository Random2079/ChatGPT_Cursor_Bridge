"""
Short live CDP bridge test — ONE round trip (ChatGPT → Cursor → ChatGPT, max_relays=2).

Requires Chrome :9222 and Cursor :9226.
Opens a NEW ChatGPT chat + NEW Cursor Agent, then runs the bridge once.
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.cdp_cursor import CursorCdpAdapter
from bridge.cdp.client import SyncCdp, list_targets
from bridge.cdp.discover import list_chatgpt_chats, list_chatgpt_home, list_cursor_workbenches
from bridge.engine import BridgeEngine, BridgeState
from bridge.fg_guard import FgGuard
from bridge.logging_util import BridgeLogger
from bridge.idle_diag import IdleWaitDiag, adapter_idle_evidence
from bridge.markers import SEND_MARKER, STOP_MARKER
from bridge.durable_submit import durable_paste_and_send, find_progress_blocker, live_send_journal
from bridge.safety import SafetyConfig

SEED_TIMEOUT_S = 90.0
BOOTSTRAP_REPLY_TIMEOUT_S = 120.0
BRIDGE_LOOP_TIMEOUT_S = 300.0
MAX_RELAYS = 2

USER_BOOTSTRAP = f"""[BRIDGE TEST ONLY — not a work task]
Reply with exactly one short sentence: test ping 1
Then on its own line write {SEND_MARKER}
Do not use tools. Do not edit files. Do not run commands.
"""

CURSOR_HINT = f"""[BRIDGE TEST ONLY — not a work task]
First reply with exactly: BRIDGE_READY
(Do not put bridge markers on that first reply.)

Afterwards, whenever a new user message arrives from the bridge:
- Answer with one short sentence like "test pong 1"
- End with {SEND_MARKER} on its own line
No tools, no file edits, no shell, no git.
"""

_NEW_CHAT_JS = r"""
(() => {
  const links = [...document.querySelectorAll('a')];
  const a = links.find(el => {
    const t = (el.innerText || '').trim();
    const h = el.getAttribute('href') || '';
    return t === 'Новый чат' || t === 'New chat' || h === '/' || h.endsWith('/#');
  });
  if (a) { a.click(); return { ok: true, method: 'link', text: (a.innerText||'').trim() }; }
  const btn = [...document.querySelectorAll('button')].find(b => /новый чат|new chat/i.test(b.innerText||''));
  if (btn) { btn.click(); return { ok: true, method: 'button' }; }
  return { ok: false, reason: 'new chat control not found' };
})()
"""


class LiveTestSetupError(RuntimeError):
    def __init__(self, stage: str, reason: str, evidence: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason
        self.evidence = evidence or {}


def write_live_report(report: dict[str, Any]) -> Path:
    out = ROOT / "tools" / "live_test_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def wait_cursor_seed_ready(
    cursor: CursorCdpAdapter,
    *,
    timeout_s: float = SEED_TIMEOUT_S,
    poll_s: float = 0.8,
) -> dict[str, Any]:
    """Wait until Cursor finished seed reply (BRIDGE_READY) and is idle."""
    deadline = time.monotonic() + timeout_s
    saw_busy = False
    last_ev: dict[str, Any] = {}
    diag = IdleWaitDiag(cursor.name, BridgeLogger(), phase="cursor_seed")
    while time.monotonic() < deadline:
        busy = cursor.is_generating()
        last_ev = adapter_idle_evidence(cursor) or last_ev
        diag.tick(busy, last_ev)
        if busy:
            saw_busy = True
            time.sleep(poll_s)
            continue
        time.sleep(1.0)
        try:
            raw = cursor.copy_last_response()
        except Exception as exc:
            last_ev = {"copy_error": str(exc)}
            time.sleep(poll_s)
            continue
        if raw.strip() == "BRIDGE_READY":
            ev = {}
            if hasattr(cursor, "idle_evidence"):
                try:
                    ev = cursor.idle_evidence()
                except Exception as exc:  # noqa: BLE001
                    ev = {"idle_evidence_error": str(exc)}
            if cursor.is_generating():
                time.sleep(poll_s)
                continue
            return {"seed_text_preview": raw[:200], "idle_evidence": ev}
        last_ev = {**last_ev, "last_preview": raw[:200]}
        time.sleep(poll_s)
    raise LiveTestSetupError(
        "cursor_seed",
        f"Cursor seed did not reach BRIDGE_READY + idle within {timeout_s}s; " + (
            diag.timeout_message(True) if busy else "idle_without_expected_seed_reply"
        ),
        {"saw_busy": saw_busy, **last_ev},
    )


def open_fresh_chatgpt_home_ws() -> str:
    blocked = find_progress_blocker()
    if blocked:
        raise LiveTestSetupError("chatgpt_home", blocked, {})
    homes = list_chatgpt_home(9222)
    if homes:
        return homes[0].ws_url

    from bridge.cdp.client import browser_ws_url

    browser = SyncCdp(browser_ws_url(9222), enable_runtime=False)
    try:
        browser.call(
            "Target.createTarget",
            {"url": "https://chatgpt.com/", "background": True},
        )
    finally:
        browser.close()
    time.sleep(3)
    homes = list_chatgpt_home(9222)
    if homes:
        return homes[0].ws_url

    raise LiveTestSetupError("chatgpt_home", "No logged-in ChatGPT tab on :9222", {})


def ensure_chatgpt_conversation() -> object:
    from bridge.cdp.discover import ChatTarget

    ws = open_fresh_chatgpt_home_ws()
    return ChatTarget(
        port=9222,
        target_id="pending",
        title="ChatGPT (home)",
        url="https://chatgpt.com/",
        ws_url=ws,
        kind="chatgpt_home",
    )


def open_fresh_cursor() -> CursorCdpAdapter:
    blocked = find_progress_blocker()
    if blocked:
        raise LiveTestSetupError("cursor_prepare", blocked, {})
    wbs = list_cursor_workbenches(9226)
    if not wbs:
        raise LiveTestSetupError("cursor_workbench", "No Cursor workbench on :9226", {})
    wb = next((w for w in wbs if "agent" in w.title.lower()), wbs[0])
    adapter = CursorCdpAdapter(wb)
    try:
        adapter.open_new_agent()
    except Exception as exc:
        adapter.close()
        raise LiveTestSetupError("cursor_new_agent", f"New Agent failed: {exc}", {}) from exc
    return adapter


def main() -> None:
    lines: list[str] = []
    report: dict[str, Any] = {
        "relays": 0,
        "max_relays": MAX_RELAYS,
        "stage": "init",
        "ok": False,
        "log": lines,
    }
    chatgpt: ChatGPTCdpAdapter | None = None
    cursor: CursorCdpAdapter | None = None
    engine: BridgeEngine | None = None
    journal = None
    exit_code = 0

    try:
        blocked = find_progress_blocker()
        if blocked:
            raise LiveTestSetupError("init", blocked, {})

        print("FG baseline…")
        fg = FgGuard()
        print("baseline:", fg.baseline.title)
        report["fg_baseline"] = fg.baseline.title
        journal = live_send_journal()

        report["stage"] = "cursor_prepare"
        print("Prepare Cursor New Agent…")
        cursor = open_fresh_cursor()
        print("opened New Agent")

        def on_fg(step: str) -> None:
            if not fg.check(step):
                msg = fg.events[-1]
                lines.append(f"FG_CHANGE | {msg}")
                print("FG_CHANGE", msg)

        report["stage"] = "cursor_seed"
        print("Seed Cursor with test rules…")
        on_fg("seed_cursor")
        seed_out = durable_paste_and_send(
            cursor,
            CURSOR_HINT,
            action="runner.cursor_seed",
            journal=journal,
            fg_guard=fg,
            fg_step="seed_cursor",
        )
        if seed_out.blocked or seed_out.uncertain:
            raise LiveTestSetupError(
                "cursor_seed",
                seed_out.message or "cursor seed blocked",
                {"operation_id": seed_out.operation_id},
            )
        seed_ev = wait_cursor_seed_ready(cursor)
        lines.append(f"SEED_OK | {json.dumps(seed_ev, ensure_ascii=False)[:300]}")
        print("Cursor seed OK")

        report["stage"] = "chatgpt_prepare"
        print("Prepare ChatGPT test chat…")
        pending = ensure_chatgpt_conversation()
        chatgpt = ChatGPTCdpAdapter(pending, require_conversation=False)

        report["stage"] = "chatgpt_bootstrap"
        print("Bootstrap ChatGPT user message…")
        on_fg("bootstrap_chatgpt")
        before_ids = {c.target_id for c in list_chatgpt_chats(9222)}
        before_urls = {c.url for c in list_chatgpt_chats(9222)}
        boot_out = durable_paste_and_send(
            chatgpt,
            USER_BOOTSTRAP,
            action="runner.chatgpt_bootstrap",
            journal=journal,
            fg_guard=fg,
            fg_step="bootstrap_chatgpt",
        )
        if boot_out.blocked or boot_out.uncertain:
            raise LiveTestSetupError(
                "chatgpt_bootstrap",
                boot_out.message or "chatgpt bootstrap blocked",
                {"operation_id": boot_out.operation_id},
            )
        print("bootstrap send accepted")

        report["stage"] = "chatgpt_rebind"
        print("Wait /c/ conversation target…")
        chat = None
        deadline_c = time.time() + 45
        while time.time() < deadline_c:
            chats = list_chatgpt_chats(9222)
            for c in chats:
                if c.ws_url == pending.ws_url:
                    chat = c
                    break
            if chat:
                break
            time.sleep(1)
        if chat is None:
            raise LiveTestSetupError(
                "chatgpt_rebind",
                "no /c/ chat after bootstrap",
                {"existing": [(c.title, c.url) for c in list_chatgpt_chats(9222)][:8]},
            )
        print("Rebind ChatGPT →", chat.title, chat.url)
        chatgpt.rebind(chat)

        report["stage"] = "chatgpt_first_reply"
        print("Wait ChatGPT first SEND…")
        ready = False
        deadline = time.time() + BOOTSTRAP_REPLY_TIMEOUT_S
        while time.time() < deadline:
            on_fg("wait_chatgpt")
            if chatgpt.is_generating():
                time.sleep(1)
                continue
            try:
                raw = chatgpt.copy_last_response()
            except Exception:
                time.sleep(1)
                continue
            if SEND_MARKER in raw or STOP_MARKER in raw:
                print("ChatGPT ready:", raw[:200].replace("\n", " "))
                ready = True
                break
            time.sleep(1)
        if not ready:
            raise LiveTestSetupError("chatgpt_first_reply", "ChatGPT did not produce a marked reply in time", {})

        report["stage"] = "bridge_loop"
        fg = FgGuard()
        print("FG baseline for bridge loop:", fg.baseline.title)
        lines.append(f"FG_BASELINE_BRIDGE | {fg.baseline.title}")

        logger = BridgeLogger(on_line=lambda x: (lines.append(x), print(x)))
        engine = BridgeEngine(
            chatgpt,
            cursor,
            safety=SafetyConfig(
                max_relays=MAX_RELAYS,
                settle_seconds=2.0,
                poll_interval_seconds=1.0,
                generate_timeout_seconds=180,
            ),
            logger=logger,
            on_fg_check=on_fg,
        )
        engine.start(bootstrap_from_source=True)

        deadline = time.time() + BRIDGE_LOOP_TIMEOUT_S
        while time.time() < deadline and engine.state not in (BridgeState.STOPPED,):
            if engine.state == BridgeState.PAUSED:
                engine.stop(reason="paused during live test")
                lines.append("ABORT | paused")
                print("PAUSED — abort for report")
                break
            time.sleep(0.5)

        if engine.state != BridgeState.STOPPED:
            engine.stop(reason="live test timeout")
        engine.join(5)

        report.update(
            {
                "relays": engine.relays,
                "dupes_blocked": engine.dupes_blocked,
                "echoes_skipped": engine.echoes_skipped,
                "fg_changed": fg.changed,
                "fg_events": fg.events,
                "state": engine.state.name,
                "ok": engine.relays == MAX_RELAYS and engine.state == BridgeState.STOPPED and not fg.changed,
            }
        )
        report["stage"] = "done"
        if not report["ok"]:
            exit_code = 2

    except LiveTestSetupError as exc:
        exit_code = 2
        report["stage"] = exc.stage
        report["reason"] = exc.reason
        report["evidence"] = exc.evidence
        lines.append(f"SETUP_FAIL | {exc.stage}: {exc.reason}")
        print("SETUP_FAIL", exc.stage, exc.reason, exc.evidence)
    except Exception as exc:
        exit_code = 3
        report["stage"] = report.get("stage", "error")
        report["reason"] = str(exc)
        lines.append(f"ERROR | {exc}")
        traceback.print_exc()
    finally:
        if engine and engine.state != BridgeState.STOPPED:
            engine.stop(reason="cleanup")
            engine.join(5)
        report["log"] = lines[-60:]
        out = write_live_report(report)
        print("--- REPORT ---")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if engine:
            try:
                engine.stop(reason="cleanup")
            except Exception:  # noqa: BLE001
                pass
        if chatgpt:
            chatgpt.close()
        if cursor:
            cursor.close()
        if journal is not None:
            journal.close()

    if exit_code:
        sys.exit(exit_code)


if __name__ == "__main__":
    main()
