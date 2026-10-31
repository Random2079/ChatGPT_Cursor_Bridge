"""Process-local Live Send authorization for R2 real providers.

Default DISARMED. Explicit owner CLI/Python opt-in only — never a React RPC.
Resets on process restart. Separate from preview confirmation.
"""
from __future__ import annotations

import argparse
import sys

CONFIRM_PHRASE = "OWNER_ALLOWS_LIVE_SEND"

_armed: bool = False
_reason: str = ""


def is_live_send_armed() -> bool:
    return bool(_armed)


def arm_live_send(*, confirm_phrase: str, reason: str = "") -> None:
    """Opt-in for future owner approval. Not called by launchers/UI."""
    global _armed, _reason
    if (confirm_phrase or "").strip() != CONFIRM_PHRASE:
        raise ValueError(
            "Live Send arming refused: нужен точный confirm_phrase="
            f"{CONFIRM_PHRASE!r} (не preview, не React RPC)."
        )
    _armed = True
    _reason = (reason or "").strip()[:200]


def disarm_live_send() -> None:
    global _armed, _reason
    _armed = False
    _reason = ""


def require_live_send_armed(*, action: str = "send") -> None:
    if not _armed:
        raise RuntimeError(
            f"Live Send DISARMED — отказ {action} до явного owner arm "
            "в том же процессе Python, где запускается R2."
        )


def status_dict() -> dict:
    return {
        "live_send_armed": bool(_armed),
        "reason": _reason,
        "confirm_phrase_required": CONFIRM_PHRASE,
        "note": "Process-local; resets on restart; not exposed via DesktopApi.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Show armed flag (default false).")
    arm_p = sub.add_parser("arm", help="Owner opt-in for this process only.")
    arm_p.add_argument("--confirm", required=True, help=f"Must be {CONFIRM_PHRASE}")
    arm_p.add_argument("--reason", default="cli")
    sub.add_parser("disarm", help="Clear armed flag.")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        print(status_dict())
        return 0
    if args.cmd == "arm":
        arm_live_send(confirm_phrase=args.confirm, reason=args.reason)
        print(status_dict())
        print("This CLI process exits now; it does not arm any other running R2 process.")
        return 0
    disarm_live_send()
    print(status_dict())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
