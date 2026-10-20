"""Safe smoke: one short Codex turn, then one Cursor ask. No Chrome / no Bridge DB."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli_dispatcher.providers.codex_cli import CodexCliProvider, find_codex_exe
from cli_dispatcher.providers.cursor_cli import CursorCliProvider, find_agent_cmd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=("codex", "cursor", "both"), default="both")
    ap.add_argument("--prompt", default="Reply with exactly: SMOKE_OK")
    args = ap.parse_args()

    ws = Path.home() / ".cli_chat_dispatcher" / "smoke_workspace"
    ws.mkdir(parents=True, exist_ok=True)
    ok = True

    if args.provider in ("codex", "both"):
        exe = find_codex_exe()
        print(f"[codex] exe={exe}")
        if not exe:
            print("[codex] FAIL: not found")
            ok = False
        else:
            deltas: list[str] = []
            r = CodexCliProvider(ws).send(
                args.prompt,
                session_id=None,
                on_delta=deltas.append,
                on_status=lambda s: print(f"[codex] {s}"),
            )
            print(f"[codex] session={r.session_id}")
            print(f"[codex] text={r.text[:200]!r}")
            if r.error:
                print(f"[codex] error={r.error}")
            if not (r.text or "").strip():
                print("[codex] FAIL: empty reply")
                ok = False
            else:
                print("[codex] OK")

    if args.provider in ("cursor", "both"):
        cmd = find_agent_cmd()
        print(f"[cursor] cmd={cmd}")
        if not cmd:
            print("[cursor] FAIL: not found")
            ok = False
        else:
            r = CursorCliProvider(ws).send(
                args.prompt,
                session_id=None,
                on_delta=lambda d: None,
                on_status=lambda s: print(f"[cursor] {s}"),
            )
            print(f"[cursor] session={r.session_id}")
            print(f"[cursor] text={r.text[:200]!r}")
            if r.error:
                print(f"[cursor] error={r.error}")
            if not (r.text or "").strip():
                print("[cursor] FAIL: empty reply")
                ok = False
            else:
                print("[cursor] OK")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
