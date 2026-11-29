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
PIN = re.compile(r'[0-9a-f-]{36}\Z', re.I)
_LEGACY_COMMAND = re.compile(r'(?ai:@cursor)\r?\n[\s\S]*\S[\s\S]*\Z')
_TASK_START = '<<<CURSOR_TASK>>>'
_TASK_END = '<<<END_CURSOR_TASK>>>'


def _command_text_ok(text):
    """Legacy @cursor header, or exactly one closed CURSOR_TASK block.

    The block check matches the extension and addressed_command. Optional first
    line ``target: <alias>`` is allowed; a target-only body is not a command.
    """
    starts = text.count(_TASK_START)
    ends = text.count(_TASK_END)
    if starts or ends:
        if starts != 1 or ends != 1:
            return False
        start = text.index(_TASK_START)
        end = text.index(_TASK_END)
        if end < start + len(_TASK_START):
            return False
        body = text[start + len(_TASK_START):end].strip()
        if not body:
            return False
        # Keep this file free of cli_dispatcher imports: native_host runs isolated (-I).
        lines = body.splitlines()
        if lines and re.fullmatch(r'(?ai)target:\s*[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\s*', lines[0].strip()):
            body = '\n'.join(lines[1:]).strip()
        first, _, rest = body.partition('\n')
        if first.strip().lower().startswith('model:'):
            model = first.strip()[6:].strip()
            rest = rest.strip()
            return bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._\[\]=,+-]{0,127}', model)
                        and rest and not rest.splitlines()[0].strip().lower().startswith('model:'))
        return bool(body)
    return _LEGACY_COMMAND.fullmatch(text) is not None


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
              CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, pin TEXT, response_id TEXT,
                digest TEXT, envelope TEXT, state TEXT, result TEXT DEFAULT '',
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

    def receive(self, message):
        if not isinstance(message,dict) or message.get('chat_id')!=self.pin:
            raise ValueError('pin_mismatch')
        doc=message.get('document_id')
        if not isinstance(doc,str) or not ID.fullmatch(doc):
            raise ValueError('document_missing')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if message.get('kind')=='stop':
                source=db.execute('SELECT * FROM source WHERE id=1').fetchone()
                if not source or source['doc']!=doc or message.get('lease')!=source['lease']:
                    raise ValueError('source_unverified')
                db.execute('DELETE FROM source WHERE id=1')
                return dict(ok=True,delivery='disabled')
            if db.execute("SELECT 1 FROM events WHERE state IN ('pending','uncertain') LIMIT 1").fetchone():
                raise ValueError('pending_or_uncertain')
            if message.get('kind')=='hello':
                if db.execute('SELECT COUNT(*) FROM events').fetchone()[0]>=128:
                    raise ValueError('experimental_inbox_full')
                lease=secrets.token_hex(32)
                db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)',(self.pin,doc,lease))
                return dict(ok=True,lease=lease,delivery='disabled')
            source=db.execute('SELECT * FROM source WHERE id=1').fetchone()
            if (message.get('kind')!='candidate' or not source or source['pin']!=self.pin
                    or source['doc']!=doc or not isinstance(message.get('lease'),str)
                    or not secrets.compare_digest(message['lease'],source['lease'])):
                raise ValueError('source_unverified')
            response_id=message.get('response_id');anchor=message.get('anchor_id');text=message.get('text')
            allowed={'kind','chat_id','document_id','lease','response_id','anchor_id','text','complete',
                     'transition','completed_at_ms','detected_at_ms','sha256'}
            if set(message)!=allowed:raise ValueError('unexpected_fields')
            if db.execute('SELECT COUNT(*) FROM events').fetchone()[0]>=128:
                raise ValueError('experimental_inbox_full')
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
            if db.execute('SELECT 1 FROM events WHERE pin=? AND response_id=?',(self.pin,response_id)).fetchone():
                raise ValueError('duplicate_response_id')
            envelope=dict(message,native_received_at_ms=received,
                          lease_hash=hashlib.sha256(message['lease'].encode()).hexdigest())
            envelope.pop('lease',None)
            cur=db.execute("INSERT INTO events(pin,response_id,digest,envelope,state) VALUES(?,?,?,?, 'captured')",
                (self.pin,response_id,digest,json.dumps(envelope,ensure_ascii=False)))
            return dict(ok=True,event_id=cur.lastrowid,status='recorded_offline',delivery='disabled')
