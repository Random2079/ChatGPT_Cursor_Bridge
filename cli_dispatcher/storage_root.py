"""BRIDGE.M0 — production storage root, safe backup and two-source migration.

Architecture (owner-approved 2026-12-18):

* Production lives in ``%LOCALAPPDATA%\\Bridge``; Sandbox stays in ``%TEMP%``.
  The two are independent environments and never share a queue or binding.
* Old data is **copied**, never deleted. The source stays readable.
* ``uncertain`` return records are preserved verbatim and are **never** executed
  or delivered again by anything in this module.
* Original project folders are registered without copying, but only after an
  explicit owner choice — this module only stores the path, it never touches it.

M0.2 adds the **second source**: Bridge state lives in ``%TEMP%`` while the
Native Messaging directory (``work/chrome-handoff-install``) holds the inbox
SQLite and ``config.json``. A production migration must read both, or it would
silently lose the inbox and the chat binding.

Safety rules enforced here:

* A missing required input is a **blocker**, never a silent skip. Optional
  inputs that are absent are reported as warnings.
* The target is never overwritten in place: data is written into a sibling
  staging directory and renamed into position, so an interrupted run leaves the
  previous target untouched and a stale staging directory is discarded.
* ``rollback`` refuses to delete a target that gained files outside the
  migration manifest.

This module deliberately has no dependency on DesktopService, the extension or
Native Messaging: it must be usable offline and must never start a second
instance on the live channel.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

PRODUCTION_DIR_NAME = 'Bridge'
SANDBOX_DIR_NAME = 'Bridge-React-R2-hello'
MARKER_NAME = 'BRIDGE_PRODUCTION'
SCHEMA_VERSION = 2

# Files copied verbatim as JSON. Any of them may be absent.
JSON_FILES = (
    'transfer_mode_prefs.json',
    'notifications.json',
    'mini_window_prefs.json',
    'answer_auto_copy.json',
    'automatic_cursor.json',
    'transfer_source.json',
    'cursor_cli_session.json',
    'project_catalog.json',
    'project_tasks.json',
    'auto_transfer_chats.json',
    'delivery_seen.json',
)
# Directories copied as trees of JSON.
JSON_DIRS = ('multi_agent', 'gpt_return')
# Append-only journals copied byte-for-byte (not parsed, only SHA-checked).
ARCHIVE_FILES = ('desktop_events.jsonl',)
# SQLite databases: never copied by file copy (see copy_sqlite).
SQLITE_FILES = ('experimental-inbox.sqlite3',)
# SQLite databases copied when present but not required.
OPTIONAL_SQLITE_FILES = ('capture-trace.sqlite3',)
# Recreated on the new root instead of copied: absolute paths + binding_id.
RECREATED_FILES = ('config.json', 'return-endpoint.json',
                   'native-host.json', 'bridge_native.cmd', 'register-host.reg')

# Hard requirements. Missing any of these aborts the migration: copying a
# registry-less or queue-less root would look successful and lose history.
REQUIRED_STATE_FILES = ('multi_agent/agents.json', 'gpt_return/queue.json')
REQUIRED_INBOX_FILES = ('experimental-inbox.sqlite3', 'config.json')
# Expected but tolerated as absent (reported as warnings, never silently).
IMPORTANT_STATE_FILES = ('delivery_seen.json', 'multi_agent/lanes_queue.json',
                         'project_catalog.json', 'cursor_cli_session.json')

STAGING_SUFFIX = '.migration-partial'
REPLACE_JOURNAL_NAME = '.replace-journal.json'


class StorageError(RuntimeError):
    """Refusal with a stable, user-facing reason."""


def production_root() -> Path:
    """``%LOCALAPPDATA%\\Bridge`` — the production data root.

    Raises StorageError when LOCALAPPDATA is unavailable so a caller never
    silently falls back to a temporary directory.
    """
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise StorageError('localappdata_missing')
    return Path(base) / PRODUCTION_DIR_NAME


def sandbox_root() -> Path:
    """``%TEMP%\\Bridge-React-R2-hello`` — the disposable sandbox root."""
    import tempfile

    return Path(tempfile.gettempdir()) / SANDBOX_DIR_NAME


def is_production(root: Path) -> bool:
    return (Path(root) / MARKER_NAME).is_file()


def ensure_production_root(root: Path | None = None) -> Path:
    """Create the production root and its marker. Idempotent."""
    root = Path(root) if root is not None else production_root()
    root.mkdir(parents=True, exist_ok=True)
    marker = root / MARKER_NAME
    if not marker.exists():
        marker.write_text(
            f'Bridge production data root\ncreated={time.strftime("%Y-%m-%dT%H:%M:%S%z")}\n'
            f'schema={SCHEMA_VERSION}\n',
            encoding='utf-8')
    return root


def refuse_same_environment(source: Path, target: Path) -> None:
    """Production and sandbox must not point at the same tree."""
    try:
        src = Path(source).resolve()
        dst = Path(target).resolve()
    except OSError as exc:
        raise StorageError('path_unresolved') from exc
    if src == dst:
        raise StorageError('same_environment')
    try:
        dst.relative_to(src)
    except ValueError:
        pass
    else:
        raise StorageError('target_inside_source')
    try:
        src.relative_to(dst)
    except ValueError:
        pass
    else:
        raise StorageError('source_inside_target')


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def copy_json_file(source: Path, target: Path, *, name: str | None = None,
                   path: str | None = None) -> dict:
    """Copy one JSON file and verify it parses and matches byte-for-byte.

    ``name`` records the manifest identity; it defaults to the file name and must
    be the path relative to the data root when the file lives in a subdirectory.
    ``path`` is the exact location relative to the target root, used by
    ``verify_migration`` and ``rollback``.
    """
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    if sha256_file(source) != sha256_file(target):
        raise StorageError(f'copy_mismatch:{source.name}')
    # A copy that does not parse would poison the target store.
    try:
        json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise StorageError(f'json_invalid:{source.name}') from exc
    return dict(name=name or source.name, bytes=target.stat().st_size,
                sha256=sha256_file(target),
                path=path or (name or source.name))


def copy_bytes(source: Path, target: Path, *, name: str | None = None,
               path: str | None = None) -> dict:
    """Copy an append-only journal byte-for-byte and verify the digest.

    Journals are never parsed or rewritten: their value is the exact byte
    sequence, so a JSON round-trip would be a silent corruption.
    """
    source, target = Path(source), Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    if sha256_file(source) != sha256_file(target):
        raise StorageError(f'copy_mismatch:{source.name}')
    return dict(name=name or source.name, bytes=target.stat().st_size,
                sha256=sha256_file(target),
                path=path or (name or source.name))


def copy_sqlite(source: Path, target: Path, *, path: str | None = None) -> dict:
    """Copy a SQLite database with the online backup API.

    A plain file copy of an active database can capture a torn page or miss the
    WAL. ``Connection.backup`` reads a consistent snapshot through SQLite itself,
    so this works while the source is open.
    """
    source, target = Path(source), Path(target)
    if not source.is_file():
        raise StorageError(f'sqlite_missing:{source.name}')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    src = sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    try:
        dst = sqlite3.connect(str(target), timeout=10)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()
    # Integrity must be proven on the copy, not assumed.
    check = sqlite3.connect(target.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    try:
        row = check.execute('PRAGMA integrity_check').fetchone()
        ok = bool(row) and row[0] == 'ok'
        tables = {r[0] for r in check.execute(
            "select name from sqlite_master where type='table'")}
    finally:
        check.close()
    if not ok:
        raise StorageError(f'sqlite_integrity:{source.name}')
    return dict(name=source.name, bytes=target.stat().st_size,
                sha256=sha256_file(target), tables=sorted(tables),
                path=path or source.name)


def copy_tree(source: Path, target: Path, *, prefix: str = '') -> list[dict]:
    """Copy a directory of JSON files, verifying every file.

    Manifest names are prefixed with ``prefix`` so they stay resolvable from the
    data root even when the file sits in a nested directory.
    """
    source, target = Path(source), Path(target)
    copied: list[dict] = []
    if not source.is_dir():
        return copied
    target.mkdir(parents=True, exist_ok=True)
    for item in sorted(source.rglob('*')):
        rel = item.relative_to(source)
        dest = target / rel
        if item.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        if not item.is_file():
            continue
        manifest_name = str(Path(prefix) / rel) if prefix else str(rel)
        target_path = str(Path('state') / manifest_name)
        if item.suffix == '.json':
            copied.append(copy_json_file(item, dest, name=manifest_name,
                                         path=target_path))
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied.append(dict(name=manifest_name, bytes=dest.stat().st_size,
                               sha256=sha256_file(dest), path=target_path))
    return copied


def count_uncertain(queue_path: Path) -> dict:
    """Count return-queue statuses without changing any of them."""
    path = Path(queue_path)
    if not path.is_file():
        return dict(present=False, total=0, uncertain=0)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise StorageError('queue_unreadable') from exc
    items = data.get('items') or []
    statuses: dict[str, int] = {}
    for item in items:
        status = str(item.get('status') or '')
        statuses[status] = statuses.get(status, 0) + 1
    return dict(present=True, total=len(items),
                uncertain=statuses.get('uncertain', 0), statuses=statuses)


# ---------------------------------------------------------------------------
# Entity identity: what must be provably identical after a copy
# ---------------------------------------------------------------------------

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _tree_digest(root: Path) -> tuple[int, str]:
    """Count and content digest of a JSON tree, by relative path."""
    if not root.is_dir():
        return 0, ''
    rows = []
    for item in sorted(root.rglob('*')):
        if item.is_file():
            rows.append(f'{item.relative_to(root).as_posix()}:{sha256_file(item)}')
    return len(rows), _sha256_text('\n'.join(rows))


def _sqlite_identity(path: Path) -> dict:
    """Table list, row counts and primary-key digest of one database."""
    row: dict = dict(name=path.name, bytes=path.stat().st_size, integrity=None,
                     tables=[], rows={}, ids={})
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    try:
        check = con.execute('PRAGMA integrity_check').fetchone()
        row['integrity'] = check[0] if check else None
        tables = sorted(r[0] for r in con.execute(
            "select name from sqlite_master where type='table' "
            "and name not like 'sqlite_%'"))
        row['tables'] = tables
        for table in tables:
            count = con.execute(f'select count(*) from "{table}"').fetchone()[0]
            row['rows'][table] = count
            columns = {r[1] for r in con.execute(f'pragma table_info("{table}")')}
            key = 'id' if 'id' in columns else None
            if key and count and count <= 200000:
                ids = [str(r[0]) for r in con.execute(
                    f'select "{key}" from "{table}" order by "{key}"')]
                row['ids'][table] = _sha256_text('\n'.join(ids))
    finally:
        con.close()
    return row


def entity_snapshot(state_root: Path, inbox_root: Path | None = None) -> dict:
    """Read-only identity snapshot of every durable entity category.

    ``state_root`` is the data root; its ``state/`` subdirectory is used when
    present, so both a root and a bare state directory are accepted.

    Two snapshots are comparable: if anything that carries identity changed
    (an alias disappeared, a queue item id vanished, a dedup entry dropped, a
    SQLite row id was lost), ``compare_snapshots`` reports it.
    """
    state_root = Path(state_root)
    if (state_root / 'state').is_dir():
        state_root = state_root / 'state'
    inbox_root = Path(inbox_root) if inbox_root is not None else state_root
    if (inbox_root / 'state').is_dir() and not (inbox_root / 'experimental-inbox.sqlite3').is_file():
        inbox_root = inbox_root / 'state'
    snap: dict = {}

    agents = _read_json(state_root / 'multi_agent' / 'agents.json') or {}
    records = agents.get('agents') or {}
    snap['agents'] = dict(
        count=len(records),
        aliases=sorted(records),
        default_alias=agents.get('default_alias'),
        executors=sorted({str(r.get('executor') or '') for r in records.values()}),
    )

    queue = _read_json(state_root / 'gpt_return' / 'queue.json') or {}
    items = queue.get('items') or []
    statuses: dict[str, int] = {}
    for item in items:
        status = str(item.get('status') or '')
        statuses[status] = statuses.get(status, 0) + 1
    ids = [str(item.get('item_id') or '') for item in items]
    uncertain_items = [item for item in items if item.get('status') == 'uncertain']
    snap['queue'] = dict(
        total=len(items),
        statuses=statuses,
        uncertain=statuses.get('uncertain', 0),
        item_ids_sha256=_sha256_text('\n'.join(sorted(ids))),
        duplicate_ids=len(ids) - len(set(ids)),
        uncertain_ids_sha256=_sha256_text(
            '\n'.join(sorted(str(i.get('item_id') or '') for i in uncertain_items))),
        sent_digests=len(queue.get('sent_digests') or []),
    )

    seen = _read_json(state_root / 'delivery_seen.json') or {}
    pins = seen.get('pins') if isinstance(seen, dict) else None
    snap['dedup'] = dict(
        present=(state_root / 'delivery_seen.json').is_file(),
        pins=len(pins) if isinstance(pins, dict) else 0,
        entries=sum(len(v) for v in pins.values()) if isinstance(pins, dict) else 0,
        sha256=(sha256_file(state_root / 'delivery_seen.json')
                if (state_root / 'delivery_seen.json').is_file() else ''),
    )

    results_count, results_digest = _tree_digest(state_root / 'multi_agent' / 'results')
    activity = _read_json(state_root / 'multi_agent' / 'activity' / 'index.json') or {}
    contexts_count, contexts_digest = _tree_digest(state_root / 'multi_agent' / 'contexts')
    snap['history'] = dict(
        results_files=results_count,
        results_sha256=results_digest,
        activity_entries=len(activity.get('order') or []),
        activity_tasks=len(activity.get('meta') or {}),
        contexts_files=contexts_count,
        contexts_sha256=contexts_digest,
    )

    session_path = state_root / 'cursor_cli_session.json'
    snap['sessions'] = dict(
        cursor_cli_session_sha256=sha256_file(session_path) if session_path.is_file() else '',
        acp_sessions=sum(1 for r in records.values() if r.get('acp_session_id')),
    )

    databases = []
    for name in SQLITE_FILES + OPTIONAL_SQLITE_FILES:
        path = inbox_root / name
        if path.is_file():
            databases.append(_sqlite_identity(path))
    snap['sqlite'] = databases
    return snap


def snapshot_problems(snap: dict) -> list[str]:
    """Structural defects in a single snapshot (not a comparison)."""
    problems: list[str] = []
    if snap.get('queue', {}).get('duplicate_ids'):
        problems.append('duplicate_queue_item_ids')
    if not snap.get('agents', {}).get('count'):
        problems.append('agents_empty')
    for db in snap.get('sqlite') or []:
        if db.get('integrity') != 'ok':
            problems.append(f"sqlite_integrity:{db.get('name')}")
    return problems


def compare_snapshots(before: dict, after: dict) -> list[str]:
    """Differences that mean identity was lost or rewritten during a copy."""
    problems: list[str] = []

    def cmp(section: str, keys: tuple[str, ...]) -> None:
        left, right = before.get(section) or {}, after.get(section) or {}
        for key in keys:
            if left.get(key) != right.get(key):
                problems.append(f'{section}.{key}')

    cmp('agents', ('count', 'aliases', 'default_alias'))
    cmp('queue', ('total', 'statuses', 'uncertain', 'item_ids_sha256',
                  'uncertain_ids_sha256', 'sent_digests'))
    cmp('dedup', ('pins', 'entries', 'sha256'))
    cmp('history', ('results_files', 'results_sha256', 'activity_entries',
                    'contexts_files', 'contexts_sha256'))
    cmp('sessions', ('cursor_cli_session_sha256', 'acp_sessions'))

    before_db = {d.get('name'): d for d in before.get('sqlite') or []}
    after_db = {d.get('name'): d for d in after.get('sqlite') or []}
    if sorted(before_db) != sorted(after_db):
        problems.append('sqlite.names')
    for name in sorted(set(before_db) & set(after_db)):
        left, right = before_db[name], after_db[name]
        if left.get('tables') != right.get('tables'):
            problems.append(f'sqlite.tables:{name}')
        if left.get('rows') != right.get('rows'):
            problems.append(f'sqlite.rows:{name}')
        if left.get('ids') != right.get('ids'):
            problems.append(f'sqlite.ids:{name}')
        if right.get('integrity') != 'ok':
            problems.append(f'sqlite.integrity:{name}')
    return problems


# ---------------------------------------------------------------------------
# Writer detection: a consistent snapshot requires quiescent sources
# ---------------------------------------------------------------------------

def detect_writers(state_root: Path, inbox_root: Path | None = None) -> dict:
    """Look for processes or locks that could write during a migration.

    Evidence-based, not heuristic:

    * a held ``desktop.lock`` in the state root (Bridge's own OS lock);
    * a held channel lease in the Native Messaging directory;
    * a held write transaction on the inbox SQLite (native-host / Bridge);
    * a running ``native_host.py`` / Bridge launcher process (psutil, optional).

    Never modifies data. The SQLite probe opens a write transaction and rolls it
    back, so it takes a lock for a moment but writes nothing.
    """
    state_root = Path(state_root)
    inbox_root = Path(inbox_root) if inbox_root is not None else state_root
    findings: list[str] = []
    from cli_dispatcher.native_channel import channel_owner
    if channel_owner(inbox_root)['leased']:
        findings.append('lock_held:native-channel.lock')

    lock_path = state_root / 'desktop.lock'
    if not lock_path.is_file():
        # DesktopService puts the lock in its data dir, which is ``state/`` for
        # a production root.
        lock_path = state_root / 'state' / 'desktop.lock'
    if lock_path.is_file():
        handle = None
        try:
            handle = lock_path.open('r+b')
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Acquired: nobody holds it. Release immediately.
            handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            findings.append(f'lock_held:{lock_path.name}')
        finally:
            if handle is not None:
                handle.close()

    for name in SQLITE_FILES:
        path = inbox_root / name
        if not path.is_file():
            continue
        con = None
        try:
            con = sqlite3.connect(str(path), timeout=0.5)
            con.execute('BEGIN IMMEDIATE')
            con.rollback()
        except sqlite3.Error as exc:
            findings.append(f'sqlite_busy:{name}:{exc.__class__.__name__}')
        finally:
            if con is not None:
                con.close()

    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil is not None:
        targets = [str(state_root).lower(), str(inbox_root).lower()]
        for proc in psutil.process_iter(['pid', 'cmdline']):
            try:
                cmdline = ' '.join(proc.info.get('cmdline') or ()).lower()
            except (psutil.Error, OSError):
                continue
            if 'native_host.py' in cmdline or 'launch_react_r2.py' in cmdline \
                    or 'launch_production.py' in cmdline:
                if any(t in cmdline for t in targets):
                    findings.append(f'process:{proc.info.get("pid")}')
    return dict(quiescent=not findings, findings=findings)



@dataclass
class MigrationPlan:
    source: Path
    target: Path
    inbox_source: Path | None = None
    json_files: list[str] = field(default_factory=list)
    json_dirs: list[str] = field(default_factory=list)
    archive_files: list[str] = field(default_factory=list)
    sqlite_files: list[str] = field(default_factory=list)
    optional_sqlite_files: list[str] = field(default_factory=list)
    recreated: list[str] = field(default_factory=list)
    uncertain_before: int = 0
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    target_state: str = 'absent'
    entities: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(source=str(self.source),
                    inbox_source=str(self.inbox_source) if self.inbox_source else None,
                    target=str(self.target),
                    json_files=self.json_files, json_dirs=self.json_dirs,
                    archive_files=self.archive_files,
                    sqlite_files=self.sqlite_files,
                    optional_sqlite_files=self.optional_sqlite_files,
                    recreated=self.recreated,
                    uncertain_before=self.uncertain_before,
                    blockers=self.blockers,
                    warnings=self.warnings,
                    target_state=self.target_state,
                    entities=self.entities,
                    ready=not self.blockers)


def _target_state(target: Path) -> str:
    if not target.exists():
        return 'absent'
    if not target.is_dir():
        return 'not_a_directory'
    try:
        return 'empty' if not any(target.iterdir()) else 'occupied'
    except OSError:
        return 'unreadable'


def plan_migration(source: Path, target: Path, *, inbox: Path | None = None,
                   strict: bool | None = None,
                   require_inbox: bool = False) -> MigrationPlan:
    """Describe what a migration would copy. Reads only; writes nothing.

    ``inbox`` is the Native Messaging directory holding the inbox SQLite and
    ``config.json``. When omitted the single-root legacy layout is assumed and
    the inbox files are looked up inside ``source`` (tolerant, for tests and
    historical roots). Passing ``inbox`` turns on strict requirements.

    ``require_inbox`` makes the *absence* of ``--inbox`` a blocker. The real
    production procedure uses it: a migration that cannot name the Native
    Messaging directory would silently copy state without the inbox, and a
    warning is not enough there.
    """
    source, target = Path(source), Path(target)
    inbox_source = Path(inbox) if inbox is not None else source
    if strict is None:
        strict = inbox is not None
    plan = MigrationPlan(source=source, target=target, inbox_source=inbox_source)
    refuse_same_environment(source, target)
    if inbox is not None:
        refuse_same_environment(inbox_source, target)

    plan.target_state = _target_state(target)
    if plan.target_state == 'occupied':
        plan.blockers.append('target_not_empty')
    elif plan.target_state == 'not_a_directory':
        plan.blockers.append('target_not_a_directory')

    if require_inbox and inbox is None:
        plan.blockers.append('inbox_not_specified')

    if not source.is_dir():
        plan.blockers.append('source_missing')
        return plan

    state = source / 'state'
    plan.json_files = [name for name in JSON_FILES if (state / name).is_file()]
    plan.json_dirs = [name for name in JSON_DIRS if (state / name).is_dir()]
    plan.archive_files = [name for name in ARCHIVE_FILES
                          if (state / name).is_file()]
    plan.sqlite_files = [name for name in SQLITE_FILES
                         if (inbox_source / name).is_file()]
    plan.optional_sqlite_files = [name for name in OPTIONAL_SQLITE_FILES
                                  if (inbox_source / name).is_file()]
    plan.recreated = [name for name in RECREATED_FILES
                      if (inbox_source / name).is_file()]

    # Required inputs. A missing one is a blocker, never a silent skip.
    for rel in REQUIRED_STATE_FILES:
        if not (state / rel).is_file():
            plan.blockers.append(f'missing_required:{rel}')
    for name in REQUIRED_INBOX_FILES:
        if not (inbox_source / name).is_file():
            plan.blockers.append(f'missing_required:{name}')
    for rel in IMPORTANT_STATE_FILES:
        if not (state / rel).is_file():
            plan.warnings.append(f'absent_optional:{rel}')
    if not plan.sqlite_files and not strict:
        plan.warnings.append('absent_optional:experimental-inbox.sqlite3')
    queue = state / 'gpt_return' / 'queue.json'
    try:
        plan.uncertain_before = count_uncertain(queue)['uncertain']
    except StorageError:
        plan.blockers.append('queue_unreadable')

    if (not plan.json_files and not plan.json_dirs and not plan.archive_files
            and not plan.sqlite_files):
        plan.blockers.append('nothing_to_copy')

    try:
        plan.entities = entity_snapshot(source, inbox_source)
        for problem in snapshot_problems(plan.entities):
            plan.blockers.append(problem)
    except (OSError, sqlite3.Error) as exc:
        plan.blockers.append(f'snapshot_failed:{type(exc).__name__}')
    return plan


# ---------------------------------------------------------------------------
# Migration with staging, guard and rollback
# ---------------------------------------------------------------------------

def _staging_path(target: Path) -> Path:
    return target.parent / f'.{target.name}{STAGING_SUFFIX}'


def discard_staging(target: Path) -> bool:
    """Remove a stale staging directory left by an interrupted run."""
    staging = _staging_path(Path(target))
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
        return True
    return False


def _guard_target(target: Path, *, replace: bool) -> Path | None:
    """Protect an existing store. Returns a backup path when moved aside."""
    target = Path(target)
    if not target.exists():
        return None
    if not target.is_dir():
        raise StorageError('target_not_a_directory')
    if not any(target.iterdir()):
        target.rmdir()
        return None
    if not replace:
        raise StorageError('target_not_empty')
    aside = target.parent / f'{target.name}.pre-migration-{time.strftime("%Y%m%dT%H%M%S")}'
    if aside.exists():
        raise StorageError('replace_target_exists')
    # Record the move BEFORE performing it. If the process dies between the
    # rename and the publish, this journal is what tells the next run (and the
    # operator) where the previous store went.
    journal = target.parent / REPLACE_JOURNAL_NAME
    journal.write_text(json.dumps(dict(
        kind='replace', target=str(target), aside=str(aside),
        staged=str(_staging_path(target)),
        started_at=time.strftime('%Y-%m-%dT%H:%M:%S%z')), ensure_ascii=False,
        indent=2), encoding='utf-8')
    os.replace(target, aside)
    return aside


def _clear_replace_journal(target: Path) -> None:
    (Path(target).parent / REPLACE_JOURNAL_NAME).unlink(missing_ok=True)


def recover_interrupted_replace(target: Path) -> dict:
    """Finish or undo a ``--replace`` that died between rename and publish.

    Three states are possible:

    * journal absent — nothing to do;
    * journal present, staging present, target absent — the rename happened but
      the publish did not: restore the previous store from ``aside``;
    * journal present, target present — the publish happened; only clean up.

    Never deletes ``aside``: a previous store is never thrown away by an
    automatic recovery.
    """
    target = Path(target)
    journal_path = target.parent / REPLACE_JOURNAL_NAME
    if not journal_path.is_file():
        return dict(recovered=False, reason='no_journal')
    try:
        journal = json.loads(journal_path.read_text(encoding='utf-8'))
        aside = Path(journal['aside'])
        staged = Path(journal['staged'])
    except (OSError, ValueError, KeyError):
        journal_path.unlink(missing_ok=True)
        return dict(recovered=False, reason='journal_unreadable')

    if target.is_dir():
        # Publish completed; the journal is stale bookkeeping.
        journal_path.unlink(missing_ok=True)
        return dict(recovered=False, reason='target_published',
                    aside=str(aside) if aside.exists() else None)

    if aside.is_dir():
        # The rename happened, the publish did not. Put the old store back.
        os.replace(aside, target)
        shutil.rmtree(staged, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
        return dict(recovered=True, reason='restored_previous_target',
                    target=str(target))
    # Nothing to restore: drop only the abandoned partial copy.
    shutil.rmtree(staged, ignore_errors=True)
    journal_path.unlink(missing_ok=True)
    return dict(recovered=False, reason='aside_missing')


def migrate_bundle(source: Path, inbox: Path | None, target: Path, *,
                   dry_run: bool = False, replace: bool = False,
                   require_inbox: bool = False) -> dict:
    """Copy Bridge state (and the Native Messaging inbox) into ``target``.

    Never deletes the source. Never re-executes or re-delivers anything: the
    return queue is copied as opaque JSON, so ``uncertain`` items stay exactly
    as they were. With ``dry_run`` only the plan is returned.

    The target is written through a staging directory and renamed into place, so
    an interruption leaves the previous target intact.
    """
    source, target = Path(source), Path(target)
    plan = plan_migration(source, target, inbox=inbox,
                          require_inbox=require_inbox)
    if replace and 'target_not_empty' in plan.blockers:
        plan.blockers = [b for b in plan.blockers if b != 'target_not_empty']
    if plan.blockers:
        raise StorageError(';'.join(plan.blockers))
    if dry_run:
        return dict(dry_run=True, plan=plan.as_dict(), copied=[],
                    staging_removed=discard_staging(target))

    inbox_source = Path(inbox) if inbox is not None else source
    state = source / 'state'
    staging = _staging_path(target)
    # A stale staging directory from an interrupted run is ours: discard it.
    discard_staging(target)
    staging.mkdir(parents=True)
    moved_aside = None
    try:
        ensure_production_root(staging)
        copied: list[dict] = []
        for name in plan.json_files:
            copied.append(copy_json_file(
                state / name, staging / 'state' / name,
                name=name, path=str(Path('state') / name)))
        for name in plan.json_dirs:
            copied.extend(copy_tree(state / name, staging / 'state' / name,
                                    prefix=name))
        for name in plan.archive_files:
            copied.append(copy_bytes(
                state / name, staging / 'state' / name, name=name,
                path=str(Path('state') / name)))
        for name in plan.sqlite_files + plan.optional_sqlite_files:
            copied.append(copy_sqlite(inbox_source / name, staging / name,
                                      path=name))

        # Identity must survive the copy, not just the byte count.
        after = entity_snapshot(staging, staging)
        problems = compare_snapshots(plan.entities, after)
        problems.extend(snapshot_problems(after))
        if problems:
            raise StorageError('identity_changed:' + ','.join(sorted(problems)))
        if after['queue']['uncertain'] != plan.uncertain_before:
            raise StorageError('uncertain_count_changed')

        manifest = dict(
            schema=SCHEMA_VERSION,
            created_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            source=str(source),
            inbox_source=str(inbox_source),
            target=str(target),
            files=copied,
            recreated=plan.recreated,
            warnings=plan.warnings,
            uncertain_before=plan.uncertain_before,
            uncertain_after=after['queue']['uncertain'],
            entities=after,
            source_preserved=True,
            status='complete',
        )
        (staging / 'migration-manifest.json').write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')

        moved_aside = _guard_target(target, replace=replace)
        os.replace(staging, target)
        _clear_replace_journal(target)
    except BaseException:
        # Leave the previous target untouched; drop the partial copy.
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return dict(manifest, moved_aside=str(moved_aside) if moved_aside else None)


def migrate(source: Path, target: Path, *, dry_run: bool = False,
            replace: bool = False, inbox: Path | None = None) -> dict:
    """Backwards-compatible entry point: single root or explicit inbox."""
    return migrate_bundle(source, inbox, target, dry_run=dry_run, replace=replace)


def rollback(target: Path) -> dict:
    """Delete a migrated target, but only exactly what the manifest created.

    Refuses when the target is not a production root, has no manifest, gained
    files after the migration, **or when any copied file's content changed**.
    A changed file means the store has already been used — that is live data,
    not a migration artifact.
    """
    target = Path(target)
    if not target.is_dir():
        raise StorageError('target_missing')
    if not is_production(target):
        raise StorageError('target_not_production')
    manifest_path = target / 'migration-manifest.json'
    if not manifest_path.is_file():
        raise StorageError('manifest_missing')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))

    rows = manifest.get('files') or []
    expected = {row.get('path') or row.get('name') for row in rows}
    expected = {str(p).replace('\\', '/') for p in expected if p}
    expected.add(MARKER_NAME)
    expected.add('migration-manifest.json')
    actual = {item.relative_to(target).as_posix()
              for item in target.rglob('*') if item.is_file()}
    extra = sorted(actual - expected)
    if extra:
        raise StorageError('target_modified:' + ','.join(extra[:5]))

    # Content drift: a file that existed at migration time but changed since.
    changed = []
    for row in rows:
        rel = row.get('path') or row.get('name')
        if not rel or not row.get('sha256'):
            continue
        path = target / str(rel)
        if path.is_file() and sha256_file(path) != row['sha256']:
            changed.append(str(rel))
    if changed:
        raise StorageError('target_content_changed:' + ','.join(changed[:5]))

    shutil.rmtree(target)
    return dict(removed=str(target), files=len(actual),
                source=manifest.get('source'),
                inbox_source=manifest.get('inbox_source'),
                source_preserved=True)


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------

def backup(root: Path, destination: Path) -> dict:
    """Copy a whole root to ``destination`` (a new directory).

    SQLite files are copied with the backup API; everything else byte-for-byte.
    The source is left untouched.
    """
    root, destination = Path(root), Path(destination)
    refuse_same_environment(root, destination)
    if not root.is_dir():
        raise StorageError('root_missing')
    if destination.exists() and any(destination.iterdir()):
        raise StorageError('destination_not_empty')
    destination.mkdir(parents=True, exist_ok=True)
    copied: list[dict] = []
    for item in sorted(root.rglob('*')):
        if not item.is_file():
            continue
        rel = item.relative_to(root)
        dest = destination / rel
        if item.suffix == '.sqlite3':
            copied.append(copy_sqlite(item, dest, path=str(rel)))
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied.append(dict(name=str(rel), bytes=dest.stat().st_size,
                               sha256=sha256_file(dest), path=str(rel)))
    manifest = dict(schema=SCHEMA_VERSION,
                    created_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    kind='backup', source=str(root), target=str(destination),
                    files=copied)
    (destination / 'backup-manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def backup_bundle(state_root: Path, inbox_root: Path | None, destination: Path) -> dict:
    """Back up both sources into one consistent bundle.

    Layout: ``state/`` (the whole Bridge data root), ``inbox/`` (the Native
    Messaging directory) and a shared ``backup-manifest.json``. Taking the two
    trees under one manifest is what makes the backup "consistent": a restore
    can prove both halves came from the same run.
    """
    state_root = Path(state_root)
    inbox_root = Path(inbox_root) if inbox_root is not None else None
    destination = Path(destination)
    refuse_same_environment(state_root, destination)
    if inbox_root is not None:
        refuse_same_environment(inbox_root, destination)
    if not state_root.is_dir():
        raise StorageError('root_missing')
    if destination.exists() and any(destination.iterdir()):
        raise StorageError('destination_not_empty')

    destination.mkdir(parents=True, exist_ok=True)
    parts: dict = {}
    for label, root in (('state', state_root), ('inbox', inbox_root)):
        if root is None or not root.is_dir():
            continue
        part = destination / label
        manifest = backup(root, part)
        parts[label] = dict(root=str(root), files=len(manifest['files']),
                            manifest=str(part / 'backup-manifest.json'))

    manifest = dict(schema=SCHEMA_VERSION,
                    created_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                    kind='backup-bundle',
                    sources=parts,
                    entities=entity_snapshot(state_root, inbox_root),
                    target=str(destination))
    (destination / 'backup-manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


# ---------------------------------------------------------------------------
# Verification and inspection
# ---------------------------------------------------------------------------

def verify_migration(target: Path) -> dict:
    """Re-check a migrated target against its own manifest."""
    target = Path(target)
    manifest_path = target / 'migration-manifest.json'
    if not manifest_path.is_file():
        raise StorageError('manifest_missing')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    problems: list[str] = []
    for row in manifest.get('files') or []:
        name = row.get('name') or ''
        rel = row.get('path')
        if rel:
            candidate = target / str(rel)
        else:
            # Names are relative to the data root; SQLite sits at the root itself.
            candidates = [target / 'state' / name, target / name]
            candidate = next((c for c in candidates if c.is_file()), None)
        if candidate is None or not candidate.is_file():
            problems.append(f'missing:{name}')
            continue
        if row.get('sha256') and sha256_file(candidate) != row['sha256']:
            problems.append(f'sha_mismatch:{name}')

    queue = target / 'state' / 'gpt_return' / 'queue.json'
    uncertain = count_uncertain(queue)['uncertain']
    if uncertain != manifest.get('uncertain_after'):
        problems.append('uncertain_changed')

    # Identity-level re-check: ids, aliases, dedup and SQLite rows.
    expected = manifest.get('entities') or {}
    if expected:
        try:
            actual = entity_snapshot(target, target)
            problems.extend(compare_snapshots(expected, actual))
        except (OSError, sqlite3.Error) as exc:
            problems.append(f'snapshot_failed:{type(exc).__name__}')
    return dict(ok=not problems, problems=problems, uncertain=uncertain)


def inspect_root(root: Path, *, inbox: Path | None = None) -> dict:
    """Read-only snapshot of a data root, used by the launcher and by hand-off.

    Never writes, never repairs, never starts anything. A missing or broken
    piece is reported as a value, not raised, so the caller can decide.
    """
    root = Path(root)
    inbox_root = Path(inbox) if inbox is not None else root
    state = root / 'state'
    info: dict = dict(root=str(root),
                      inbox_source=str(inbox_root) if inbox is not None else None,
                      marker=is_production(root),
                      state_present=state.is_dir())
    agents_path = state / 'multi_agent' / 'agents.json'
    try:
        agents = json.loads(agents_path.read_text(encoding='utf-8')).get('agents') or {}
        info['agents'] = sorted(agents)
    except (OSError, ValueError, AttributeError):
        info['agents'] = None
    try:
        info['queue'] = count_uncertain(state / 'gpt_return' / 'queue.json')
    except StorageError:
        info['queue'] = dict(present=True, total=0, uncertain=0,
                             statuses={}, unreadable=True)
    info['sqlite'] = []
    for name in SQLITE_FILES + OPTIONAL_SQLITE_FILES:
        path = inbox_root / name
        if not path.is_file():
            continue
        row = dict(name=name, bytes=path.stat().st_size, integrity=None,
                   tables=[], rows={})
        try:
            con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True,
                                  timeout=5)
            try:
                check = con.execute('PRAGMA integrity_check').fetchone()
                row['integrity'] = check[0] if check else None
                tables = sorted(r[0] for r in con.execute(
                    "select name from sqlite_master where type='table' "
                    "and name not like 'sqlite_%'"))
                row['tables'] = tables
                for table in tables:
                    row['rows'][table] = con.execute(
                        f'select count(*) from "{table}"').fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error as exc:
            row['integrity'] = f'error:{exc}'
        info['sqlite'].append(row)
    info['recreated_missing'] = [name for name in RECREATED_FILES
                                 if not (inbox_root / name).is_file()]
    # Required data that a root cannot work without. Binding files are listed
    # separately under ``recreated_missing``: their absence is expected on a
    # freshly migrated root and is fixed by ``prepare_install.py``, not copied.
    info['missing_required'] = (
        [rel for rel in REQUIRED_STATE_FILES if not (state / rel).is_file()]
        + [name for name in SQLITE_FILES
           if not (inbox_root / name).is_file()])
    info['staging_present'] = _staging_path(root).exists()
    return info


def recreation_plan(source: Path, target: Path, *, inbox: Path | None = None) -> dict:
    """Describe how to recreate files that must not be copied verbatim.

    ``config.json`` embeds absolute paths and a live ``binding_id``; copying it
    into a new root would point the native host at the old inbox. The plan only
    reads the source and returns the command to run during the real switch.
    """
    source, target = Path(source), Path(target)
    inbox_root = Path(inbox) if inbox is not None else source
    result: dict = dict(target=str(target), files=[])
    config_path = inbox_root / 'config.json'
    if not config_path.is_file():
        return result
    try:
        config = json.loads(config_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        result['files'].append(dict(name='config.json', error='unreadable'))
        return result
    extension_id = config.get('extension_id')
    pin = config.get('pin')
    if not extension_id or not pin:
        result['files'].append(dict(name='config.json', error='missing_fields'))
        return result
    result['files'].append(dict(
        name='config.json',
        reason='absolute paths and live binding_id',
        command=['python', 'experiments/chrome_handoff/prepare_install.py',
                 '--extension-id', extension_id, '--pin', pin,
                 '--output', str(target)],
        binding_dropped=bool(config.get('binding_id')),
    ))
    for name, reason in (
            ('return-endpoint.json', 'port and key are reissued by the relay on start'),
            ('native-host.json', 'regenerated by prepare_install.py'),
            ('bridge_native.cmd', 'regenerated by prepare_install.py'),
            ('register-host.reg', 'regenerated by prepare_install.py')):
        if (inbox_root / name).is_file():
            result['files'].append(dict(name=name, reason=reason, command=[]))
    return result


def _main(argv: list[str] | None = None) -> int:
    """Offline CLI used by the M0 switch procedure.

    Nothing here starts a service, touches the extension or sends anything.
    ``migrate`` and ``backup`` are the only writing commands and both refuse to
    delete or overwrite the source.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog='python -m cli_dispatcher.storage_root',
        description='Bridge production storage: plan, migrate, verify, backup.')
    sub = parser.add_subparsers(dest='command', required=True)

    p_plan = sub.add_parser('plan', help='describe a migration, write nothing')
    p_plan.add_argument('--source', type=Path, required=True)
    p_plan.add_argument('--target', type=Path, required=True)
    p_plan.add_argument('--inbox', type=Path, default=None)

    p_mig = sub.add_parser('migrate', help='copy source into target')
    p_mig.add_argument('--source', type=Path, required=True)
    p_mig.add_argument('--target', type=Path, required=True)
    p_mig.add_argument('--inbox', type=Path, default=None)
    p_mig.add_argument('--dry-run', action='store_true')
    p_mig.add_argument('--replace', action='store_true',
                       help='move an existing target aside instead of refusing')
    p_mig.add_argument('--require-inbox', action='store_true',
                       help='refuse when --inbox is not given (production procedure)')
    p_mig.add_argument('--check-writers', action='store_true',
                       help='refuse when Bridge/native-host may still write')

    p_ver = sub.add_parser('verify', help='re-check a migrated target')
    p_ver.add_argument('--target', type=Path, required=True)

    p_bak = sub.add_parser('backup', help='copy a root to a new directory')
    p_bak.add_argument('--root', type=Path, required=True)
    p_bak.add_argument('--destination', type=Path, required=True)
    p_bak.add_argument('--inbox', type=Path, default=None,
                       help='second source; produces a bundle layout')

    p_ins = sub.add_parser('inspect', help='read-only state snapshot')
    p_ins.add_argument('--root', type=Path, required=True)
    p_ins.add_argument('--inbox', type=Path, default=None)

    p_rec = sub.add_parser('recreate', help='how to rebuild config.json')
    p_rec.add_argument('--source', type=Path, required=True)
    p_rec.add_argument('--target', type=Path, required=True)
    p_rec.add_argument('--inbox', type=Path, default=None)

    p_rb = sub.add_parser('rollback', help='delete a migrated target')
    p_rb.add_argument('--target', type=Path, required=True)

    p_rec2 = sub.add_parser('recover-replace',
                            help='finish or undo an interrupted --replace')
    p_rec2.add_argument('--target', type=Path, required=True)

    p_wr = sub.add_parser('writers', help='detect processes that may write')
    p_wr.add_argument('--source', type=Path, required=True)
    p_wr.add_argument('--inbox', type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == 'plan':
            result = plan_migration(args.source, args.target,
                                    inbox=args.inbox).as_dict()
        elif args.command == 'migrate':
            if args.check_writers:
                writers = detect_writers(args.source, args.inbox)
                if not writers['quiescent']:
                    raise StorageError('writers_active:' + ','.join(writers['findings']))
            result = migrate_bundle(args.source, args.inbox, args.target,
                                    dry_run=args.dry_run, replace=args.replace,
                                    require_inbox=args.require_inbox)
        elif args.command == 'verify':
            result = verify_migration(args.target)
        elif args.command == 'backup':
            if args.inbox is not None:
                result = backup_bundle(args.root, args.inbox, args.destination)
            else:
                result = backup(args.root, args.destination)
        elif args.command == 'inspect':
            result = inspect_root(args.root, inbox=args.inbox)
        elif args.command == 'rollback':
            result = rollback(args.target)
        elif args.command == 'recover-replace':
            result = recover_interrupted_replace(args.target)
        elif args.command == 'writers':
            result = detect_writers(args.source, args.inbox)
        else:
            result = recreation_plan(args.source, args.target, inbox=args.inbox)
    except StorageError as exc:
        print(json.dumps(dict(error=str(exc)), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
