"""Chrome stdio host: bounded capture and relay for the Bridge return owner."""
import json
import os
import re
from pathlib import Path
import sqlite3
import struct
import sys
import threading
import time
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
from native_store import NativeStore, check_deadline
from capture_trace import save_trace
from return_wire import MAX_FRAME, RETURN_KINDS, relay


def watch_returns(config_path, message, source, target):
    request = {key: message[key] for key in ('chat_id', 'document_id', 'lease')}
    request.update(kind='return_watch', after='')
    closed = threading.Event()

    def wait_for_close():
        try:
            # Bypass BufferedReader's lock during interpreter shutdown.
            try:
                fd = source.fileno()
            except OSError:
                source.read(1)
            else:
                os.read(fd, 1)
        except OSError:
            pass
        finally:
            closed.set()

    threading.Thread(target=wait_for_close, daemon=True).start()
    opened = False
    while not closed.is_set():
        reply = relay(config_path, request)
        if closed.is_set():
            return
        if not reply.get('ok'):
            write_message(target, dict(kind='return_watch_closed', reason=reply.get('error', 'return_connection_lost')))
            return
        if not opened:
            write_message(target, dict(kind='return_watch_open', binding_id=reply['binding_id']))
            opened = True
        ready = reply.get('ready')
        if ready is not None:
            write_message(target, dict(kind='return_ready', **ready, binding_id=reply['binding_id'],
                                       notification_at_ms=reply['notification_at_ms']))
            request['after'] = ready['item_id']


def read_message(stream):
    header=stream.read(4)
    if not header:return None
    if len(header)!=4:raise ValueError('short_header')
    size=struct.unpack('<I',header)[0]
    if not 0<size<=MAX_FRAME:raise ValueError('invalid_frame_size')
    data=stream.read(size)
    if len(data)!=size:raise ValueError('short_frame')
    return json.loads(data.decode('utf-8'))


def rebind(config, config_path, store, message, *, deadline_ms=None):
    pin = message.get('chat_id')
    try:
        valid = isinstance(pin, str) and str(UUID(pin)) == pin
    except ValueError:
        valid = False
    if set(message) != {'kind', 'chat_id'} or not valid:
        raise ValueError('invalid_pin')
    if config_path is None:
        raise ValueError('rebind_unavailable')
    path = Path(config_path)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current = json.loads(path.read_text(encoding='utf-8'))
        if current != config:
            raise ValueError('binding_changed')
        check_deadline(deadline_ms)
        previous = config.get('rebind_deadline_ms', 0)
        if deadline_ms is not None and isinstance(previous, int) and deadline_ms <= previous:
            raise ValueError('binding_changed')
        same_binding = pin == config.get('pin') and bool(config.get('binding_id'))
        updated = dict(config)
        if not same_binding:
            store.archive_events(db, int(time.time()*1000), detached_pin=config.get('pin'))
            updated.update(pin=pin, binding_id=uuid4().hex)
        # RELEASE.2: rebind invalidates the document lease even when the pin is
        # unchanged. Otherwise a return permit issued before the rebind keeps a
        # valid source and can still commit. binding_id is preserved, so chat
        # identity survives; the worker re-attaches and hello issues a fresh lease.
        db.execute('DELETE FROM source WHERE id=1')
        if deadline_ms is not None:
            updated['rebind_deadline_ms'] = deadline_ms
        tmp = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
                tmp = Path(output.name)
                json.dump(updated, output)
            check_deadline(deadline_ms)
            tmp.replace(path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return updated


def _allowed_origins(config, config_path):
    """Origins this host accepts.

    Chrome already enforces `allowed_origins` from the host manifest before launching us.
    We mirror that same list (read from the sibling manifest) so one source of truth
    governs both layers, and the primary `extension_id` stays authoritative.
    """
    allowed = {'chrome-extension://' + str(config['extension_id']) + '/'}
    if config_path is not None:
        manifest = Path(config_path).with_name('native-host.json')
        try:
            listed = json.loads(manifest.read_text(encoding='utf-8')).get('allowed_origins') or []
        except (OSError, ValueError):
            listed = []
        for origin in listed:
            if isinstance(origin, str) and re.fullmatch(r'chrome-extension://[a-p]{32}/', origin):
                allowed.add(origin)
    else:
        for extra in (config.get('additional_extension_ids') or []):
            if isinstance(extra, str) and re.fullmatch(r'[a-p]{32}', extra):
                allowed.add('chrome-extension://' + extra + '/')
    return allowed


def serve(config,origin,source,target,config_path=None):
    if origin not in _allowed_origins(config, config_path):
        raise ValueError('extension_origin_mismatch')
    store=None

    def current_binding():
        with Path(config_path).open(encoding='utf-8') as handle:
            live = json.load(handle)
        return live.get('pin'), live.get('binding_id')

    while True:
        try:
            message=read_message(source)
            if message is None:return
            if not isinstance(message, dict):
                raise ValueError('invalid_request')
            kind=message.get('kind')
            if kind == 'return_subscribe' and config_path is not None:
                if set(message) != {'kind', 'chat_id', 'document_id', 'lease'}:
                    raise ValueError('invalid_return_request')
                return watch_returns(config_path, message, source, target)
            if kind == 'capture_trace':
                # This channel writes metadata only. It never opens the execution inbox.
                save_trace(config['inbox'], message.get('events'))
                result = dict(ok=True)
            elif isinstance(kind, str) and kind in RETURN_KINDS:
                result = relay(config_path, message) if config_path is not None else dict(ok=False, error='return_unavailable')
            else:
                deadline_ms=message.pop('deadline_ms',None) if kind in ('hello','rebind') else None
                check_deadline(deadline_ms)
                if store is None:
                    store=NativeStore(config['inbox'],config['pin'])
                if kind == 'rebind':
                    config = rebind(config, config_path, store, message, deadline_ms=deadline_ms)
                    store.pin = config['pin']
                    result = dict(ok=True, pin=store.pin)
                else:
                    result=store.receive(message, binding_id=config.get('binding_id'),
                                         current_binding=current_binding if config_path is not None else None,
                                         deadline_ms=deadline_ms, extension_origin=origin if kind == 'hello' else None)
                    if kind == 'hello' and config.get('binding_id'):
                        result['binding_id'] = config['binding_id']
        except sqlite3.Error as error:
            code=getattr(error,'sqlite_errorcode',0)
            result=dict(ok=False,error='inbox_busy' if (code & 0xff) in
                        (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) else 'inbox_unavailable')
        except (OSError,KeyError):
            result=dict(ok=False,error='native_io_error')
        except (ValueError,TypeError,UnicodeError) as error:
            result=dict(ok=False,error=str(error) if str(error).isidentifier() else type(error).__name__)
        write_message(target,result)
        if not result.get('ok'):return  # Unknown framing/delivery is never retried.


def write_message(target,result):
    data=json.dumps(result,separators=(',',':')).encode('utf-8')
    target.write(struct.pack('<I',len(data))+data)
    target.flush()


if __name__=='__main__':
    if os.name=='nt':
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(),os.O_BINARY);msvcrt.setmode(sys.stdout.fileno(),os.O_BINARY)
    try:
        config=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
        if not isinstance(config,dict) or not isinstance(config.get('extension_id'),str):
            raise ValueError('invalid_config')
    except (OSError,ValueError):
        write_message(sys.stdout.buffer,dict(ok=False,error='native_config_unavailable'))
    else:
        serve(config,sys.argv[2],sys.stdin.buffer,sys.stdout.buffer,sys.argv[1])
