"""Process-local permission for automatic GPT returns of Cursor answers.

Independent from automatic Cursor send and from Project Loop host_send_gate.
Default DISARMED; never written to disk; restart starts disarmed.
"""
from __future__ import annotations

import threading
import uuid

_LOCK = threading.Lock()
_mode = 'disarmed'  # disarmed | on
_ticket: str | None = None
_stopped = False

_DETAILS = {
    'disarmed': 'Автовозврат в GPT выключен',
    'on': 'Автовозврат в GPT включён',
}


def status() -> dict:
    with _LOCK:
        mode = _mode
    return {
        'mode': mode,
        'armed': mode == 'on',
        'detail': _DETAILS.get(mode, 'Автовозврат в GPT выключен'),
    }


def reset_process_state() -> None:
    global _mode, _ticket, _stopped
    with _LOCK:
        _mode = 'disarmed'
        _ticket = None
        _stopped = False


def stop() -> None:
    global _mode, _ticket, _stopped
    with _LOCK:
        _mode = 'disarmed'
        _ticket = None
        _stopped = True


def stopped() -> bool:
    with _LOCK:
        return _stopped


def arm_on() -> None:
    global _mode, _ticket, _stopped
    with _LOCK:
        _stopped = False
        _ticket = None
        _mode = 'on'


def claim() -> str | None:
    global _ticket
    with _LOCK:
        if _stopped or _mode != 'on':
            return None
        _ticket = uuid.uuid4().hex
        return _ticket


def redeem(ticket) -> bool:
    global _ticket
    with _LOCK:
        if _stopped:
            _ticket = None
            return False
        if not ticket or ticket != _ticket:
            return False
        _ticket = None
        return True
