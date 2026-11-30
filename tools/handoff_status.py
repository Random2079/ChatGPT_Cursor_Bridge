"""Read-only status of the Chrome-extension auto-transfer source.

Prints a single, honest picture of the extension handoff chain without touching
the browser, the inbox, the dedup ledger, the selected source, or any send gate.
It opens SQLite read-only (mode=ro), reads JSON files, and queries HKCU for the
Native Messaging registration. It never writes, never delivers, never arms.

Usage:
    python tools/handoff_status.py
    python tools/handoff_status.py --json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_INSTALL = _ROOT / "work" / "chrome-handoff-install"
_CONFIG = _INSTALL / "config.json"
_NATIVE_MANIFEST = _INSTALL / "native-host.json"
_HOST_NAME = "com.bridge.experimental_handoff"
# bridge_gate.dispatch_once refuses an event older than this at delivery time.
_AGE_LIMIT_MS = 15000


def _load_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _backend() -> dict:
    """Is a Bridge launcher process alive? Read-only process listing (best effort)."""
    import subprocess

    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | "
             "Where-Object { $_.CommandLine -match 'launch_react_r2|desktop_main' } | "
             "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=12,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return dict(checked=False, pids=[])
    if not out:
        return dict(checked=True, pids=[])
    data = json.loads(out)
    rows = data if isinstance(data, list) else [data]
    return dict(checked=True, pids=[int(r.get("ProcessId")) for r in rows if r.get("ProcessId")])


def _selected_source() -> dict:
    """The backend reads transfer_source.json from its service data_dir (the state dir)."""
    import tempfile

    candidates = [
        Path(tempfile.gettempdir()) / "Bridge-React-R2-hello" / "state" / "transfer_source.json",
        Path(tempfile.gettempdir()) / "Bridge-React-R2-hello" / "transfer_source.json",
    ]
    for path in candidates:
        data = _load_json(path)
        if isinstance(data, dict) and data.get("source"):
            return dict(path=str(path), source=data.get("source"))
    return dict(path=None, source="reserve (default; no transfer_source.json found)")


def _registry() -> dict:
    try:
        import winreg
    except ImportError:
        return dict(checked=False)
    key = r"Software\Google\Chrome\NativeMessagingHosts\\" + _HOST_NAME
    for root in (winreg.HKEY_CURRENT_USER,):
        try:
            with winreg.OpenKey(root, r"Software\Google\Chrome\NativeMessagingHosts\\" + _HOST_NAME) as handle:
                value, _ = winreg.QueryValueEx(handle, None)
                return dict(checked=True, registered=True, manifest_path=value)
        except OSError:
            continue
    return dict(checked=True, registered=False, manifest_path=None)


def _inbox(config: dict | None) -> dict:
    empty = dict(opened=False, recording=False, pin=None, doc=None,
                 counts={}, events=[], total=0, archived=0, full=False)
    if not isinstance(config, dict):
        return empty
    inbox = config.get("inbox")
    if not isinstance(inbox, str) or not Path(inbox).is_file():
        return empty
    db = None
    try:
        db = sqlite3.connect(f"file:{Path(inbox).as_posix()}?mode=ro", uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        source = db.execute("SELECT pin, doc, lease FROM source WHERE id=1").fetchone()
        counts = {r["state"]: r["n"] for r in db.execute(
            "SELECT state, COUNT(*) AS n FROM events GROUP BY state")}
        total = db.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]
        archived = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            archived = db.execute("SELECT COUNT(*) FROM events_archive").fetchone()[0]
        now_ms = int(time.time() * 1000)
        events = []
        for r in db.execute("SELECT pin, response_id, state, envelope FROM events ORDER BY id"):
            env = {}
            try:
                env = json.loads(r["envelope"])
            except (ValueError, TypeError):
                env = {}
            native_ms = env.get("native_received_at_ms")
            age = (now_ms - native_ms) if isinstance(native_ms, int) else None
            events.append(dict(
                response_id=r["response_id"], state=r["state"],
                transition=env.get("transition"), complete=env.get("complete"),
                completed_at_ms=env.get("completed_at_ms"),
                detected_at_ms=env.get("detected_at_ms"),
                native_received_at_ms=native_ms,
                age_ms=age,
                dispatch_age_ok=(age is not None and age <= _AGE_LIMIT_MS),
            ))
    except sqlite3.Error as exc:
        return dict(empty, opened=False, error=type(exc).__name__)
    finally:
        if db is not None:
            db.close()
    recording = bool(source and source["lease"])
    return dict(
        opened=True,
        recording=recording,
        pin=(source["pin"] if source else None),
        doc=(source["doc"] if source else None),
        counts=counts, total=total, archived=archived, full=total >= 128, events=events,
    )


def _ledger() -> dict:
    import tempfile

    path = Path(tempfile.gettempdir()) / "Bridge-React-R2-hello" / "state" / "delivery_seen.json"
    data = _load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("pins"), dict):
        return dict(path=str(path), exists=path.is_file(), per_pin={})
    return dict(path=str(path), exists=True,
                per_pin={pin: len(ids) for pin, ids in data["pins"].items() if isinstance(ids, list)})


def collect() -> dict:
    config = _load_json(_CONFIG)
    manifest = _load_json(_NATIVE_MANIFEST)
    inbox = _inbox(config)
    source = _selected_source()
    registry = _registry()
    pin = config.get("pin") if isinstance(config, dict) else None
    detection_proven = bool(inbox.get("recording") and inbox.get("pin") == pin
                            and int(inbox.get("counts", {}).get("captured", 0)) >= 1)
    return dict(
        backend=_backend(),
        selected_source=source,
        extension_installed=isinstance(config, dict),
        extension_id=(config.get("extension_id") if isinstance(config, dict) else None),
        config_pin=pin,
        native_registered=registry,
        native_manifest_matches=bool(
            isinstance(manifest, dict) and isinstance(config, dict)
            and manifest.get("allowed_origins") == [f"chrome-extension://{config.get('extension_id')}/"]),
        inbox=inbox,
        ledger=_ledger(),
        live_detection_proven=detection_proven,
        delivery_wired=True,  # the service poll calls dispatch_once only while auto-send is armed
    )


def _render(s: dict) -> str:
    inbox = s["inbox"]
    lines = []
    lines.append("=== Bridge · Chrome extension handoff · read-only status ===")
    be = s["backend"]
    lines.append(f"Backend process      : {'running PID ' + ','.join(map(str, be['pids'])) if be.get('pids') else 'NOT found'}")
    lines.append(f"Selected source      : {s['selected_source']['source']}")
    lines.append(f"Extension installed  : {s['extension_installed']}  id={s['extension_id']}")
    lines.append(f"Config pin (GPT)     : {s['config_pin']}")
    reg = s["native_registered"]
    lines.append(f"Native registered    : {reg.get('registered')}  manifest_ok={s['native_manifest_matches']}")
    lines.append(f"Inbox opened         : {inbox['opened']}")
    lines.append(f"Recording (lease)    : {inbox['recording']}  pin={inbox['pin']}  doc={inbox['doc']}")
    lines.append(f"Inbox events         : active={inbox['total']}  archived={inbox['archived']}  "
                 f"counts={inbox['counts']}  full={inbox['full']}")
    for e in inbox["events"]:
        lines.append(f"  - {e['response_id']} state={e['state']} transition={e['transition']} "
                     f"age_ms={e['age_ms']} dispatch_age_ok={e['dispatch_age_ok']}")
    lines.append(f"Dedup ledger         : exists={s['ledger']['exists']} per_pin={s['ledger']['per_pin']}")
    lines.append("Delivery wired live  : yes, only while auto-send is armed. Disarmed poll does not touch Cursor.")
    lines.append("")
    if s["live_detection_proven"]:
        lines.append("VERDICT: LIVE DETECTION PROVEN — >=1 captured event for the recorded pin.")
    elif inbox["recording"] and inbox["pin"] == s["config_pin"]:
        lines.append("VERDICT: RECORDING, detection NOT yet proven — no captured event. "
                     "Owner must produce ONE new completed @cursor answer in the observed tab.")
    else:
        lines.append("VERDICT: NOT RECORDING the configured pin — press the extension's "
                     "'Наблюдать этот GPT-чат' in the observed tab.")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    args = parser.parse_args(argv)
    status = collect()
    print(json.dumps(status, ensure_ascii=False, indent=2) if args.json else _render(status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
