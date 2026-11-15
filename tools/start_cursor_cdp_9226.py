"""Safe Cursor CDP helper for Auto Transfer (:9226).

Never kills Cursor. Never sends messages. Never arms Live Send.

Usage:
  python tools/start_cursor_cdp_9226.py           # diagnose only
  python tools/start_cursor_cdp_9226.py --start   # start ONLY if no Cursor process exists

If Cursor is already running without CDP, close it yourself (save work), then --start.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridge.cdp.launch import (  # noqa: E402
    CURSOR_PORT,
    diagnose_cursor,
    start_cursor_with_cdp,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose / start Cursor with CDP :9226")
    parser.add_argument(
        "--start",
        action="store_true",
        help="Start Cursor with --remote-debugging-port=9226 only if no Cursor is running",
    )
    args = parser.parse_args()

    diag = diagnose_cursor(CURSOR_PORT)
    print(json.dumps({"diagnose": diag}, ensure_ascii=False, indent=2))

    if not args.start:
        if diag.get("state") == "ready":
            return 0
        return 2 if diag.get("action") else 1

    if diag.get("state") == "ready":
        print(json.dumps({"start": {"already": True, "cdp_ok": True, "port": CURSOR_PORT}}, ensure_ascii=False))
        return 0

    result = start_cursor_with_cdp(port=CURSOR_PORT, log=lambda m: print(m, flush=True))
    print(json.dumps({"start": result}, ensure_ascii=False, indent=2))
    if result.get("cdp_ok"):
        return 0
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
