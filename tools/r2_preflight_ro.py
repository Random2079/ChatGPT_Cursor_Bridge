"""R2 read-only preflight: CDP / selected chat / Cursor / SEND_UNCERTAIN.

Never inserts, clicks Send, or starts ProjectLoopRunner live cycle.
Uses the SAME default --data-dir as desktop_main (no separate -preflight sandbox).
GO (infra) is separate from live authorization (always disarmed here).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cli_dispatcher.desktop_r2 import (  # noqa: E402
    DEFAULT_GOAL,
    DEFAULT_PIN_HINT,
    HELLO_ALLOWED_PATHS,
    cursor_agent_available,
    default_r2_data_dir,
    ensure_sandbox_root,
    hello_command,
    inspect_legacy_chrome_guard,
    load_or_create_hello,
    probe_r2_readiness,
)
from cli_dispatcher.live_send_auth import is_live_send_armed  # noqa: E402
from cli_dispatcher.project_context import prepare_project  # noqa: E402
from cli_dispatcher.providers.cursor_cli import find_agent_cmd  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pin", nargs="?", default=DEFAULT_PIN_HINT)
    parser.add_argument("port", nargs="?", type=int, default=9222)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=default_r2_data_dir(),
        help="Must match desktop_main --data-dir (default: %%TEMP%%/Bridge-React-R2-hello).",
    )
    args = parser.parse_args()
    pin = (args.pin or DEFAULT_PIN_HINT).strip()
    port = int(args.port)
    data = args.data_dir

    out: dict = {
        "mode": "r2_preflight_ro",
        "live_send": False,
        "live_send_armed": bool(is_live_send_armed()),
        "live_authorized": False,
        "pin": pin,
        "port": port,
        "data_dir": str(data.resolve()),
    }

    root = ensure_sandbox_root(data)
    project = load_or_create_hello(root)
    out["sandbox"] = str(root)
    out["project"] = str(project)
    out["hello_exists"] = (project / "hello_dispatcher.txt").exists()
    out["check_script_ok"] = (project / "check_result.py").is_file()

    readiness = probe_r2_readiness(pin=pin, port=port, use_cache=False)
    out["cdp"] = readiness.get("cdp") or {}
    out["pin_open"] = readiness.get("pin_open")
    out["pin_title"] = readiness.get("pin_title")
    out["chat"] = readiness.get("chat") or {}
    out["readiness"] = readiness.get("status")
    out["readiness_blockers"] = list(readiness.get("blockers") or [])

    agent = find_agent_cmd()
    out["cursor"] = {
        "available": cursor_agent_available(),
        "cmd": agent,
    }

    out["send_uncertain"] = inspect_legacy_chrome_guard(pin)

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

    # Infra GO blockers — independent of process arm (preflight never arms).
    infra = list(readiness.get("infra_blockers") or [])
    blockers = list(dict.fromkeys(infra))
    if "cdp_down" in infra:
        blockers.append("cdp_down")
    if not out["pin_open"]:
        blockers.append("pin_not_open_in_chrome")
    if out["send_uncertain"].get("pending_or_uncertain") or (
        out["send_uncertain"].get("blocked") and out["send_uncertain"].get("ok")
    ):
        blockers.append("SEND_UNCERTAIN_or_pending")
    if not out["send_uncertain"].get("ok", True):
        blockers.append("legacy_sessions_invalid")
    if not out["cursor"]["available"]:
        blockers.append("cursor_agent_missing")
    if out["hello_exists"]:
        blockers.append("hello_already_exists")
    if prev.error or prev.secrets_detected:
        blockers.append("preview_blocked")

    blockers = list(dict.fromkeys(blockers))
    out["blockers"] = blockers
    out["go"] = len(blockers) == 0
    out["live_authorized"] = False  # preflight never authorizes send
    out["next_user_action_if_go"] = (
        "Infra GO ≠ Live Send. Для реальной отправки нужен отдельный owner arm "
        "(в том же процессе Python, где будет запущен desktop_main) "
        "и явная фраза в чат. До arm: UI только preview/DISARMED."
    )
    out["next_user_action_if_nogo"] = (
        "Снять блокеры без Send: открыть тестовый чат в Chrome с CDP :9222, "
        "проверить uncertain вручную в браузере (не повторять payload), убедиться что "
        "cursor-agent в PATH. Тот же --data-dir что у desktop_main; hello не пересоздавать."
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["go"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
