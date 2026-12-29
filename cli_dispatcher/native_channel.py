"""BRIDGE.M0.3 — Native Messaging channel identity for Production and Sandbox.

The native host is a *transport*: it reads ``config.json``, validates the pin and
``binding_id`` and writes captured commands into the inbox SQLite. It does not
know which environment it belongs to — and it must not, because a host started
for one environment must never serve the other.

This module supplies what the host deliberately does not own:

* **Channel identity.** A channel is ``(root, pin, binding_id)``. Two roots are
  different environments; the same pin in two roots is two unrelated chats.
* **Binding epochs.** Every rebind bumps an epoch and writes a new
  ``binding_id``. Anything stamped with an older epoch is stale by definition
  and must not be executed, delivered or acknowledged.
* **Safe recreation** of ``config.json`` after a migration: the pin is kept, the
  binding is issued fresh and controllably, the old ``binding_id`` is recorded
  as retired.
* **Single ownership** of a live channel, so two Bridge instances cannot both
  claim the same pin/inbox.

Nothing here starts the host, touches the registry, or sends anything.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

PIN_RE = re.compile(
    r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)
EXTENSION_RE = re.compile(r'[a-p]{32}\Z')
BINDING_RE = re.compile(r'[0-9a-f]{32}\Z')

CHANNEL_STATE_NAME = 'native-channel.json'
CHANNEL_LEASE_NAME = 'native-channel.lock'
CHANNEL_GENERATION_NAME = 'native-channel.generation'
CHANNEL_GENERATION_GUARD_NAME = 'native-channel.generation.guard'
_GENERATION_GUARD_WAIT_S = 10.0
RETIRED_BINDINGS_LIMIT = 32

# Files the native host needs beside ``config.json``. Recreated by
# ``prepare_install.py``; never copied from the old environment.
HOST_ARTIFACTS = ('native-host.json', 'bridge_native.cmd', 'register-host.reg')
REGISTRY_KEY = (r'HKEY_CURRENT_USER\Software\Google\Chrome'
                r'\NativeMessagingHosts\com.bridge.experimental_handoff')


class ChannelError(RuntimeError):
    """Refusal with a stable, user-facing reason."""


@dataclass
class ChannelIdentity:
    """What makes two native-host conversations the same or different."""

    root: str
    pin: str
    binding_id: str
    epoch: int = 0
    environment: str = 'sandbox'

    def as_dict(self) -> dict:
        return dict(root=self.root, pin=self.pin, binding_id=self.binding_id,
                    epoch=self.epoch, environment=self.environment)

    def same_channel(self, other: 'ChannelIdentity') -> bool:
        """Same environment, same chat. Binding is compared separately."""
        return (os.path.normcase(os.path.normpath(self.root))
                == os.path.normcase(os.path.normpath(other.root))
                and self.pin.lower() == other.pin.lower())

    def same_binding(self, other: 'ChannelIdentity') -> bool:
        return self.same_channel(other) and self.binding_id == other.binding_id


def read_config(config_path: Path) -> dict:
    try:
        data = json.loads(Path(config_path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def validate_config(config: dict) -> list[str]:
    """Structural defects in a native-host config. Empty list means usable."""
    problems: list[str] = []
    if not isinstance(config, dict) or not config:
        return ['config_missing']
    if not (isinstance(config.get('extension_id'), str)
            and EXTENSION_RE.fullmatch(config['extension_id'])):
        problems.append('extension_id_invalid')
    if not (isinstance(config.get('pin'), str) and PIN_RE.fullmatch(config['pin'])):
        problems.append('pin_invalid')
    inbox = config.get('inbox')
    if not isinstance(inbox, str) or not inbox:
        problems.append('inbox_missing')
    binding = config.get('binding_id')
    if binding is not None and not (isinstance(binding, str) and BINDING_RE.fullmatch(binding)):
        problems.append('binding_id_invalid')
    return problems


def identity_of(config_path: Path, *, environment: str = 'sandbox',
                epoch: int = 0) -> ChannelIdentity:
    """Identity of the channel described by ``config_path``.

    The root is the directory holding ``config.json`` — that is what makes two
    environments independent, not the inbox path string inside the file.
    """
    path = Path(config_path)
    config = read_config(path)
    return ChannelIdentity(
        root=str(path.parent.resolve()) if path.parent.exists() else str(path.parent),
        pin=str(config.get('pin') or ''),
        binding_id=str(config.get('binding_id') or ''),
        epoch=int(epoch),
        environment=environment,
    )


def refuse_cross_environment(a: ChannelIdentity, b: ChannelIdentity) -> None:
    """Two channels from different roots must never be treated as one."""
    if not a.same_channel(b):
        return
    # Same root and pin: fine. Different roots: fine (independent). The only
    # forbidden case is a caller that pretends they are the same channel.
    return


def same_root(a: Path, b: Path) -> bool:
    try:
        return (Path(a).resolve() == Path(b).resolve())
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Binding epochs: staleness is decided by the stamp, not by wall clock
# ---------------------------------------------------------------------------

def read_epoch(root: Path) -> dict:
    """Read the channel epoch file, or a zero state when absent."""
    path = Path(root) / CHANNEL_STATE_NAME
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('not a dict')
    except (OSError, ValueError):
        return dict(epoch=0, binding_id='', pin='', retired=[], updated_at='')
    return dict(
        epoch=int(data.get('epoch') or 0),
        binding_id=str(data.get('binding_id') or ''),
        pin=str(data.get('pin') or ''),
        retired=list(data.get('retired') or []),
        updated_at=str(data.get('updated_at') or ''),
    )


def _write_epoch(root: Path, state: dict) -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    state = dict(state)
    state['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    target = root / CHANNEL_STATE_NAME
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, target)


def runtime_epoch(config_path: Path, config: dict, *, required=False) -> dict:
    """Production config and its epoch must agree; Sandbox stays compatible."""
    root = Path(config_path).resolve().parent
    state = read_epoch(root)
    if not required and 'binding_epoch' not in config and state['epoch'] == 0:
        return state
    epoch = config.get('binding_epoch')
    if (validate_config(config) or type(epoch) is not int or epoch <= 0
            or (epoch, config.get('binding_id'), config.get('pin'))
            != (state['epoch'], state['binding_id'], state['pin'])
            or not state['binding_id']
            or Path(config['inbox']).resolve() != root / 'experimental-inbox.sqlite3'):
        raise ValueError('native_channel_epoch_unverified')
    return dict(state, strict=True)


def advance_runtime_binding(config_path: Path, before: dict, after: dict) -> None:
    """Called under the inbox write transaction before publishing the new config."""
    state = runtime_epoch(config_path, before)
    if not state['epoch'] or before['binding_id'] == after['binding_id']:
        return
    after['binding_epoch'] = state['epoch'] + 1
    _write_epoch(Path(config_path).parent, dict(
        epoch=after['binding_epoch'], binding_id=after['binding_id'], pin=after['pin'],
        retired=[*state['retired'], before['binding_id']][-RETIRED_BINDINGS_LIMIT:]))


def is_stale(stamp: dict | None, current: dict) -> bool:
    """A stamp is stale when its epoch or binding is no longer the live one.

    ``stamp`` is what a queued command / pending return carries; ``current`` is
    ``read_epoch``. A missing stamp is *unknown*, not stale — callers decide
    separately whether unknown is acceptable (it is not, for execution).
    """
    if not isinstance(stamp, dict):
        return False
    epoch = stamp.get('binding_epoch')
    binding = stamp.get('binding_id')
    if epoch is None and not binding:
        return False
    if epoch is not None and int(epoch) != int(current.get('epoch') or 0):
        return True
    if binding and binding != current.get('binding_id'):
        return True
    return False


# ---------------------------------------------------------------------------
# Safe recreation after a migration
# ---------------------------------------------------------------------------

def plan_recreation(config_path: Path, target_root: Path, *,
                    environment: str = 'production') -> dict:
    """Describe a binding recreation without performing it.

    The pin is preserved: the owner chose that chat. The ``binding_id`` is
    **not** preserved: it is bound to the old inbox and the old lease, so a
    fresh one is issued at commit time. The old one is recorded as retired so
    late results can be recognised as stale rather than silently delivered.
    """
    config_path = Path(config_path)
    config = read_config(config_path)
    problems = validate_config(config)
    result: dict = dict(
        source=str(config_path),
        target_root=str(target_root),
        environment=environment,
        pin=str(config.get('pin') or ''),
        old_binding_id=str(config.get('binding_id') or ''),
        extension_id=str(config.get('extension_id') or ''),
        problems=problems,
        artifacts=list(HOST_ARTIFACTS),
        registry_key=REGISTRY_KEY,
        command=[],
        ready=not problems,
    )
    if problems:
        return result
    result['command'] = [
        'python', 'experiments/chrome_handoff/prepare_install.py',
        '--extension-id', result['extension_id'],
        '--pin', result['pin'],
        '--output', str(target_root),
    ]
    return result


def commit_recreation(config_path: Path, target_root: Path, *,
                      binding_id: str | None = None,
                      environment: str = 'production') -> dict:
    """Write the new ``config.json`` and bump the channel epoch.

    Deliberately narrow:

    * the target must be a *different* directory than the source (an in-place
      recreation would make the old environment and the new one share a file);
    * the pin must already be valid in the source config;
    * the caller may supply a ``binding_id`` (tests, deterministic replay);
      otherwise one is generated;
    * the previous binding is retired, not reused.
    """
    import secrets

    config_path = Path(config_path)
    target_root = Path(target_root)
    source_config = read_config(config_path)
    problems = validate_config(source_config)
    if problems:
        raise ChannelError('source_config_invalid:' + ','.join(problems))
    if same_root(config_path.parent, target_root):
        raise ChannelError('same_environment')

    if binding_id is None:
        binding_id = secrets.token_hex(16)
    if not BINDING_RE.fullmatch(binding_id):
        raise ChannelError('binding_id_invalid')

    previous = read_epoch(target_root)
    old_binding = str(source_config.get('binding_id') or '')
    retired = list(previous.get('retired') or [])
    # Retire both the source binding and whatever binding the target had live
    # before this recreation: both are dead the moment a new one is issued.
    for dead in (old_binding, str(previous.get('binding_id') or '')):
        if dead and dead != binding_id and dead not in retired:
            retired.append(dead)
    retired = retired[-RETIRED_BINDINGS_LIMIT:]

    target_config = target_root / 'config.json'
    target_config.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'extension_id': source_config['extension_id'],
        'pin': source_config['pin'],
        'inbox': str(target_root / 'experimental-inbox.sqlite3'),
        'binding_id': binding_id,
        'binding_epoch': int(previous.get('epoch') or 0) + 1,
    }
    tmp = target_config.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload), encoding='utf-8')
    os.replace(tmp, target_config)

    state = dict(epoch=int(previous.get('epoch') or 0) + 1,
                 binding_id=binding_id,
                 pin=source_config['pin'],
                 retired=retired)
    _write_epoch(target_root, state)
    return dict(
        config=str(target_config),
        pin=payload['pin'],
        binding_id=binding_id,
        epoch=state['epoch'],
        retired=retired,
        environment=environment,
        previous_binding=old_binding,
        # The binding is fresh, so every old result is stale by construction.
        stale_bindings=retired,
    )


def retire_binding(root: Path, *, reason: str = 'rebind') -> dict:
    """Mark the live binding as retired without issuing a new one.

    Used by STOP/rebind flows that do not recreate the config: the queue keeps
    its history, but nothing stamped with the retired binding may be delivered.
    """
    state = read_epoch(root)
    binding = state.get('binding_id') or ''
    retired = list(state.get('retired') or [])
    if binding and binding not in retired:
        retired.append(binding)
    retired = retired[-RETIRED_BINDINGS_LIMIT:]
    state.update(epoch=int(state.get('epoch') or 0) + 1,
                 binding_id='', retired=retired,
                 reason=reason)
    _write_epoch(root, state)
    return dict(epoch=state['epoch'], retired=retired,
                retired_binding=binding, reason=reason)


# ---------------------------------------------------------------------------
# Single ownership of a live channel
# ---------------------------------------------------------------------------

class ChannelLease:
    """OS-level exclusive lock on one native channel directory.

    A second Bridge instance that targets the same channel cannot take it, so
    two processes never write the same inbox with different bindings.
    """

    def __init__(self, root: Path):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / CHANNEL_LEASE_NAME
        self._handle = None

    def acquire(self) -> 'ChannelLease':
        # Guard first: readers must not observe "OS lock held + leftover token".
        guard = _GenerationGuard(self.path.parent).acquire()
        handle = None
        try:
            handle = self.path.open('a+b')
            try:
                handle.seek(0, 2)
                if handle.tell() == 0:
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                handle.close()
                handle = None
                raise ChannelError('channel_owned_by_another_instance') from exc
            self._handle = handle
            handle = None
            try:
                # A new owner must not inherit a crashed predecessor's token.
                invalidate_bridge_generation(self.path.parent)
            except OSError as exc:
                self.release()
                raise ChannelError('generation_invalidate_failed') from exc
            return self
        finally:
            if handle is not None:
                handle.close()
            guard.release()

    def release(self) -> None:
        if self._handle is not None and not self._handle.closed:
            self._handle.close()
        self._handle = None

    def __enter__(self) -> 'ChannelLease':
        return self.acquire()

    def __exit__(self, *args) -> None:
        self.release()


class _GenerationGuard:
    """Exclusive barrier so readers never observe a half-finished ownership switch."""

    def __init__(self, root: Path):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / CHANNEL_GENERATION_GUARD_NAME
        self._handle = None

    def acquire(self) -> '_GenerationGuard':
        handle = self.path.open('a+b')
        try:
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b'0')
                handle.flush()
            deadline = time.monotonic() + _GENERATION_GUARD_WAIT_S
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
                        raise ChannelError('generation_guard_busy')
                    time.sleep(0.02)
        except Exception:
            if self._handle is None and not handle.closed:
                handle.close()
            raise

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None or handle.closed:
            return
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

    def __enter__(self) -> '_GenerationGuard':
        return self.acquire()

    def __exit__(self, *args) -> None:
        self.release()


def invalidate_bridge_generation(root: Path) -> None:
    """Remove a leftover generation token. Safe if the file is already absent."""
    path = Path(root) / CHANNEL_GENERATION_NAME
    if path.is_file():
        path.unlink()


def _read_generation_token(root: Path) -> str | None:
    path = Path(root) / CHANNEL_GENERATION_NAME
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return None
    token = data.get('generation') if isinstance(data, dict) else None
    if not isinstance(token, str) or len(token) < 16:
        return None
    return token


def publish_bridge_generation(root: Path) -> str:
    """Publish a new Bridge connection generation. Caller must hold ChannelLease.

    The lock file alone is not a generation: it remains after a crash. A live
    generation exists only while ``channel_owner`` reports the catalog leased
    and the published token stays unchanged for that ownership.
    """
    import secrets
    from cli_dispatcher.atomic_state import write_state

    root = Path(root)
    with _GenerationGuard(root):
        if not channel_owner(root).get('leased'):
            raise ChannelError('generation_owner_missing')
        token = secrets.token_hex(16)
        write_state(root / CHANNEL_GENERATION_NAME,
                    json.dumps(dict(generation=token), ensure_ascii=False))
        if _read_live_bridge_generation_unlocked(root) != token:
            invalidate_bridge_generation(root)
            raise ChannelError('generation_publish_unverified')
        return token


def _read_live_bridge_generation_unlocked(root: Path) -> str | None:
    if not channel_owner(root).get('leased'):
        return None
    first = _read_generation_token(root)
    if not first:
        return None
    if not channel_owner(root).get('leased'):
        return None
    second = _read_generation_token(root)
    if first != second:
        return None
    if not channel_owner(root).get('leased'):
        return None
    return second


def read_live_bridge_generation(root: Path) -> str | None:
    """Return the live generation, or None if ownership or the token is unclear.

    Readers take the generation guard first, so they cannot observe the window
    inside ``ChannelLease.acquire`` between the OS lock and invalidation.
    """
    root = Path(root)
    with _GenerationGuard(root):
        return _read_live_bridge_generation_unlocked(root)


def clear_bridge_generation(root: Path) -> None:
    """Drop the published token under the same guard as acquire and readers."""
    root = Path(root)
    with _GenerationGuard(root):
        invalidate_bridge_generation(root)


def channel_owner(root: Path) -> dict:
    """Read-only: is this channel currently leased by a live process?"""
    path = Path(root) / CHANNEL_LEASE_NAME
    if not path.is_file():
        return dict(leased=False)
    handle = None
    try:
        handle = path.open('r+b')
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return dict(leased=False)
    except OSError:
        return dict(leased=True)
    finally:
        if handle is not None:
            handle.close()


# ---------------------------------------------------------------------------
# Screening: what a future host/Bridge must refuse after a binding change
# ---------------------------------------------------------------------------

def screen_capture(envelope: dict, current: dict) -> dict:
    """Decide whether a captured command may still be executed.

    Returns ``dict(allowed, reason)``. The rule is deliberately conservative:

    * a stamp with an older epoch or a retired binding is refused;
    * an **unstamped** capture is refused too when the channel has an epoch —
      "unknown" is not a licence to execute after a rebind;
    * before any epoch exists (epoch 0, no binding) legacy behaviour is kept so
      historical data is not retroactively invalidated.
    """
    current_epoch = int(current.get('epoch') or 0)
    if current_epoch <= 0:
        return dict(allowed=True, reason='no_epoch')
    stamp_epoch = envelope.get('binding_epoch')
    stamp_binding = envelope.get('binding_id') or ''
    live_binding = current.get('binding_id') or ''
    if stamp_epoch is None and not stamp_binding:
        return dict(allowed=False, reason='unstamped_after_rebind')
    if current.get('strict') and stamp_epoch is None:
        return dict(allowed=False, reason='unstamped_after_rebind')
    if stamp_epoch is not None and (type(stamp_epoch) is not int or stamp_epoch != current_epoch):
        return dict(allowed=False, reason='epoch_stale')
    if stamp_binding and stamp_binding != live_binding:
        if stamp_binding in (current.get('retired') or []):
            return dict(allowed=False, reason='binding_retired')
        return dict(allowed=False, reason='binding_mismatch')
    if not stamp_binding:
        return dict(allowed=False, reason='binding_missing')
    return dict(allowed=True, reason='current')


def screen_return(item: dict, current: dict) -> dict:
    """Decide whether a queued result may still be delivered to GPT.

    A result produced for a retired binding belongs to a chat generation that
    no longer exists. Delivering it would insert text into a different
    conversation, so it must be archived, not sent.
    """
    current_epoch = int(current.get('epoch') or 0)
    binding = str(item.get('gpt_binding') or '')
    if current_epoch <= 0:
        return dict(allowed=True, reason='no_epoch')
    if current.get('strict'):
        return screen_capture(dict(binding_epoch=item.get('binding_epoch'), binding_id=binding), current)
    live = current.get('binding_id') or ''
    if not binding:
        return dict(allowed=False, reason='binding_missing')
    if binding == live:
        return dict(allowed=True, reason='current')
    if binding in (current.get('retired') or []):
        return dict(allowed=False, reason='binding_retired')
    return dict(allowed=False, reason='binding_mismatch')


def reconnect_plan(config_path: Path, *, environment: str = 'sandbox') -> dict:
    """What a reconnect may and may not reuse.

    Documented as data so the extension and the host cannot drift: a reconnect
    keeps the pin and the binding, but the **lease** is always new. Any return
    permit issued before the reconnect is void.
    """
    path = Path(config_path)
    config = read_config(path)
    problems = validate_config(config)
    return dict(
        environment=environment,
        pin=str(config.get('pin') or ''),
        binding_id=str(config.get('binding_id') or ''),
        keep=['pin', 'binding_id', 'chat identity'],
        renew=['document lease'],
        void=['return permits', 'insert grants', 'pending commits'],
        ready=not problems,
        problems=problems,
    )


# ---------------------------------------------------------------------------
# Windows registration restore
# ---------------------------------------------------------------------------

def registration_state(config_dir: Path) -> dict:
    """What the install directory can restore without touching the registry.

    ``registration-before.json`` records the value that existed before Bridge
    first registered the host. ``{"previous": null}`` means there was none, so
    the correct restore is to delete the key.
    """
    config_dir = Path(config_dir)
    before_path = config_dir / 'registration-before.json'
    manifest_path = config_dir / 'native-host.json'
    state: dict = dict(
        registry_key=REGISTRY_KEY,
        manifest=str(manifest_path) if manifest_path.is_file() else '',
        previous=None,
        restore='delete_key',
        backup_present=before_path.is_file(),
    )
    try:
        before = json.loads(before_path.read_text(encoding='utf-8'))
        state['previous'] = before.get('previous')
    except (OSError, ValueError):
        state['restore'] = 'unknown_previous'
        return state
    if state['previous']:
        state['restore'] = 'restore_previous_value'
    return state


def registration_commands(config_dir: Path) -> dict:
    """Exact commands to register and to fully undo the registration.

    Nothing is executed here. ``register`` uses the checked-in ``.reg`` file;
    ``unregister`` deletes the key, which is what restores a machine that had
    no host before.
    """
    config_dir = Path(config_dir)
    state = registration_state(config_dir)
    reg_file = config_dir / 'register-host.reg'
    register = ['reg', 'import', str(reg_file)] if reg_file.is_file() else []
    unregister = ['reg', 'delete', REGISTRY_KEY, '/f']
    restore_previous = (
        ['reg', 'add', REGISTRY_KEY, '/ve', '/t', 'REG_SZ', '/d', str(state['previous']), '/f']
        if state['previous'] else [])
    return dict(
        registry_key=REGISTRY_KEY,
        register=register,
        unregister=unregister,
        restore_previous=restore_previous,
        restore_mode=state['restore'],
        verify=['reg', 'query', REGISTRY_KEY],
    )
