"""Isolated experimental inbox. No imports that can execute agents or send messages."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ID = re.compile(r'[A-Za-z0-9_-]{1,80}\Z')
PIN = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)
MAX_ACTIVE_EVENTS = 128
DISPATCH_AGE_MS = 15000
_TERMINAL = ('sent', 'refused', 'stopped', 'unavailable', 'error', 'duplicate', 'disarmed', 'abandoned', 'expired')


def event_result(raw):
    try:
        data = json.loads(raw or '{}')
        if isinstance(data, dict):
            return data
    except (ValueError, TypeError):
        pass
    return {'unparsed_result': raw}

def check_deadline(deadline_ms):
    if deadline_ms is None:
        return
    now = time.time_ns() // 1_000_000
    if type(deadline_ms) is not int or deadline_ms > now + 8000:
        raise ValueError('native_deadline_invalid')
    if deadline_ms <= now:
        raise ValueError('native_timeout')


def _command_text_ok(text):
    # The native host starts with -I and imports this module by its local name.
    if __package__:
        from .command_format import parse_command
    else:
        from command_format import parse_command

    try:
        return parse_command(text) is not None
    except (ValueError, UnicodeError):
        return False


class NativeStore:
    def __init__(self, path, pin):
        if not isinstance(pin,str) or not PIN.fullmatch(pin):
            raise ValueError('invalid_pin')
        self.pin=pin
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript('''
              CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY CHECK(id=1), pin TEXT, doc TEXT, lease TEXT);
              CREATE TABLE IF NOT EXISTS source_build(id INTEGER PRIMARY KEY CHECK(id=1), doc TEXT,
                lease_hash TEXT, origin TEXT, version TEXT, build TEXT, chooser_loaded INTEGER,
                build_error TEXT, checked_at_ms INTEGER);
              CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, pin TEXT, response_id TEXT,
                digest TEXT, envelope TEXT, state TEXT, result TEXT DEFAULT '',
                UNIQUE(pin,response_id));
              CREATE TABLE IF NOT EXISTS events_archive(id INTEGER PRIMARY KEY, pin TEXT, response_id TEXT,
                digest TEXT, envelope TEXT, state TEXT, result TEXT, archived_at_ms INTEGER NOT NULL,
                UNIQUE(pin,response_id));
            ''')

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=3)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def archive_events(db, now_ms, *, detached_pin=None):
        """Move finished or permanently expired rows in the caller's write transaction."""
        rows = db.execute('SELECT * FROM events').fetchall()
        for row in rows:
            state, result = row['state'], row['result']
            if state == 'captured':
                meta = event_result(result)
                if detached_pin == row['pin']:
                    state = 'expired'
                    meta['reason'] = 'gpt_binding_changed'
                else:
                    try:
                        received = json.loads(row['envelope']).get('native_received_at_ms')
                    except (ValueError, TypeError, AttributeError):
                        continue
                    if type(received) is not int or received <= 0 or now_ms - received <= DISPATCH_AGE_MS:
                        continue
                    state = 'expired'
                    meta.setdefault('reason', 'event_expired')
                meta['expired_at_ms'] = now_ms
                result = json.dumps(meta, ensure_ascii=False)
            elif state not in _TERMINAL:
                continue
            db.execute('INSERT INTO events_archive VALUES (?,?,?,?,?,?,?,?)',
                       (row['id'], row['pin'], row['response_id'], row['digest'], row['envelope'],
                        state, result, now_ms))
            db.execute('DELETE FROM events WHERE id=?', (row['id'],))

    def receive(self, message, *, binding_id=None, current_binding=None, deadline_ms=None,
                extension_origin=None):
        if not isinstance(message,dict) or message.get('chat_id')!=self.pin:
            raise ValueError('pin_mismatch')
        doc=message.get('document_id')
        if not isinstance(doc,str) or not ID.fullmatch(doc):
            raise ValueError('document_missing')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if current_binding is not None and current_binding() != (self.pin, binding_id):
                raise ValueError('binding_changed')
            if message.get('kind')=='stop':
                source=db.execute('SELECT * FROM source WHERE id=1').fetchone()
                if not source or source['doc']!=doc or message.get('lease')!=source['lease']:
                    raise ValueError('source_unverified')
                db.execute('DELETE FROM source WHERE id=1')
                return dict(ok=True,delivery='disabled')
            if message.get('kind')=='hello':
                self.archive_events(db, int(time.time()*1000))
                if db.execute('SELECT COUNT(*) FROM events').fetchone()[0]>=MAX_ACTIVE_EVENTS:
                    raise ValueError('experimental_inbox_full')
                lease=secrets.token_hex(32)
                check_deadline(deadline_ms)
                db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)',(self.pin,doc,lease))
                db.execute('DELETE FROM source_build WHERE id=1')
                if extension_origin:
                    info = message.get('extension_build')
                    info = info if isinstance(info, dict) else {}
                    version, build, error = (info.get(key) for key in ('version', 'build', 'build_error'))
                    version = version if isinstance(version, str) and re.fullmatch(r'\d{1,5}(\.\d{1,5}){0,3}', version) else ''
                    build = build if isinstance(build, str) and re.fullmatch(r'[0-9a-f]{64}', build) else ''
                    error = '' if build else error if error in (
                        'digest_failed', 'runtime_incomplete') else 'build_not_reported'
                    db.execute('INSERT INTO source_build VALUES(1,?,?,?,?,?,?,?,?)',
                               (doc, hashlib.sha256(lease.encode()).hexdigest(), extension_origin, version,
                                build, int(info.get('chooser_loaded') is True), error, int(time.time()*1000)))
                return dict(ok=True,lease=lease,delivery='disabled')
            source=db.execute('SELECT * FROM source WHERE id=1').fetchone()
            if (message.get('kind')!='candidate' or not source or source['pin']!=self.pin
                    or source['doc']!=doc or not isinstance(message.get('lease'),str)
                    or not secrets.compare_digest(message['lease'],source['lease'])):
                raise ValueError('source_unverified')
            response_id=message.get('response_id');anchor=message.get('anchor_id');text=message.get('text')
            base={'kind','chat_id','document_id','lease','response_id','anchor_id','text','complete',
                  'transition','completed_at_ms','detected_at_ms','sha256'}
            # Visual fields are OPTIONAL: text-only commands keep their existing shape.
            visual_fields={'visual_path','visual_sha256'}
            keys=set(message)
            if not base <= keys or keys - base - visual_fields:
                raise ValueError('unexpected_fields')
            # B-IMG.5: the extension captures the marked block itself and passes a local path.
            visual_path=message.get('visual_path') or ''
            visual_sha=message.get('visual_sha256') or ''
            if visual_path:
                if (not isinstance(visual_path,str) or len(visual_path)>260
                        or not re.match(r'^(?:[A-Za-z]:[\\/]|/)', visual_path)
                        or not visual_path.lower().endswith('.png')):
                    raise ValueError('invalid_visual_path')
                if not isinstance(visual_sha,str) or not re.fullmatch(r'[0-9a-f]{64}', visual_sha):
                    raise ValueError('invalid_visual_sha')
            elif visual_sha:
                raise ValueError('visual_sha_without_path')
            # A command that ASKED for a visual must never be recorded without one.
            # Enforced here, at the transport edge, so it holds regardless of which
            # Bridge build is running.
            if not visual_path and re.search(r'(?im)^\s*visual:\s*[A-Za-z0-9_-]{1,64}\s*$', text or ''):
                raise ValueError('visual_required')
            if (not isinstance(response_id,str) or not ID.fullmatch(response_id)
                    or not isinstance(anchor,str) or not ID.fullmatch(anchor) or anchor==response_id
                    or message.get('complete') is not True or message.get('transition')!='streaming_to_complete'
                    or not isinstance(text,str) or len(text.encode('utf-8'))>20000
                    or not _command_text_ok(text)):
                raise ValueError('incomplete_or_invalid_command')
            digest=hashlib.sha256(text.encode('utf-8')).hexdigest()
            if message.get('sha256')!=digest:raise ValueError('digest_mismatch')
            completed=message.get('completed_at_ms');detected=message.get('detected_at_ms');received=int(time.time()*1000)
            if (type(completed) is not int or type(detected) is not int
                    or not 300<=detected-completed<=120000 or abs(received-detected)>120000):
                raise ValueError('timestamp_unproven')
            if any(db.execute(f'SELECT 1 FROM {table} WHERE pin=? AND response_id=?',
                              (self.pin,response_id)).fetchone() for table in ('events','events_archive')):
                raise ValueError('duplicate_response_id')
            # Queued/running pending work must not block new captures — MultiAgentHub
            # serializes per alias. Uncertain still wedges the pin until owner closes it.
            for blocker in db.execute("SELECT result FROM events WHERE pin=? AND state='uncertain'",
                                      (self.pin,)):
                previous = event_result(blocker['result']).get('gpt_binding')
                if not previous or previous == binding_id:
                    raise ValueError('pending_or_uncertain')
            self.archive_events(db, received)
            if db.execute('SELECT COUNT(*) FROM events').fetchone()[0]>=MAX_ACTIVE_EVENTS:
                raise ValueError('experimental_inbox_full')
            envelope=dict(message,native_received_at_ms=received,
                          lease_hash=hashlib.sha256(message['lease'].encode()).hexdigest())
            if binding_id:
                envelope['binding_id'] = binding_id
            envelope.pop('lease',None)
            event_id = db.execute('SELECT MAX(COALESCE((SELECT MAX(id) FROM events),0),'
                                  'COALESCE((SELECT MAX(id) FROM events_archive),0))+1').fetchone()[0]
            db.execute("INSERT INTO events(id,pin,response_id,digest,envelope,state) VALUES(?,?,?,?,?, 'captured')",
                       (event_id,self.pin,response_id,digest,json.dumps(envelope,ensure_ascii=False)))
            return dict(ok=True,event_id=event_id,status='recorded_offline',delivery='disabled')
