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
sys.path.insert(1,str(Path(__file__).resolve().parents[2]))
from native_store import NativeStore, check_deadline
from capture_trace import save_trace
from return_wire import MAX_FRAME, RETURN_KINDS, encode_return_frame, relay
from cli_dispatcher.native_channel import (
    ChannelError, advance_runtime_binding, read_live_bridge_generation, runtime_epoch)
from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry


def watch_returns(config_path, message, source, target):
    request = {key: message[key] for key in ('chat_id', 'document_id', 'lease',
                                            'binding_id', 'binding_epoch') if key in message}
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
            stamp = {key: reply[key] for key in ('binding_id', 'binding_epoch') if key in reply}
            write_message(target, dict(kind='return_watch_open', **stamp))
            opened = True
        ready = reply.get('ready')
        if ready is not None:
            stamp = {key: reply[key] for key in ('binding_id', 'binding_epoch') if key in reply}
            write_message(target, dict(kind='return_ready', **ready, **stamp,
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
        channel = runtime_epoch(path, current)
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
        if channel.get('strict'):
            db.execute('DELETE FROM source_epoch WHERE id=1')
        if deadline_ms is not None:
            updated['rebind_deadline_ms'] = deadline_ms
        tmp = None
        try:
            check_deadline(deadline_ms)
            advance_runtime_binding(path, current, updated)
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
                tmp = Path(output.name)
                json.dump(updated, output)
            check_deadline(deadline_ms)
            tmp.replace(path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return updated


def isolated_registry_enabled(config) -> bool:
    """Multi-channel hello is off unless the isolated test flag is explicit."""
    return isinstance(config, dict) and config.get('gpt_channel_registry') == 'isolated'


def isolated_hello(config_path, message, *, deadline_ms=None):
    """Confirm one already registered channel. Arbitrary hello cannot create a binding."""
    check_deadline(deadline_ms)
    if config_path is None:
        raise ValueError('channel_registry_unavailable')
    root = Path(config_path).resolve().parent
    store_path = root / 'gpt-channels.json'
    if not store_path.is_file():
        raise ValueError('channel_registry_unavailable')
    pin = message.get('chat_id')
    document_id = message.get('document_id')
    tab_id = message.get('tab_id')
    if not isinstance(pin, str) or not pin:
        raise ValueError('pin_mismatch')
    if not isinstance(document_id, str) or not document_id:
        raise ValueError('document_missing')
    if type(tab_id) is not int:
        raise ValueError('tab_invalid')
    try:
        if not read_live_bridge_generation(root):
            raise ChannelRegistryError('generation_missing')
        registry = GptChannelRegistry(store_path, generation_root=root)
        channel = registry.get_by_pin(pin)
        presented_binding = message.get('binding_id')
        if presented_binding is not None and presented_binding != channel['binding_id']:
            raise ChannelRegistryError('binding_mismatch')
        if 'binding_epoch' in message:
            registry.require_epoch(channel['binding_id'], message.get('binding_epoch'))
        owned = registry.confirm_document(
            channel['binding_id'], pin=pin, tab_id=tab_id, document_id=document_id)
        lease = (owned.get('document') or {}).get('lease')
        if not isinstance(lease, str) or not lease:
            raise ChannelRegistryError('lease_invalid')
        return dict(
            ok=True,
            lease=lease,
            delivery='disabled',
            binding_id=channel['binding_id'],
            binding_epoch=channel['binding_epoch'],
        )
    except ChannelError as exc:
        reason = str(exc)
        raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc


def isolated_registry_mode(config) -> dict:
    """Read-only isolated/single switch. Does not open inbox or grant a lease."""
    return dict(ok=True, mode='isolated' if isolated_registry_enabled(config) else 'single')


def isolated_connect(config_path, message, *, deadline_ms=None):
    """Register one pin after the extension confirmed conversation identity.

    Arbitrary hello still cannot create a binding. This call does not grant a lease.
    """
    check_deadline(deadline_ms)
    if config_path is None:
        raise ValueError('channel_registry_unavailable')
    pin = message.get('chat_id')
    if not isinstance(pin, str) or not pin:
        raise ValueError('pin_mismatch')
    root = Path(config_path).resolve().parent
    try:
        if not read_live_bridge_generation(root):
            raise ChannelRegistryError('generation_missing')
        registry = GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)
        channel = registry.register(pin)
        return dict(
            ok=True,
            pin=channel['pin'],
            binding_id=channel['binding_id'],
            binding_epoch=channel['binding_epoch'],
            state=channel['state'],
        )
    except (ChannelError, ChannelRegistryError) as exc:
        reason = str(exc)
        raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc


def _isolated_registry(config_path):
    if config_path is None:
        raise ValueError('channel_registry_unavailable')
    root = Path(config_path).resolve().parent
    store_path = root / 'gpt-channels.json'
    if not store_path.is_file():
        raise ValueError('channel_registry_unavailable')
    try:
        if not read_live_bridge_generation(root):
            raise ChannelRegistryError('generation_missing')
        return GptChannelRegistry(store_path, generation_root=root)
    except (ChannelError, ChannelRegistryError) as exc:
        reason = str(exc)
        raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc


def isolated_stop(config_path, message, *, deadline_ms=None):
    """Release one document owner. A peer channel stays connected."""
    check_deadline(deadline_ms)
    pin = message.get('chat_id')
    document_id = message.get('document_id')
    lease = message.get('lease')
    if not isinstance(pin, str) or not pin:
        raise ValueError('pin_mismatch')
    if not isinstance(document_id, str) or not document_id:
        raise ValueError('document_missing')
    if not isinstance(lease, str) or not lease:
        raise ValueError('lease_stale')
    try:
        registry = _isolated_registry(config_path)
        channel = registry.get_by_pin(pin)
        presented_binding = message.get('binding_id')
        if presented_binding is not None and presented_binding != channel['binding_id']:
            raise ChannelRegistryError('binding_mismatch')
        if 'binding_epoch' in message:
            registry.require_epoch(channel['binding_id'], message.get('binding_epoch'))
        registry.release_document(
            channel['binding_id'], document_id=document_id, lease=lease)
        return dict(ok=True, delivery='disabled')
    except (ChannelError, ChannelRegistryError) as exc:
        reason = str(exc)
        raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc


def isolated_observe(config_path, message, *, deadline_ms=None):
    """SPA/document move: drop the previous owner, never claim the neighbor pin."""
    check_deadline(deadline_ms)
    pin = message.get('chat_id')
    document_id = message.get('document_id')
    tab_id = message.get('tab_id')
    if not isinstance(pin, str) or not pin:
        raise ValueError('pin_mismatch')
    if not isinstance(document_id, str) or not document_id:
        raise ValueError('document_missing')
    if type(tab_id) is not int:
        raise ValueError('tab_invalid')
    try:
        registry = _isolated_registry(config_path)
        observed = registry.observe_document(
            pin=pin, tab_id=tab_id, document_id=document_id)
        return dict(ok=True, released_binding_id=observed.get('released_binding_id'),
                    claimed_binding_id=None)
    except (ChannelError, ChannelRegistryError) as exc:
        reason = str(exc)
        raise ValueError(reason if reason.isidentifier() else 'generation_unavailable') from exc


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
        if live.get('inbox') != config.get('inbox'):
            raise ValueError('binding_changed')
        channel = runtime_epoch(config_path, live)
        return live.get('pin'), live.get('binding_id'), channel

    while True:
        try:
            message=read_message(source)
            if message is None:return
            if not isinstance(message, dict):
                raise ValueError('invalid_request')
            kind=message.get('kind')
            if kind == 'channel_registry':
                result = isolated_registry_mode(config)
                write_message(target, result)
                continue
            if kind == 'return_subscribe' and config_path is not None:
                base = {'kind', 'chat_id', 'document_id', 'lease'}
                if set(message) not in (base, base | {'binding_id', 'binding_epoch'}):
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
                if kind == 'connect_channel':
                    if not isolated_registry_enabled(config):
                        raise ValueError('isolated_only')
                    result = isolated_connect(config_path, message, deadline_ms=deadline_ms)
                elif kind == 'hello' and isolated_registry_enabled(config):
                    # Isolated ownership lives in the channel registry, not SQLite source.
                    result = isolated_hello(config_path, message, deadline_ms=deadline_ms)
                elif kind == 'stop' and isolated_registry_enabled(config):
                    result = isolated_stop(config_path, message, deadline_ms=deadline_ms)
                elif kind == 'observe_document' and isolated_registry_enabled(config):
                    result = isolated_observe(config_path, message, deadline_ms=deadline_ms)
                elif kind == 'candidate' and isolated_registry_enabled(config):
                    if store is None:
                        store = NativeStore(config['inbox'], config['pin'])
                    if config_path is None:
                        raise ValueError('channel_registry_unavailable')
                    result = store.receive(
                        message, deadline_ms=deadline_ms,
                        isolated_root=Path(config_path).resolve().parent)
                else:
                    if store is None:
                        channel = runtime_epoch(config_path, config) if config_path is not None else {}
                        store=NativeStore(config['inbox'],config['pin'],epoch_enabled=bool(channel.get('strict')))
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
        except ValueError as error:
            result=dict(ok=False,error=str(error) if str(error).isidentifier() else type(error).__name__)
            blockers=getattr(error,'blockers',None)
            if blockers:
                # Which unresolved commands hold the pin, oldest first. No task text.
                result['blockers']=blockers
        except (TypeError,UnicodeError) as error:
            result=dict(ok=False,error=type(error).__name__)
        trace = result.get('commit_trace_ms')
        if result.get('committed') and isinstance(trace, dict):
            trace['native_frame_ready'] = time.time_ns() // 1_000_000
        write_message(target,result)
        if not result.get('ok'):return  # Unknown framing/delivery is never retried.


def write_message(target,result):
    try:
        data=encode_return_frame(result)
    except ValueError:
        data=encode_return_frame(dict(ok=False,error='return_frame_unserializable'))
    if len(data)>MAX_FRAME:
        data=encode_return_frame(dict(ok=False,error='return_payload_too_large'))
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
