"""R2 read-only preflight: CDP / selected chat / Cursor / SEND_UNCERTAIN.

Never inserts, clicks Send, or starts ProjectLoopRunner live cycle.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cli_dispatcher.desktop_r2 import (  # noqa: E402
    DEFAULT_GOAL,
    DEFAULT_PIN_HINT,
    HELLO_ALLOWED_PATHS,
    cursor_agent_available,
    ensure_sandbox_root,
    hello_command,
    load_or_create_hello,
)
from cli_dispatcher.project_context import prepare_project  # noqa: E402
from cli_dispatcher.providers.cursor_cli import find_agent_cmd  # noqa: E402
from cli_dispatcher.session_store import SessionStore  # noqa: E402


def _cdp_probe(port: int = 9222) -> dict:
    out: dict = {"port": port}
    try:
        from bridge.cdp.launch import probe_cdp
        from bridge.cdp.client import list_targets
        from bridge.adapters.chatgpt_guard import extract_conversation_id
    except Exception as exc:  # noqa: BLE001
        out.update(cdp_ok=False, listening=False, error=f"import: {exc}")
        return out
    try:
        probe = probe_cdp(port)
    except Exception as exc:  # noqa: BLE001
        out.update(cdp_ok=False, listening=False, error=str(exc))
        return out
    out.update({k: probe.get(k) for k in ("cdp_ok", "listening", "browser", "error")})
    pins: list[str] = []
    titles: dict[str, str] = {}
    if probe.get("cdp_ok"):
        try:
            for t in list_targets(port):
                if t.get("type") != "page":
                    continue
                cid = extract_conversation_id(t.get("url") or "")
                if not cid:
                    continue
                pins.append(cid)
                titles[cid] = (t.get("title") or "")[:80]
        except Exception as exc:  # noqa: BLE001
            out["list_error"] = str(exc)
    out["open_pins"] = sorted(set(pins))
    out["titles"] = titles
    return out


def _inspect_uncertain(pin: str) -> dict:
    # Read-only look at the real Dispatcher sessions (do not mutate).
    path = Path.home() / ".cli_chat_dispatcher" / "sessions.json"
    if not path.is_file():
        return {"sessions_path": str(path), "exists": False, "state": None, "blocked_n": 0}
    store = SessionStore(path)
    op = (store._data.get("chrome_operations") or {}).get(pin) or {}
    return {
        "sessions_path": str(path),
        "exists": True,
        "state": op.get("state"),
        "blocked_n": len(op.get("blocked") or []),
        "pending_or_uncertain": op.get("state") in ("pending", "uncertain"),
        "note": "Read-only; digests not cleared; no chrome_checked.",
    }


def main() -> int:
    pin = (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PIN_HINT).strip()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 9222
    data = Path(tempfile.gettempdir()) / "Bridge-React-R2-hello-preflight"
    out: dict = {
        "mode": "r2_preflight_ro",
        "live_send": False,
        "pin": pin,
        "port": port,
    }

    root = ensure_sandbox_root(data)
    project = load_or_create_hello(root)
    out["sandbox"] = str(root)
    out["project"] = str(project)
    out["hello_exists"] = (project / "hello_dispatcher.txt").exists()
    out["check_script_ok"] = (project / "check_result.py").is_file()

    out["cdp"] = _cdp_probe(port)
    out["pin_open"] = pin in (out["cdp"].get("open_pins") or [])
    out["pin_title"] = (out["cdp"].get("titles") or {}).get(pin)

    agent = find_agent_cmd()
    out["cursor"] = {
        "available": cursor_agent_available(),
        "cmd": agent,
    }

    out["send_uncertain"] = _inspect_uncertain(pin)

    prev = prepare_project(
        project,
        DEFAULT_GOAL,
        pin,
        hello_command(),
        list(HELLO_ALLOWED_PATHS),
    )
    out["preview"] = {
        "error": prev.error,
        "secrets": prev.secrets_detected,
        "omissions": len(prev.omissions),
        "chars": len(prev.payload or ""),
        "allowed_paths": list(prev.allowed_paths),
        "content_hash": prev.content_hash,
    }

    blockers = []
    if not out["cdp"].get("cdp_ok"):
        blockers.append("cdp_down")
    if not out["pin_open"]:
        blockers.append("pin_not_open_in_chrome")
    if out["send_uncertain"].get("pending_or_uncertain"):
        blockers.append("SEND_UNCERTAIN_or_pending")
    if not out["cursor"]["available"]:
        blockers.append("cursor_agent_missing")
    if out["hello_exists"]:
        blockers.append("hello_already_exists")
    if prev.error or prev.secrets_detected:
        blockers.append("preview_blocked")

    out["blockers"] = blockers
    out["go"] = len(blockers) == 0
    out["next_user_action_if_go"] = (
        "Явно написать в чат: «да, Live Send» / «можно отправлять». Затем в React R2 UI: "
        "выбрать disposable hello → цель → Начать работу → просмотреть preview → "
        "Подтвердить и запустить. До этой фразы Send/insert запрещены."
    )
    out["next_user_action_if_nogo"] = (
        "Снять блокеры без Send: открыть тестовый чат в Chrome с CDP :9222, "
        "проверить uncertain вручную в браузере (не повторять payload), убедиться что "
        "cursor-agent в PATH, удалить stale hello_dispatcher.txt только в disposable sandbox."
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["go"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
