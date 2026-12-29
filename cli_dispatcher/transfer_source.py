"""The only auto-transfer source is the Chrome extension. GitHub Issues is not wired."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from functools import lru_cache
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

SOURCES = ("extension",)
REPO = Path(__file__).resolve().parents[1]
TEST_EXTENSION_BUILD = REPO / 'work' / 'bimg2b' / 'extension_test' / 'build-info.json'
_EXTENSION_SOURCE = REPO / 'experiments' / 'chrome_handoff' / 'extension'
_BUILD_SOURCE_FILES = ('core.js', 'content.js', 'return_dom.js', 'worker.js', 'return_attachment_chooser.js')


@lru_cache(maxsize=20)
def _file_digest(file, mtime_ns, size):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _build_check(probe, primary_id):
    try:
        expected = json.loads(TEST_EXTENSION_BUILD.read_text(encoding='utf-8'))
        if not isinstance(expected, dict) or not expected.get('version') or not expected.get('build'):
            return None
        sources = expected.get('source_files') or {}
        for name in _BUILD_SOURCE_FILES:
            if name in sources:
                file = _EXTENSION_SOURCE / name
                stat = file.stat()
                if _file_digest(file, stat.st_mtime_ns, stat.st_size) != sources[name]:
                    return dict(state='source_changed', warning='Исходники тестового расширения изменились. Пересоберите пакет B-IMG.')
    except (OSError, ValueError, TypeError):
        return None
    fields = dict(expected_version=expected['version'], expected_build=expected['build'])
    if probe:
        fields.update(version=probe['version'], build=probe['build'], chooser_loaded=bool(probe['chooser_loaded']),
                      build_error=probe['build_error'], checked_at_ms=probe['checked_at_ms'])
        if probe['origin'] == f'chrome-extension://{primary_id}/' and not probe['chooser_loaded']:
            return dict(fields, state='different_extension',
                        warning='Закреплённый чат обслуживает основное расширение. Для B-IMG подключите тестовое.')
        if ((probe['version'] and probe['version'] != expected['version']) or
                (probe['build'] and probe['build'] != expected['build']) or
                (probe['build'] and not probe['chooser_loaded'])):
            return dict(fields, state='mismatch',
                        warning='Загруженное расширение не совпадает с тестовой сборкой Bridge. Перезагрузите тестовое расширение и обновите закреплённый чат.')
        if probe['version'] and probe['build'] and probe['chooser_loaded']:
            return dict(fields, state='match', warning='')
    return dict(fields, state='unverified',
                warning='Закреплённый чат не подтвердил отпечаток расширения. Проверьте тестовое расширение и обновите вкладку.')


def read_source(path) -> str:
    file = Path(path)
    if not file.is_file():
        return "extension"
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "extension"
    source = data.get("source") if isinstance(data, dict) else None
    return "extension" if source == "extension" else "extension"


def write_source(path, source: str) -> str:
    if source not in SOURCES:
        raise ValueError("Неизвестный источник автопередачи")
    write_state(Path(path), json.dumps({"version": 1, "source": source}, ensure_ascii=False))
    return source


def inbox_view(config_path) -> dict:
    """Read the experimental inbox. Never creates it and never sends."""
    empty = dict(installed=False, recording=False, pin_match=False, captured=0, pending=0, uncertain=0,
                 pin=None, blockers=[])
    file = Path(config_path) if config_path else None
    if file is None or not file.is_file():
        return empty
    try:
        config = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    pin = config.get("pin") if isinstance(config, dict) else None
    inbox = config.get("inbox") if isinstance(config, dict) else None
    if not isinstance(pin, str) or not isinstance(inbox, str) or not Path(inbox).is_file():
        return dict(empty, installed=True, pin=pin if isinstance(pin, str) else None)
    db = None
    last_issue = None
    build_probe = None
    try:
        db = sqlite3.connect(Path(inbox).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        source = db.execute("SELECT pin, doc, lease FROM source WHERE id=1").fetchone()
        if source and source['pin'] == pin and source['lease'] and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_build'").fetchone():
            build_probe = db.execute('SELECT * FROM source_build WHERE doc=? AND lease_hash=?',
                                     (source['doc'], hashlib.sha256(source['lease'].encode()).hexdigest())).fetchone()
        counts = {row["state"]: row["n"] for row in db.execute(
            "SELECT state, COUNT(*) AS n FROM events GROUP BY state")}
        sources = "SELECT id,state,result FROM events WHERE pin=?"
        args = (pin,)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            sources += " UNION ALL SELECT id,state,result FROM events_archive WHERE pin=?"
            args += (pin,)
        latest = db.execute(sources+" ORDER BY id DESC LIMIT 1", args).fetchone()
        if latest and latest['state'] not in ('sent', 'pending', 'abandoned'):
            try:
                meta = json.loads(latest['result'] or '{}')
                reason = meta.get('dispatch_reason') or meta.get('reason') or ''
            except (ValueError, TypeError, AttributeError):
                reason = ''
            if reason:
                last_issue = dict(id=latest['id'], reason=reason, state=latest['state'])
        blockers = []
        uncertain_sql = "SELECT id,state,result FROM events WHERE pin=? AND state='uncertain'"
        uncertain_args = (pin,)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events_archive'").fetchone():
            uncertain_sql += (" UNION ALL SELECT id,state,result FROM events_archive "
                              "WHERE pin=? AND state='uncertain'")
            uncertain_args += (pin,)
        for row in db.execute(uncertain_sql + " ORDER BY id", uncertain_args):
            try:
                meta = json.loads(row['result'] or '{}')
            except (ValueError, TypeError):
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            at_ms = meta.get('bridge_received_at_ms') or meta.get('native_received_at_ms')
            blockers.append(dict(id=row['id'], target=str(meta.get('target') or '')[:64],
                                 at_ms=at_ms if type(at_ms) is int else None,
                                 reason=str(meta.get('reason') or 'execution_outcome_unconfirmed')[:64]))
    except sqlite3.Error:
        return dict(empty, installed=True)
    finally:
        if db is not None:
            db.close()
    recording = source is not None and bool(source["lease"]) and source["pin"] == pin
    return dict(
        installed=True,
        recording=recording,
        pin_match=recording,
        captured=int(counts.get("captured") or 0),
        pending=int(counts.get("pending") or 0),
        uncertain=int(counts.get("uncertain") or 0),
        pin=pin,
        last_issue=last_issue,
        blockers=blockers,
        build_check=_build_check(build_probe, config.get('extension_id')) if recording else None,
    )


def extension_poll(view: dict) -> dict:
    ready = view.get("recording") is True and view.get("pin_match") is True
    return dict(
        transfer_source="extension",
        extension=view,
        observing=False,
        baseline_required=False,
        ordering_status="extension",
        observer_ready=ready,
        source_ready=ready,
        live_available=False,
        preview=None,
        error="",
        connection_error="",
        state="watching" if ready else "disconnected",
        cursor_transport="acp",
        project_busy=False,
        gpt_boundary_found=None,
    )
