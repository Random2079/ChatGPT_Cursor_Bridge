"""Per-channel automatic send/return permits for isolated GPT channels.

Single-channel Bridge keeps process-global automatic_send_auth / gpt_return_auth.
Isolated mode stores owner preferences on the channel registry and keeps
one-shot tickets in process memory. Restart restores preferences, not document
leases or one-shot permits. Global STOP still closes every channel.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

from cli_dispatcher import automatic_send_auth, gpt_return_auth
from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry

_LOCK = threading.RLock()
_SEND = {}
_RETURN = {}


def _registry(root) -> GptChannelRegistry:
    root = Path(root)
    return GptChannelRegistry(root / 'gpt-channels.json', generation_root=root)


def _send_slot(binding_id: str) -> dict:
    slot = _SEND.get(binding_id)
    if slot is None:
        slot = dict(mode='disarmed', ticket=None, stopped=False, epoch=0)
        _SEND[binding_id] = slot
    return slot


def _return_slot(binding_id: str) -> dict:
    slot = _RETURN.get(binding_id)
    if slot is None:
        slot = dict(mode='disarmed', stopped=False, generation=0)
        _RETURN[binding_id] = slot
    return slot


def reset_process_state() -> None:
    with _LOCK:
        _SEND.clear()
        _RETURN.clear()


def note_global_stop() -> None:
    """Drop in-process channel permits. Disk prefs stay for the next restart."""
    with _LOCK:
        for slot in _SEND.values():
            slot.update(mode='disarmed', ticket=None, epoch=slot['epoch'] + 1)
        for slot in _RETURN.values():
            slot.update(mode='disarmed', generation=slot['generation'] + 1)


def load_from_registry(root) -> None:
    registry = _registry(root)
    with _LOCK:
        for channel in registry.list_channels():
            binding = channel['binding_id']
            if binding in _SEND or binding in _RETURN:
                continue
            send = _send_slot(binding)
            ret = _return_slot(binding)
            stopped = bool(channel.get('channel_stopped'))
            send_mode = channel.get('auto_send')
            return_mode = channel.get('auto_return')
            send['stopped'] = stopped
            ret['stopped'] = stopped
            send['ticket'] = None
            send['mode'] = 'on' if send_mode in (True, 'on') and not stopped else 'disarmed'
            ret['mode'] = 'on' if return_mode in (True, 'on') and not stopped else 'disarmed'


def _persist(root, binding_id, **fields) -> dict:
    return _registry(root).set_automation(binding_id, **fields)


def arm_send(root, binding_id: str, *, mode: str = 'on') -> dict:
    if mode not in ('once', 'on'):
        raise ValueError('invalid_channel_send_mode')
    automatic_send_auth.clear_stop_latch()
    load_if_needed(root, binding_id)
    with _LOCK:
        slot = _send_slot(binding_id)
        slot['stopped'] = False
        slot['ticket'] = None
        slot['mode'] = mode
        slot['epoch'] += 1
        ret = _return_slot(binding_id)
        ret['stopped'] = False
    persist_mode = 'on' if mode == 'on' else 'disarmed'
    return _persist(root, binding_id, auto_send=persist_mode, channel_stopped=False)


def disarm_send(root, binding_id: str) -> dict:
    with _LOCK:
        slot = _send_slot(binding_id)
        slot['mode'] = 'disarmed'
        slot['ticket'] = None
        slot['epoch'] += 1
    return _persist(root, binding_id, auto_send='disarmed')


def arm_return(root, binding_id: str) -> dict:
    gpt_return_auth.clear_stop_latch()
    automatic_send_auth.clear_stop_latch()
    load_if_needed(root, binding_id)
    with _LOCK:
        slot = _return_slot(binding_id)
        slot['stopped'] = False
        slot['mode'] = 'on'
        slot['generation'] += 1
        send = _send_slot(binding_id)
        send['stopped'] = False
    return _persist(root, binding_id, auto_return='on', channel_stopped=False)


def disarm_return(root, binding_id: str) -> dict:
    with _LOCK:
        slot = _return_slot(binding_id)
        slot['mode'] = 'disarmed'
        slot['generation'] += 1
    return _persist(root, binding_id, auto_return='disarmed')


def stop_channel(root, binding_id: str) -> dict:
    with _LOCK:
        send = _send_slot(binding_id)
        ret = _return_slot(binding_id)
        send.update(mode='disarmed', ticket=None, stopped=True, epoch=send['epoch'] + 1)
        ret.update(mode='disarmed', stopped=True, generation=ret['generation'] + 1)
    return _persist(root, binding_id, auto_send='disarmed', auto_return='disarmed',
                    channel_stopped=True)


def resume_channel(root, binding_id: str) -> dict:
    """Clear channel STOP without restoring auto permits or replaying commands."""
    load_if_needed(root, binding_id)
    with _LOCK:
        send = _send_slot(binding_id)
        ret = _return_slot(binding_id)
        send['stopped'] = False
        ret['stopped'] = False
    return _persist(root, binding_id, channel_stopped=False)


def send_ready(root, binding_id: str) -> bool:
    if automatic_send_auth.stopped():
        return False
    load_if_needed(root, binding_id)
    with _LOCK:
        slot = _send_slot(binding_id)
        return (not slot['stopped']) and slot['mode'] in ('once', 'on')


def any_send_ready(root) -> bool:
    if automatic_send_auth.stopped():
        return False
    try:
        channels = _registry(root).list_channels()
    except (ChannelRegistryError, OSError, ValueError, TypeError):
        return False
    return any(send_ready(root, channel['binding_id']) for channel in channels)


def claim_send(root, binding_id: str):
    if not send_ready(root, binding_id):
        return None
    with _LOCK:
        slot = _send_slot(binding_id)
        if slot['stopped'] or slot['mode'] not in ('once', 'on'):
            return None
        ticket = uuid.uuid4().hex
        slot['ticket'] = ticket
        if slot['mode'] == 'once':
            slot['mode'] = 'disarmed'
            persist = True
        else:
            persist = False
    if persist:
        _persist(root, binding_id, auto_send='disarmed')
    return ticket


def redeem_send(root, binding_id: str, ticket) -> bool:
    if automatic_send_auth.stopped():
        return False
    with _LOCK:
        slot = _send_slot(binding_id)
        if slot['stopped'] or not ticket or ticket != slot['ticket']:
            return False
        slot['ticket'] = None
        return True


def send_revision(root, binding_id: str):
    load_if_needed(root, binding_id)
    with _LOCK:
        slot = _send_slot(binding_id)
        return slot['epoch'], slot['mode'], slot['stopped']


def channel_stopped(root, binding_id: str) -> bool:
    if automatic_send_auth.stopped() or gpt_return_auth.stopped():
        return True
    load_if_needed(root, binding_id)
    with _LOCK:
        return bool(_send_slot(binding_id)['stopped'] or _return_slot(binding_id)['stopped'])


def return_generation(root, binding_id: str):
    if gpt_return_auth.stopped() or automatic_send_auth.stopped():
        return None
    load_if_needed(root, binding_id)
    with _LOCK:
        slot = _return_slot(binding_id)
        if slot['stopped'] or slot['mode'] != 'on':
            return None
        return slot['generation']


def load_if_needed(root, binding_id: str) -> None:
    with _LOCK:
        known = binding_id in _SEND or binding_id in _RETURN
    if not known:
        load_from_registry(root)
