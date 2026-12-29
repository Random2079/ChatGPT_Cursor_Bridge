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


class IncomingBlocked(ValueError):
    """A new command is held back by unresolved incoming records.

    The wire error stays the stable ``pending_or_uncertain`` code; the details
    travel separately so the owner sees which command blocks and why. No task
    text, secret or foreign binding is exposed.
    """

    def __init__(self, blockers):
        super().__init__('pending_or_uncertain')
        self.blockers = blockers


def blocker_view(event_id, metadata, *, now_ms=None):
    """Safe public facts about one unresolved incoming command."""
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    at_ms = metadata.get('bridge_received_at_ms') or metadata.get('native_received_at_ms')
    reason = metadata.get('reason') or metadata.get('dispatch_reason') or 'execution_outcome_unconfirmed'
    age_ms = int(now_ms - at_ms) if type(at_ms) is int and at_ms > 0 else None
    return dict(id=event_id, target=str(metadata.get('target') or '')[:64],
                at_ms=at_ms if type(at_ms) is int else None, age_ms=age_ms,
                reason=str(reason)[:64], state='uncertain')


def blocked_command_error(blockers):
    return IncomingBlocked([blocker_view(event_id, metadata) for event_id, metadata in blockers])

def check_deadline(deadline_ms):
    if deadline_ms is None:
        return
    now = time.time_ns() // 1_000_000
    if type(deadline_ms) is not int or deadline_ms > now + 8000:
        raise ValueError('native_deadline_invalid')
    if deadline_ms <= now:
        raise ValueError('native_timeout')


def _management_action(text):
    # The native host starts with -I and imports this module by its local name.
    if __package__:
        from .command_format import read_only_command
    else:
        from command_format import read_only_command

    try:
        return read_only_command(text)
    except (ValueError, UnicodeError):
        return None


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
    def __init__(self, path, pin, *, epoch_enabled=False):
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
            if epoch_enabled:
                db.execute('CREATE TABLE IF NOT EXISTS source_epoch(id INTEGER PRIMARY KEY CHECK(id=1),'
                           ' lease_hash TEXT, binding_id TEXT, epoch INTEGER)')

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

    def _isolated_owner(self, root, message):
        """Authorize one isolated command from the channel registry, never from source."""
        if __package__:
            from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
            from cli_dispatcher.native_channel import ChannelError
        else:
            sys_path_root = Path(__file__).resolve().parents[2]
            if str(sys_path_root) not in __import__('sys').path:
                __import__('sys').path.insert(1, str(sys_path_root))
            from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
            from cli_dispatcher.native_channel import ChannelError

        root = Path(root)
        store_path = root / 'gpt-channels.json'
        if not store_path.is_file():
            raise ValueError('channel_registry_unavailable')
        pin = message.get('chat_id')
        document_id = message.get('document_id')
        tab_id = message.get('tab_id')
        lease = message.get('lease')
        binding_id = message.get('binding_id')
        epoch = message.get('binding_epoch')
        if not isinstance(pin, str) or not PIN.fullmatch(pin):
            raise ValueError('pin_mismatch')
        if not isinstance(document_id, str) or not ID.fullmatch(document_id):
            raise ValueError('document_missing')
        if type(tab_id) is not int:
            raise ValueError('tab_invalid')
        if not isinstance(lease, str) or not lease:
            raise ValueError('lease_stale')
        if not isinstance(binding_id, str) or not binding_id:
            raise ValueError('binding_mismatch')
        if type(epoch) is not int:
            raise ValueError('epoch_stale')
        try:
            registry = GptChannelRegistry(store_path, generation_root=root)
            channel = registry.get_by_pin(pin)
            if channel['binding_id'] != binding_id:
                raise ChannelRegistryError('binding_mismatch')
            verified = registry.verify_owner(
                binding_id, pin=pin, document_id=document_id, lease=lease, epoch=epoch)
            document = verified.get('document') or {}
            if document.get('tab_id') != tab_id:
                raise ChannelRegistryError('tab_mismatch')
            if channel.get('channel_stopped') or verified.get('channel_stopped'):
                raise ChannelRegistryError('channel_stopped')
            return dict(
                pin=channel['pin'],
                binding_id=channel['binding_id'],
                binding_epoch=int(channel['binding_epoch']),
                document_id=document_id,
                tab_id=tab_id,
            )
        except (ChannelError, ChannelRegistryError) as exc:
            reason = str(exc)
            raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc

    def _receive_isolated(self, message, isolated_root, *, deadline_ms=None):
        if not isinstance(message, dict) or message.get('kind') != 'candidate':
            raise ValueError('source_unverified')
        check_deadline(deadline_ms)
        owner = self._isolated_owner(isolated_root, message)
        root = Path(isolated_root)
        pause = root / 'isolated_receive_pause'
        if pause.is_file():
            (root / 'isolated_receive_paused').write_text('1', encoding='utf-8')
            deadline = time.monotonic() + 10.0
            go = root / 'isolated_receive_continue'
            while not go.is_file():
                if time.monotonic() >= deadline:
                    raise ValueError('receive_pause_timeout')
                time.sleep(0.02)
        owner = self._isolated_owner(isolated_root, message)
        pin = owner['pin']
        binding_id = owner['binding_id']
        epoch = owner['binding_epoch']
        doc = owner['document_id']
        response_id = message.get('response_id')
        anchor = message.get('anchor_id')
        text = message.get('text')
        base = {'kind', 'chat_id', 'document_id', 'tab_id', 'lease', 'response_id', 'anchor_id',
                'text', 'complete', 'transition', 'completed_at_ms', 'detected_at_ms', 'sha256',
                'binding_id', 'binding_epoch'}
        visual_fields = {'visual_path', 'visual_sha256'}
        keys = set(message)
        if not base <= keys or keys - base - visual_fields:
            raise ValueError('unexpected_fields')
        visual_path = message.get('visual_path') or ''
        visual_sha = message.get('visual_sha256') or ''
        if visual_path:
            if (not isinstance(visual_path, str) or len(visual_path) > 260
                    or not re.match(r'^(?:[A-Za-z]:[\\/]|/)', visual_path)
                    or not visual_path.lower().endswith('.png')):
                raise ValueError('invalid_visual_path')
            if not isinstance(visual_sha, str) or not re.fullmatch(r'[0-9a-f]{64}', visual_sha):
                raise ValueError('invalid_visual_sha')
        elif visual_sha:
            raise ValueError('visual_sha_without_path')
        if not visual_path and re.search(r'(?im)^\s*visual:\s*[A-Za-z0-9_-]{1,64}\s*$', text or ''):
            raise ValueError('visual_required')
        if (not isinstance(response_id, str) or not ID.fullmatch(response_id)
                or not isinstance(anchor, str) or not ID.fullmatch(anchor) or anchor == response_id
                or message.get('complete') is not True or message.get('transition') != 'streaming_to_complete'
                or not isinstance(text, str) or len(text.encode('utf-8')) > 20000
                or not _command_text_ok(text)):
            raise ValueError('incomplete_or_invalid_command')
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        if message.get('sha256') != digest:
            raise ValueError('digest_mismatch')
        completed = message.get('completed_at_ms')
        detected = message.get('detected_at_ms')
        received = int(time.time() * 1000)
        if (type(completed) is not int or type(detected) is not int
                or not 300 <= detected - completed <= 120000 or abs(received - detected) > 120000):
            raise ValueError('timestamp_unproven')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            owner = self._isolated_owner(isolated_root, message)
            if (owner['pin'], owner['binding_id'], owner['binding_epoch'], owner['document_id'],
                    owner['tab_id']) != (pin, binding_id, epoch, doc, message.get('tab_id')):
                raise ValueError('source_unverified')
            if any(db.execute(f'SELECT 1 FROM {table} WHERE pin=? AND response_id=?',
                              (pin, response_id)).fetchone() for table in ('events', 'events_archive')):
                raise ValueError('duplicate_response_id')
            read_only = _management_action(text) is not None
            blocking = []
            for blocker in db.execute("SELECT id,result FROM events WHERE pin=? AND state='uncertain'",
                                      (pin,)):
                metadata = event_result(blocker['result'])
                if metadata.get('binding_epoch') not in (None, epoch):
                    continue
                previous = metadata.get('gpt_binding')
                if not previous or previous == binding_id:
                    blocking.append((blocker['id'], metadata))
            if blocking and not read_only:
                raise blocked_command_error(sorted(blocking))
            self.archive_events(db, received)
            if db.execute('SELECT COUNT(*) FROM events').fetchone()[0] >= MAX_ACTIVE_EVENTS:
                raise ValueError('experimental_inbox_full')
            envelope = dict(message, native_received_at_ms=received,
                            lease_hash=hashlib.sha256(message['lease'].encode()).hexdigest(),
                            chat_id=pin, binding_id=binding_id, binding_epoch=epoch,
                            document_id=doc, tab_id=owner['tab_id'])
            envelope.pop('lease', None)
            event_id = db.execute('SELECT MAX(COALESCE((SELECT MAX(id) FROM events),0),'
                                  'COALESCE((SELECT MAX(id) FROM events_archive),0))+1').fetchone()[0]
            db.execute("INSERT INTO events(id,pin,response_id,digest,envelope,state) VALUES(?,?,?,?,?, 'captured')",
                       (event_id, pin, response_id, digest, json.dumps(envelope, ensure_ascii=False)))
            owner = self._isolated_owner(isolated_root, message)
            if (owner['pin'], owner['binding_id'], owner['binding_epoch']) != (pin, binding_id, epoch):
                raise ValueError('source_unverified')
            return dict(ok=True, event_id=event_id, status='recorded_offline', delivery='disabled')

    def receive(self, message, *, binding_id=None, current_binding=None, deadline_ms=None,
                extension_origin=None, isolated_root=None):
        if isolated_root is not None:
            return self._receive_isolated(message, isolated_root, deadline_ms=deadline_ms)
        if not isinstance(message,dict) or message.get('chat_id')!=self.pin:
            raise ValueError('pin_mismatch')
        doc=message.get('document_id')
        if not isinstance(doc,str) or not ID.fullmatch(doc):
            raise ValueError('document_missing')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            channel = {}
            if current_binding is not None:
                live = current_binding()
                if live[:2] != (self.pin, binding_id):
                    raise ValueError('binding_changed')
                if len(live) > 2:
                    channel = live[2]
            if message.get('kind')=='stop':
                source=db.execute('SELECT * FROM source WHERE id=1').fetchone()
                if not source or source['doc']!=doc or message.get('lease')!=source['lease']:
                    raise ValueError('source_unverified')
                db.execute('DELETE FROM source WHERE id=1')
                if channel.get('strict'):
                    db.execute('DELETE FROM source_epoch WHERE id=1')
                return dict(ok=True,delivery='disabled')
            if message.get('kind')=='hello':
                self.archive_events(db, int(time.time()*1000))
                if db.execute('SELECT COUNT(*) FROM events').fetchone()[0]>=MAX_ACTIVE_EVENTS:
                    raise ValueError('experimental_inbox_full')
                lease=secrets.token_hex(32)
                check_deadline(deadline_ms)
                db.execute('INSERT OR REPLACE INTO source VALUES(1,?,?,?)',(self.pin,doc,lease))
                if channel.get('strict'):
                    db.execute('INSERT OR REPLACE INTO source_epoch VALUES(1,?,?,?)', (
                        hashlib.sha256(lease.encode()).hexdigest(), binding_id, channel['epoch']))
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
                result = dict(ok=True,lease=lease,delivery='disabled')
                if channel.get('strict'):
                    result['binding_epoch'] = channel['epoch']
                return result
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
            if channel.get('strict'):
                from cli_dispatcher.native_channel import screen_capture
                verdict = screen_capture(message, channel)
                if not verdict['allowed']:
                    raise ValueError(verdict['reason'])
                if not source_epoch_matches(db, message):
                    raise ValueError('source_epoch_unverified')
                base.update(('binding_id', 'binding_epoch'))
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
            # serializes per alias. Uncertain still wedges the pin until owner closes it,
            # except for a provably read-only management command: it starts no executor,
            # touches no queue and changes no binding, so it cannot replay the old task.
            read_only = _management_action(text) is not None
            blocking = []
            for blocker in db.execute("SELECT id,result FROM events WHERE pin=? AND state='uncertain'",
                                      (self.pin,)):
                metadata = event_result(blocker['result'])
                if channel.get('strict') and metadata.get('binding_epoch') != channel['epoch']:
                    continue
                previous = metadata.get('gpt_binding')
                if not previous or previous == binding_id:
                    blocking.append((blocker['id'], metadata))
            if blocking and not read_only:
                # Every unresolved record is reported, oldest first, so the owner
                # sees the whole set instead of one opaque code.
                raise blocked_command_error(sorted(blocking))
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


def source_epoch_matches(db, message):
    row = db.execute('SELECT lease_hash,binding_id,epoch FROM source_epoch WHERE id=1').fetchone()
    lease_hash = message.get('lease_hash')
    if lease_hash is None:
        lease_hash = hashlib.sha256(message['lease'].encode()).hexdigest()
    return row is not None and tuple(row) == (lease_hash, message['binding_id'], message['binding_epoch'])
