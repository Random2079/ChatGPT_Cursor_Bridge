"""Run headless mock bridge (max 3 relays)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.adapters.simple_mock import demo_pair_limit3
from bridge.engine import BridgeEngine, BridgeState
from bridge.logging_util import BridgeLogger
from bridge.mock_journal import open_isolated_mock_journal
from bridge.safety import SafetyConfig


def main() -> None:
    a, b = demo_pair_limit3()
    journal_path, journal = open_isolated_mock_journal()
    print(f"mock journal: {journal_path}")
    lines: list[str] = []
    engine = BridgeEngine(
        a,
        b,
        safety=SafetyConfig(
            max_relays=3,
            settle_seconds=0.05,
            poll_interval_seconds=0.05,
            generate_timeout_seconds=10,
        ),
        logger=BridgeLogger(on_line=lambda x: (lines.append(x), print(x))),
        send_journal=journal,
    )
    engine.start()
    deadline = time.time() + 10
    while time.time() < deadline and engine.state not in (BridgeState.STOPPED,):
        if engine.state == BridgeState.PAUSED and engine.relays >= 1:
            # auto-stop paused mock at end of useful run
            if any("STOP_MARKER" in x or "LIMIT" in x or "DEDUP" in x for x in lines):
                engine.stop(reason="mock finished")
                break
        time.sleep(0.05)
    if engine.state != BridgeState.STOPPED:
        engine.stop(reason="timeout")
    engine.join(2)
    print("---")
    print(f"relays={engine.relays} dupes={engine.dupes_blocked} echoes={engine.echoes_skipped}")
    print(f"state={engine.state.name}")


if __name__ == "__main__":
    main()
