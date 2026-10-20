"""Targeted send probe: Cursor Send Now + ChatGPT mobile composer. No OS input."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_REFUSE = (
    "Raw CDP submit in tools/cdp_probe_send.py is disabled. "
    "Use adapter paths with the durable send journal "
    "(bridge.prep_pin_live, tools.smoke_send, tools.run_live_test). "
    "Read-only probes: tools/cdp_probe_dom.py, diagnose_pin_prep."
)


def main() -> None:
    print(_REFUSE, file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()
