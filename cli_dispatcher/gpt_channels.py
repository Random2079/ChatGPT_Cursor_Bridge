"""Persistent registry of ChatGPT conversation channels.

MULTICHAT.03.1 stores independent channels. MULTICHAT.03.2 adds a locked
store, restart-safe writes and an explicit legacy migration. MULTICHAT.03.3
adds temporary document ownership that native host and Bridge can both
verify from disk. The live single-chat path continues to own ``config.json``
and ``native-channel.json``. Migration is never started from Bridge startup.

``binding_id`` is the durable channel id: reconnecting the same pin keeps it.
Each channel has its own pin and ``binding_epoch``. Document ownership
(tab, document, lease hash, Bridge generation, TTL) is temporary. Validity
does not depend on the PID of a one-shot native host. The lease secret is
returned only at confirm time and is not written to disk.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from copy import deepcopy
from pathlib import Path

from cli_dispatcher.atomic_state import write_state
from cli_dispatcher.native_channel import (
    BINDING_RE,
    PIN_RE,
    read_live_bridge_generation,
)

FORMAT_NAME = 'gpt-channels'
FORMAT_VERSION = 1
STORE_NAME = 'gpt-channels.json'
MIGRATE_FORMAT = 'gpt-channels-migrate'
MIGRATE_VERSION = 1
_STATES = ('waiting_document', 'connected', 'disconnected')
_LABEL_MAX = 40
_LOCK_WAIT_S = 10.0
_DEFAULT_LEASE_TTL_S = 300.0
_CLOCK = time.time


def set_clock(clock) -> None:
    global _CLOCK
    _CLOCK = time.time if clock is None else clock


def _clock() -> float:
    return float(_CLOCK())


_THREAD_LOCKS: dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


class ChannelRegistryError(ValueError):
    """Refusal with a stable storage-layer reason."""


def _now() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def _normalize_pin(pin: str) -> str:
    if not isinstance(pin, str) or not PIN_RE.fullmatch(pin):
        raise ChannelRegistryError('pin_invalid')
    return pin.lower()


def _normalize_binding(binding_id: str) -> str:
    if not isinstance(binding_id, str) or not BINDING_RE.fullmatch(binding_id):
        raise ChannelRegistryError('binding_invalid')
    return binding_id


def _safe_label(title) -> str:
    try:
        return _normalize_label(title)
    except ChannelRegistryError:
        return ''


def _normalize_label(title) -> str:
    if title in (None, ''):
        return ''
    if not isinstance(title, str):
        raise ChannelRegistryError('label_invalid')
    text = ' '.join(title.split())
    if not text:
        return ''
    if len(text) > _LABEL_MAX or any(ord(ch) < 32 for ch in text):
        raise ChannelRegistryError('label_invalid')
    return text


def _empty_store() -> dict:
    return dict(format=FORMAT_NAME, version=FORMAT_VERSION, channels=[])


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _lease_hash(lease: str) -> str:
    return hashlib.sha256(lease.encode('utf-8')).hexdigest()


def _lease_expired(document: dict | None, *, now: float | None = None) -> bool:
    if not isinstance(document, dict):
        return True
    expires = document.get('expires_at')
    if not isinstance(expires, (int, float)):
        return True
    return float(expires) <= float(now if now is not None else _clock())


def _thread_lock_for(path: Path) -> threading.RLock:
    try:
        key = os.path.normcase(str(path.resolve()))
    except OSError:
        key = os.path.normcase(str(path))
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
        return lock


class _StoreLock:
    """Process-thread lock plus an OS file lock around one registry file."""

    def __init__(self, store_path: Path):
        self.store_path = Path(store_path)
        self.lock_path = Path(str(store_path) + '.lock')
        self._thread_lock = _thread_lock_for(self.store_path)
        self._handle = None

    def __enter__(self):
        self._thread_lock.acquire()
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle = self.lock_path.open('a+b')
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b'0')
                handle.flush()
            deadline = time.monotonic() + _LOCK_WAIT_S
            while True:
                try:
                    handle.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._handle = handle
                    return self
                except OSError:
                    if time.monotonic() >= deadline:
                        handle.close()
                        raise ChannelRegistryError('store_busy')
                    time.sleep(0.02)
        except Exception:
            self._thread_lock.release()
            raise

    def __exit__(self, *args):
        handle = self._handle
        self._handle = None
        try:
            if handle is not None and not handle.closed:
                try:
                    handle.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                finally:
                    handle.close()
        finally:
            self._thread_lock.release()


def read_legacy_single_channel(config_path: Path) -> dict:
    """Read the live one-channel files as a view. Does not write or migrate."""
    path = Path(config_path)
    from cli_dispatcher.native_channel import read_config, read_epoch
    config = read_config(path)
    pin = config.get('pin')
    binding_id = config.get('binding_id')
    if not isinstance(pin, str) or not PIN_RE.fullmatch(pin):
        raise ChannelRegistryError('legacy_pin_invalid')
    if not isinstance(binding_id, str) or not BINDING_RE.fullmatch(binding_id):
        raise ChannelRegistryError('legacy_binding_invalid')
    epoch_state = read_epoch(path.parent)
    epoch = config.get('binding_epoch')
    if type(epoch) is not int or epoch <= 0:
        epoch = int(epoch_state.get('epoch') or 0)
    if epoch_state.get('binding_id') and epoch_state.get('binding_id') != binding_id:
        raise ChannelRegistryError('legacy_binding_mismatch')
    if epoch_state.get('pin') and str(epoch_state.get('pin')).lower() != pin.lower():
        raise ChannelRegistryError('legacy_pin_mismatch')
    if epoch_state.get('epoch') and epoch and int(epoch_state['epoch']) != int(epoch):
        raise ChannelRegistryError('legacy_epoch_mismatch')
    return dict(
        binding_id=binding_id,
        pin=pin.lower(),
        binding_epoch=int(epoch or 0),
        source='legacy_single_channel',
        document=None,
        state='waiting_document',
    )


def read_confirmed_legacy_binding(config_path: Path) -> dict:
    """Trustworthy one-channel membership. Incomplete files are refused."""
    path = Path(config_path)
    try:
        raw = path.read_text(encoding='utf-8')
        config = json.loads(raw)
    except OSError as exc:
        raise ChannelRegistryError('legacy_unreadable') from exc
    except (TypeError, ValueError) as exc:
        raise ChannelRegistryError('legacy_unreadable') from exc
    if not isinstance(config, dict) or not config:
        raise ChannelRegistryError('legacy_unreadable')
    view = read_legacy_single_channel(path)
    native_path = path.parent / 'native-channel.json'
    if not native_path.is_file():
        raise ChannelRegistryError('legacy_incomplete')
    try:
        native = json.loads(native_path.read_text(encoding='utf-8'))
    except (OSError, TypeError, ValueError) as exc:
        raise ChannelRegistryError('legacy_incomplete') from exc
    if not isinstance(native, dict):
        raise ChannelRegistryError('legacy_incomplete')
    native_pin = native.get('pin')
    native_binding = native.get('binding_id')
    native_epoch = native.get('epoch')
    if (not isinstance(native_pin, str) or not PIN_RE.fullmatch(native_pin)
            or not isinstance(native_binding, str) or not BINDING_RE.fullmatch(native_binding)
            or type(native_epoch) is not int or native_epoch < 1):
        raise ChannelRegistryError('legacy_incomplete')
    if view['binding_epoch'] < 1:
        raise ChannelRegistryError('legacy_incomplete')
    if (native_binding != view['binding_id']
            or native_pin.lower() != view['pin']
            or int(native_epoch) != int(view['binding_epoch'])):
        if native_binding != view['binding_id']:
            raise ChannelRegistryError('legacy_binding_mismatch')
        if native_pin.lower() != view['pin']:
            raise ChannelRegistryError('legacy_pin_mismatch')
        raise ChannelRegistryError('legacy_epoch_mismatch')
    return view


def migrate_legacy_single_channel(store_path: Path, config_path: Path) -> dict:
    """Copy a confirmed one-channel binding into the registry. Does not touch legacy files."""
    registry = GptChannelRegistry(store_path)
    return registry.migrate_from_legacy(config_path)


def _read_store_rows(root) -> list[dict] | None:
    """Raw channel rows, or None when the store cannot be trusted.

    Deliberately lock-free: ``write_state`` publishes by atomic replace, so a
    reader either sees the previous or the new file, never a partial one. This
    runs on every executor stop check and must not queue behind the registry lock.
    """
    try:
        data = json.loads((Path(root) / STORE_NAME).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get('format') != FORMAT_NAME:
        return None
    channels = data.get('channels')
    if not isinstance(channels, list):
        return None
    return [row for row in channels if isinstance(row, dict)]


def screen_channel_stamp(root, *, binding_id, binding_epoch, pin=None) -> dict:
    """Admission verdict for one isolated channel, read from that channel.

    The one-channel ``screen_capture`` compares a stamp with the single live
    ``config.json`` binding. In isolated mode every chat owns its own binding and
    epoch, so the same rule is applied per channel: unknown binding, disconnected
    channel, stale epoch or a foreign pin are refused. Reads only.
    """
    if not isinstance(binding_id, str) or not binding_id:
        return dict(allowed=False, reason='binding_missing')
    if type(binding_epoch) is not int or binding_epoch < 1:
        return dict(allowed=False, reason='unstamped_after_rebind')
    rows = _read_store_rows(root)
    if rows is None:
        return dict(allowed=False, reason='channel_unavailable')
    match = [row for row in rows if row.get('binding_id') == binding_id]
    if not match:
        return dict(allowed=False, reason='channel_missing')
    if len(match) > 1:
        return dict(allowed=False, reason='binding_ambiguous')
    channel = match[0]
    if channel.get('state') == 'disconnected':
        return dict(allowed=False, reason='channel_disconnected')
    if int(channel.get('binding_epoch') or 0) != binding_epoch:
        return dict(allowed=False, reason='epoch_stale')
    live_pin = str(channel.get('pin') or '')
    if pin is not None and live_pin != str(pin):
        return dict(allowed=False, reason='pin_mismatch')
    return dict(allowed=True, reason='current', binding_id=binding_id, pin=live_pin)


class GptChannelRegistry:
    """JSON registry of conversation channels. Lease secrets stay off disk."""

    def __init__(self, path: Path, *, generation_root: Path | None = None):
        self.path = Path(path)
        self.generation_root = Path(generation_root) if generation_root is not None else self.path.parent
        self._live_leases: dict[str, str] = {}
        self._data = _empty_store()
        with self._locked():
            self._data = self._read_store(drop_stale_owners=True)
            self._recover_interrupted_migration()

    def register(self, pin: str, *, project_container: str | None = None) -> dict:
        pin = _normalize_pin(pin)
        with self._locked():
            self._sync()
            matches = self._channels_for_pin(pin, include_disconnected=True)
            active = [row for row in matches if row['state'] != 'disconnected']
            if len(active) > 1 or (not active and len(matches) > 1):
                raise ChannelRegistryError('pin_ambiguous')
            if active:
                channel = active[0]
                if project_container and channel.get('project_container') not in (None, project_container):
                    raise ChannelRegistryError('project_container_mismatch')
                if project_container and not channel.get('project_container'):
                    channel['project_container'] = project_container
                    self._touch(channel, 'reregister')
                    self._save()
                return self._public(channel)
            if matches:
                channel = matches[0]
                channel['state'] = 'waiting_document'
                channel['document'] = None
                self._live_leases.pop(channel['binding_id'], None)
                if project_container:
                    channel['project_container'] = project_container
                self._touch(channel, 'reconnect')
                self._save()
                return self._public(channel)
            channel = dict(
                binding_id=secrets.token_hex(16),
                pin=pin,
                binding_epoch=1,
                project_container=project_container,
                state='waiting_document',
                document=None,
                created_at=_now(),
                updated_at=_now(),
                history=[dict(at=_now(), event='register')],
                auto_send='disarmed',
                auto_return='disarmed',
                channel_stopped=False,
                label='',
            )
            self._data['channels'].append(channel)
            self._save()
            return self._public(channel)

    def set_automation(self, binding_id: str, *, auto_send=None, auto_return=None,
                       channel_stopped=None) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            if auto_send is not None:
                channel['auto_send'] = 'on' if auto_send in (True, 'on') else 'disarmed'
            if auto_return is not None:
                channel['auto_return'] = 'on' if auto_return in (True, 'on') else 'disarmed'
            if channel_stopped is not None:
                channel['channel_stopped'] = bool(channel_stopped)
            self._touch(channel, 'automation')
            self._save()
            return self._public(channel)

    def rename(self, binding_id: str, title: str) -> dict:
        """Change the display label. Binding, pin, epoch and history stay."""
        label = _normalize_label(title)
        if not label:
            raise ChannelRegistryError('label_invalid')
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            channel['label'] = label
            self._touch(channel, 'rename')
            self._save()
            return self._public(channel)

    def get(self, binding_id: str) -> dict:
        with self._locked():
            self._sync()
            return self._public(self._require(binding_id))

    def get_by_pin(self, pin: str) -> dict:
        pin = _normalize_pin(pin)
        with self._locked():
            self._sync()
            matches = self._channels_for_pin(pin, include_disconnected=False)
            if not matches:
                disconnected = self._channels_for_pin(pin, include_disconnected=True)
                if len(disconnected) > 1:
                    raise ChannelRegistryError('pin_ambiguous')
                raise ChannelRegistryError('channel_missing')
            if len(matches) > 1:
                raise ChannelRegistryError('pin_ambiguous')
            return self._public(matches[0])

    def list_channels(self) -> list[dict]:
        with self._locked():
            self._sync()
            return [self._public(row) for row in self._data['channels']]

    def attach_document(self, binding_id: str, *, pin: str, tab_id: int,
                        document_id: str, lease: str, ttl_s: float = _DEFAULT_LEASE_TTL_S) -> dict:
        if not isinstance(lease, str) or len(lease) < 16:
            raise ChannelRegistryError('lease_invalid')
        return self.confirm_document(
            binding_id, pin=pin, tab_id=tab_id, document_id=document_id,
            lease=lease, ttl_s=ttl_s)

    def confirm_document(self, binding_id: str, *, pin: str, tab_id: int,
                         document_id: str, lease: str | None = None,
                         ttl_s: float = _DEFAULT_LEASE_TTL_S) -> dict:
        pin = _normalize_pin(pin)
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            if channel['state'] == 'disconnected':
                raise ChannelRegistryError('channel_disconnected')
            if channel['pin'] != pin:
                raise ChannelRegistryError('pin_mismatch')
            if not isinstance(document_id, str) or not document_id:
                raise ChannelRegistryError('document_invalid')
            if type(tab_id) is not int:
                raise ChannelRegistryError('tab_invalid')
            if type(ttl_s) not in (int, float) or float(ttl_s) <= 0:
                raise ChannelRegistryError('lease_invalid')
            current = channel.get('document')
            if current and current.get('document_id') != document_id:
                raise ChannelRegistryError('document_owner_busy')
            owner = self._document_owner(document_id)
            if owner and owner['binding_id'] != channel['binding_id']:
                raise ChannelRegistryError('document_ambiguous')
            issued = lease if isinstance(lease, str) and lease else secrets.token_hex(32)
            if len(issued) < 16:
                raise ChannelRegistryError('lease_invalid')
            generation = self._require_generation()
            channel['document'] = dict(
                tab_id=tab_id,
                document_id=document_id,
                epoch=channel['binding_epoch'],
                lease_sha256=_lease_hash(issued),
                expires_at=_clock() + float(ttl_s),
                bridge_generation=generation,
            )
            channel['state'] = 'connected'
            self._live_leases[channel['binding_id']] = issued
            self._touch(channel, 'confirm_document')
            self._save()
            public = self._public(channel)
            public['document'] = dict(public['document'], lease=issued)
            return public

    def verify_owner(self, binding_id: str, *, pin: str, document_id: str,
                     lease: str, epoch: int) -> dict:
        with self._locked():
            channel = self._require_live_owner(
                binding_id, pin=pin, document_id=document_id, lease=lease, epoch=epoch)
            return self._public(channel)

    def verify_document_stamp(self, binding_id: str, *, pin: str, document_id: str,
                              tab_id: int, lease_hash: str, epoch: int) -> dict:
        """Authorize a stored capture from the lease hash. The secret is not required."""
        pin = _normalize_pin(pin)
        if type(tab_id) is not int:
            raise ChannelRegistryError('tab_invalid')
        if not isinstance(lease_hash, str) or not lease_hash:
            raise ChannelRegistryError('lease_stale')
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            self._assert_epoch(epoch, channel)
            if channel['state'] == 'disconnected':
                raise ChannelRegistryError('channel_disconnected')
            if channel['pin'] != pin:
                raise ChannelRegistryError('pin_mismatch')
            document = channel.get('document')
            if not document:
                raise ChannelRegistryError('owner_missing')
            if document.get('document_id') != document_id:
                raise ChannelRegistryError('document_mismatch')
            if document.get('tab_id') != tab_id:
                raise ChannelRegistryError('tab_mismatch')
            if _lease_expired(document):
                self._drop_owner(channel, 'lease_expired')
                self._save()
                raise ChannelRegistryError('lease_expired')
            self._assert_generation(document)
            expected = document.get('lease_sha256')
            if (not isinstance(expected, str)
                    or not hmac.compare_digest(expected, lease_hash)):
                raise ChannelRegistryError('lease_stale')
            return self._public(channel)

    def renew_owner(self, binding_id: str, *, pin: str, document_id: str,
                    lease: str, epoch: int, ttl_s: float = _DEFAULT_LEASE_TTL_S) -> dict:
        if type(ttl_s) not in (int, float) or float(ttl_s) <= 0:
            raise ChannelRegistryError('lease_invalid')
        with self._locked():
            channel = self._require_live_owner(
                binding_id, pin=pin, document_id=document_id, lease=lease, epoch=epoch)
            document = channel['document']
            document['expires_at'] = _clock() + float(ttl_s)
            self._live_leases[channel['binding_id']] = lease
            self._touch(channel, 'renew_owner')
            self._save()
            public = self._public(channel)
            public['document'] = dict(public['document'], lease=lease)
            return public

    def release_document(self, binding_id: str, *, document_id: str, lease: str) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            document = channel.get('document')
            if not document or document.get('document_id') != document_id:
                return self._public(channel)
            expected = document.get('lease_sha256')
            if (not isinstance(lease, str) or not isinstance(expected, str)
                    or not hmac.compare_digest(expected, _lease_hash(lease))):
                raise ChannelRegistryError('lease_stale')
            self._drop_owner(channel, 'release_document')
            self._save()
            return self._public(channel)

    def reload_document(self, binding_id: str, *, pin: str, tab_id: int,
                        old_document_id: str, new_document_id: str,
                        ttl_s: float = _DEFAULT_LEASE_TTL_S) -> dict:
        pin = _normalize_pin(pin)
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            if channel['pin'] != pin:
                raise ChannelRegistryError('pin_mismatch')
            document = channel.get('document')
            if not document or document.get('document_id') != old_document_id:
                raise ChannelRegistryError('document_mismatch')
            if not isinstance(new_document_id, str) or not new_document_id:
                raise ChannelRegistryError('document_invalid')
            if new_document_id == old_document_id:
                raise ChannelRegistryError('document_invalid')
            self._drop_owner(channel, 'reload_document')
            self._save()
        return self.confirm_document(
            binding_id, pin=pin, tab_id=tab_id, document_id=new_document_id, ttl_s=ttl_s)

    def observe_document(self, *, pin: str, tab_id: int, document_id: str) -> dict:
        pin = _normalize_pin(pin)
        if type(tab_id) is not int:
            raise ChannelRegistryError('tab_invalid')
        if not isinstance(document_id, str) or not document_id:
            raise ChannelRegistryError('document_invalid')
        with self._locked():
            self._sync()
            owner = self._document_owner(document_id)
            released = None
            if owner and owner['pin'] != pin:
                released = owner['binding_id']
                self._drop_owner(owner, 'spa_navigate')
                self._save()
            return dict(
                pin=pin,
                tab_id=tab_id,
                document_id=document_id,
                released_binding_id=released,
                claimed_binding_id=None,
            )

    def revoke_owner(self, binding_id: str) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            self._drop_owner(channel, 'revoke_owner')
            self._save()
            return self._public(channel)

    def detach_document(self, binding_id: str) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            self._drop_owner(channel, 'detach_document')
            self._save()
            return self._public(channel)

    def bump_epoch(self, binding_id: str) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            if channel['state'] == 'disconnected':
                raise ChannelRegistryError('channel_disconnected')
            channel['binding_epoch'] = int(channel['binding_epoch']) + 1
            if channel.get('document'):
                channel['document']['epoch'] = channel['binding_epoch']
            self._touch(channel, 'bump_epoch')
            self._save()
            return self._public(channel)

    def require_epoch(self, binding_id: str, epoch: int) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            self._assert_epoch(epoch, channel)
            return self._public(channel)

    def disconnect(self, binding_id: str) -> dict:
        with self._locked():
            self._sync()
            channel = self._require(binding_id)
            channel['state'] = 'disconnected'
            channel['document'] = None
            self._live_leases.pop(channel['binding_id'], None)
            self._touch(channel, 'disconnect')
            self._save()
            return self._public(channel)

    def resolve_with_legacy(self, pin: str, legacy: dict) -> dict:
        """Refuse to pick a winner when the store and the live one-channel view disagree."""
        pin = _normalize_pin(pin)
        with self._locked():
            self._sync()
            current = None
            try:
                matches = self._channels_for_pin(pin, include_disconnected=False)
                if not matches:
                    disconnected = self._channels_for_pin(pin, include_disconnected=True)
                    if len(disconnected) > 1:
                        raise ChannelRegistryError('pin_ambiguous')
                    current = None
                elif len(matches) > 1:
                    raise ChannelRegistryError('pin_ambiguous')
                else:
                    current = self._public(matches[0])
            except ChannelRegistryError as exc:
                if str(exc) != 'channel_missing':
                    raise
            if not isinstance(legacy, dict) or legacy.get('source') != 'legacy_single_channel':
                raise ChannelRegistryError('legacy_view_invalid')
            if str(legacy.get('pin') or '').lower() != pin:
                raise ChannelRegistryError('legacy_pin_mismatch')
            if type(legacy.get('binding_epoch')) is not int or int(legacy.get('binding_epoch')) < 1:
                raise ChannelRegistryError('epoch_invalid')
            if current is None:
                return deepcopy(legacy)
            if (current['binding_id'] != legacy.get('binding_id')
                    or int(current['binding_epoch']) != int(legacy.get('binding_epoch') or 0)):
                raise ChannelRegistryError('channel_ambiguous')
            return current

    def migrate_from_legacy(self, config_path: Path) -> dict:
        config_path = Path(config_path)
        with self._locked():
            self._sync()
            self._recover_interrupted_migration()
            view = read_confirmed_legacy_binding(config_path)
            existing = self._channel_for_legacy(view)
            if existing is not None:
                self._clear_migrate_journal()
                return self._public(existing)
            channel = dict(
                binding_id=view['binding_id'],
                pin=view['pin'],
                binding_epoch=int(view['binding_epoch']),
                project_container=None,
                state='waiting_document',
                document=None,
                created_at=_now(),
                updated_at=_now(),
                history=[dict(at=_now(), event='migrate_legacy')],
            )
            journal = dict(
                format=MIGRATE_FORMAT,
                version=MIGRATE_VERSION,
                channel=deepcopy(channel),
                config_path=str(config_path),
                config_sha256=_sha256_file(config_path),
                native_sha256=_sha256_file(config_path.parent / 'native-channel.json'),
            )
            write_state(self._journal_path(), json.dumps(journal, ensure_ascii=False, indent=2))
            self._data['channels'].append(channel)
            self._save()
            self._clear_migrate_journal()
            return self._public(channel)

    def _locked(self):
        return _StoreLock(self.path)

    def _journal_path(self) -> Path:
        return Path(str(self.path) + '.migrate')

    def _clear_migrate_journal(self) -> None:
        journal = self._journal_path()
        if journal.is_file():
            journal.unlink()

    def _sync(self) -> None:
        self._data = self._read_store(drop_stale_owners=True)
        self._recover_interrupted_migration()

    def _require_generation(self) -> str:
        generation = read_live_bridge_generation(self.generation_root)
        if not generation:
            raise ChannelRegistryError('generation_missing')
        return generation

    def _assert_generation(self, document: dict) -> None:
        live = read_live_bridge_generation(self.generation_root)
        stamped = document.get('bridge_generation')
        if not live:
            raise ChannelRegistryError('generation_missing')
        if not isinstance(stamped, str) or stamped != live:
            raise ChannelRegistryError('generation_stale')

    def _require_live_owner(self, binding_id: str, *, pin: str, document_id: str,
                            lease: str, epoch: int) -> dict:
        pin = _normalize_pin(pin)
        self._sync()
        channel = self._require(binding_id)
        self._assert_epoch(epoch, channel)
        if channel['state'] == 'disconnected':
            raise ChannelRegistryError('channel_disconnected')
        if channel['pin'] != pin:
            raise ChannelRegistryError('pin_mismatch')
        document = channel.get('document')
        if not document:
            raise ChannelRegistryError('owner_missing')
        if document.get('document_id') != document_id:
            raise ChannelRegistryError('document_mismatch')
        if type(document.get('tab_id')) is not int:
            raise ChannelRegistryError('tab_invalid')
        if _lease_expired(document):
            self._drop_owner(channel, 'lease_expired')
            self._save()
            raise ChannelRegistryError('lease_expired')
        self._assert_generation(document)
        expected = document.get('lease_sha256')
        if (not isinstance(lease, str) or not isinstance(expected, str)
                or not hmac.compare_digest(expected, _lease_hash(lease))):
            raise ChannelRegistryError('lease_stale')
        return channel

    def _assert_epoch(self, epoch: int, channel: dict) -> None:
        if type(epoch) is not int or epoch < 1:
            raise ChannelRegistryError('epoch_invalid')
        if epoch != int(channel['binding_epoch']):
            raise ChannelRegistryError('epoch_stale')

    def _drop_owner(self, channel: dict, event: str) -> None:
        channel['document'] = None
        if channel['state'] != 'disconnected':
            channel['state'] = 'waiting_document'
        self._live_leases.pop(channel['binding_id'], None)
        self._touch(channel, event)

    def _channel_for_legacy(self, view: dict) -> dict | None:
        by_id = [row for row in self._data['channels'] if row.get('binding_id') == view['binding_id']]
        by_pin = [row for row in self._data['channels']
                  if row.get('pin') == view['pin'] and row.get('state') != 'disconnected']
        if len(by_id) > 1:
            raise ChannelRegistryError('binding_ambiguous')
        if len(by_pin) > 1:
            raise ChannelRegistryError('pin_ambiguous')
        if by_id:
            channel = by_id[0]
            if channel['pin'] != view['pin']:
                raise ChannelRegistryError('binding_conflict')
            if int(channel['binding_epoch']) != int(view['binding_epoch']):
                raise ChannelRegistryError('epoch_conflict')
            if by_pin and by_pin[0]['binding_id'] != channel['binding_id']:
                raise ChannelRegistryError('pin_conflict')
            return channel
        if by_pin:
            raise ChannelRegistryError('pin_conflict')
        return None

    def _recover_interrupted_migration(self) -> None:
        journal_path = self._journal_path()
        if not journal_path.is_file():
            return
        try:
            journal = json.loads(journal_path.read_text(encoding='utf-8'))
        except (OSError, TypeError, ValueError) as exc:
            raise ChannelRegistryError('migration_journal_unreadable') from exc
        if (not isinstance(journal, dict)
                or journal.get('format') != MIGRATE_FORMAT
                or journal.get('version') != MIGRATE_VERSION):
            raise ChannelRegistryError('migration_journal_invalid')
        planned = self._validate_channel(journal.get('channel'))
        config_path = journal.get('config_path')
        if isinstance(config_path, str) and config_path:
            cfg = Path(config_path)
            native = cfg.parent / 'native-channel.json'
            if (not cfg.is_file() or not native.is_file()
                    or _sha256_file(cfg) != journal.get('config_sha256')
                    or _sha256_file(native) != journal.get('native_sha256')):
                raise ChannelRegistryError('migration_source_changed')
        existing = [row for row in self._data['channels']
                    if row.get('binding_id') == planned['binding_id']]
        if existing:
            channel = existing[0]
            if (channel['pin'] != planned['pin']
                    or int(channel['binding_epoch']) != int(planned['binding_epoch'])):
                raise ChannelRegistryError('migration_conflict')
            self._clear_migrate_journal()
            return
        pin_taken = [row for row in self._data['channels']
                     if row.get('pin') == planned['pin'] and row.get('state') != 'disconnected']
        if pin_taken:
            raise ChannelRegistryError('migration_conflict')
        planned['document'] = None
        planned['state'] = 'waiting_document'
        self._data['channels'].append(planned)
        self._save()
        self._clear_migrate_journal()

    def _channels_for_pin(self, pin: str, *, include_disconnected: bool) -> list[dict]:
        rows = [row for row in self._data['channels'] if row.get('pin') == pin]
        if include_disconnected:
            return rows
        return [row for row in rows if row.get('state') != 'disconnected']

    def _require(self, binding_id: str) -> dict:
        binding_id = _normalize_binding(binding_id)
        found = [row for row in self._data['channels'] if row.get('binding_id') == binding_id]
        if not found:
            raise ChannelRegistryError('channel_missing')
        if len(found) > 1:
            raise ChannelRegistryError('binding_ambiguous')
        return found[0]

    def _document_owner(self, document_id: str) -> dict | None:
        owners = [row for row in self._data['channels']
                  if (row.get('document') or {}).get('document_id') == document_id]
        if len(owners) > 1:
            raise ChannelRegistryError('document_ambiguous')
        return owners[0] if owners else None

    def _touch(self, channel: dict, event: str) -> None:
        channel['updated_at'] = _now()
        history = list(channel.get('history') or [])
        history.append(dict(at=channel['updated_at'], event=event))
        channel['history'] = history[-32:]

    def _public(self, channel: dict) -> dict:
        row = deepcopy(channel)
        document = row.get('document')
        if isinstance(document, dict):
            row['document'] = dict(document)
            row['document'].pop('lease_sha256', None)
            row['document'].pop('bridge_generation', None)
            row['document'].pop('owner_pid', None)
            row['document'].pop('owner_created', None)
            row['document'].pop('owner_generation', None)
            lease = self._live_leases.get(row['binding_id'])
            if lease:
                row['document']['lease'] = lease
        return row

    def _read_store(self, *, drop_stale_owners: bool) -> dict:
        if not self.path.is_file():
            return _empty_store()
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError) as exc:
            raise ChannelRegistryError('store_unreadable') from exc
        if not isinstance(data, dict) or data.get('format') != FORMAT_NAME:
            raise ChannelRegistryError('store_format_invalid')
        if data.get('version') != FORMAT_VERSION:
            raise ChannelRegistryError('store_version_unsupported')
        channels = data.get('channels')
        if not isinstance(channels, list):
            raise ChannelRegistryError('store_format_invalid')
        cleaned = []
        bindings: dict[str, int] = {}
        dropped = False
        now = _clock()
        live_generation = read_live_bridge_generation(self.generation_root)
        for raw in channels:
            channel = self._validate_channel(raw)
            document = channel.get('document')
            stale = bool(document) or channel['state'] == 'connected'
            live = (isinstance(document, dict) and document.get('lease_sha256')
                    and live_generation
                    and document.get('bridge_generation') == live_generation
                    and not _lease_expired(document, now=now))
            if drop_stale_owners and stale and not live:
                channel['document'] = None
                if channel['state'] == 'connected':
                    channel['state'] = 'waiting_document'
                dropped = True
            cleaned.append(channel)
            bindings[channel['binding_id']] = bindings.get(channel['binding_id'], 0) + 1
        if any(count > 1 for count in bindings.values()):
            raise ChannelRegistryError('binding_ambiguous')
        data = dict(format=FORMAT_NAME, version=FORMAT_VERSION, channels=cleaned)
        if drop_stale_owners and dropped:
            self._data = data
            self._save()
        return data

    def _validate_channel(self, raw) -> dict:
        if not isinstance(raw, dict):
            raise ChannelRegistryError('store_format_invalid')
        pin = _normalize_pin(raw.get('pin'))
        binding_id = _normalize_binding(raw.get('binding_id'))
        epoch = raw.get('binding_epoch')
        if type(epoch) is not int or epoch < 1:
            raise ChannelRegistryError('epoch_invalid')
        state = raw.get('state') or 'waiting_document'
        if state not in _STATES:
            raise ChannelRegistryError('state_invalid')
        document = raw.get('document')
        if document is not None and not isinstance(document, dict):
            raise ChannelRegistryError('document_invalid')
        history = raw.get('history') if isinstance(raw.get('history'), list) else []
        cleaned_document = None
        if document:
            cleaned_document = dict(
                tab_id=document.get('tab_id'),
                document_id=document.get('document_id'),
                epoch=document.get('epoch'),
                lease_sha256=document.get('lease_sha256'),
                expires_at=document.get('expires_at'),
                bridge_generation=document.get('bridge_generation'),
            )
        return dict(
            binding_id=binding_id,
            pin=pin,
            binding_epoch=epoch,
            project_container=raw.get('project_container'),
            state=state,
            document=cleaned_document,
            created_at=raw.get('created_at') or _now(),
            updated_at=raw.get('updated_at') or _now(),
            history=history[-32:],
            auto_send='on' if raw.get('auto_send') in (True, 'on') else 'disarmed',
            auto_return='on' if raw.get('auto_return') in (True, 'on') else 'disarmed',
            channel_stopped=bool(raw.get('channel_stopped')),
            label=_safe_label(raw.get('label')),
        )

    def _save(self) -> None:
        payload = dict(format=FORMAT_NAME, version=FORMAT_VERSION, channels=[])
        for channel in self._data['channels']:
            row = deepcopy(channel)
            document = row.get('document')
            if isinstance(document, dict):
                document = dict(document)
                document.pop('lease', None)
                row['document'] = document
            payload['channels'].append(row)
        try:
            write_state(self.path, json.dumps(payload, ensure_ascii=False, indent=2))
        except Exception:
            try:
                self._data = self._read_store(drop_stale_owners=False)
            except ChannelRegistryError:
                pass
            raise
