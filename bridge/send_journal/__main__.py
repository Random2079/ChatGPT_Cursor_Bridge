"""Inspect/resolve the journal locally. Neither command sends or retries messages."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from bridge.send_journal.store import JournalError, ManualOutcome, SendJournal, format_operation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bridge send journal: inspection and manual resolution")
    parser.add_argument("--journal", type=Path, help="Explicit journal path (default: this installation's work/)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    inspect = sub.add_parser("inspect", help="Inspect preserved source, payload, and operation state")
    inspect.add_argument("operation_id", nargs="?")
    inspect.add_argument("--json", action="store_true", help="Full records, including exact source and payload")
    resolve = sub.add_parser("resolve", help="Resolve only after manual inspection; never retry")
    resolve.add_argument("operation_id")
    resolve.add_argument("--outcome", required=True, choices=[o.value for o in ManualOutcome])
    resolve.add_argument("--note", required=True, help="Non-empty note recording the manual check")
    args = parser.parse_args(argv)
    journal = SendJournal(args.journal)
    try:
        if args.cmd == "inspect":
            rows = journal.inspect_operations(args.operation_id)
            if args.json:
                print(json.dumps([asdict(rec) for rec in rows], indent=2))
            else:
                for rec in rows:
                    print(format_operation(rec))
                    print("---")
            return 0 if rows else 1
        record = journal.manual_resolve(args.operation_id, ManualOutcome(args.outcome), args.note)
        print(format_operation(record))
        print("Resolved by manual inspection. No send/retry, no bridge OK. Original message remains blocked.")
        return 0
    except JournalError as exc:
        print(f"SEND_BLOCKED: {exc}", file=sys.stderr)
        return 2
    finally:
        journal.close()


if __name__ == "__main__":
    raise SystemExit(main())
