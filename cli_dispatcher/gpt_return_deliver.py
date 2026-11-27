"""CDP deliverer for GPT auto-return. Uses chatgpt_send_js directly.

Does not call ChatGPTCdpAdapter / host_send_gate. Permission is gpt_return_auth
(claim/redeem by caller). Strict pin check on every phase.
"""
from __future__ import annotations

import time
import uuid


class GptReturnHeld(RuntimeError):
    def __init__(self, reason: str, detail: str = ''):
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail or reason


def _pin_from_extension(ext: dict) -> str:
    if not isinstance(ext, dict):
        return ''
    if not (ext.get('recording') and ext.get('pin_match')):
        return ''
    pin = ext.get('pin')
    return pin if isinstance(pin, str) and pin.strip() else ''


def inspect_extension_gpt(ext: dict, *, page_probe=None) -> dict:
    """Fail-closed readiness: pinned observation + optional composer probe."""
    pin = _pin_from_extension(ext)
    if not pin:
        return dict(ok=False, reason='pin_missing')
    if not callable(page_probe):
        # Observation alone is not enough to send; live wire supplies probe.
        return dict(ok=False, reason='not_ready', pin=pin)
    try:
        snap = page_probe(pin)
    except Exception as exc:
        return dict(ok=False, reason='inspect_error', detail=str(exc)[:160], pin=pin)
    if not isinstance(snap, dict):
        return dict(ok=False, reason='not_ready', pin=pin)
    if snap.get('ok') is True:
        return dict(ok=True, reason='ready', pin=pin)
    reason = str(snap.get('reason') or 'not_ready')
    if reason in ('composer_draft', 'busy', 'pin_mismatch', 'ambiguous_composer', 'no composer'):
        mapped = {
            'no composer': 'not_ready',
            'ambiguous_composer': 'not_ready',
        }.get(reason, reason)
        return dict(ok=False, reason=mapped, pin=pin)
    return dict(ok=False, reason=reason, pin=pin)


def probe_composer_js(pinned: str) -> str:
    from bridge.adapters.chatgpt_send_js import baseline_js
    return baseline_js(pinned)


def deliver_via_cdp(
    payload: str,
    *,
    pin: str,
    open_page,
    background=None,
    settle=None,
) -> str:
    """Insert+click+ack on the pinned GPT chat. Returns 'sent' or a hold reason."""
    from bridge.adapters.chatgpt_send_js import (
        ack_js, baseline_js, click_send_js, insert_js, probe_send_js,
    )
    if not pin or not isinstance(pin, str):
        return 'pin_missing'
    if not callable(open_page):
        return 'deliver_unconfigured'
    if background is None:
        from bridge.cdp.background import background_page
        background = background_page
    if settle is None:
        settle = lambda: time.sleep(0.15)

    client = open_page(pin)
    op_token = uuid.uuid4().hex
    try:
        with background(client):
            baseline = client.evaluate(baseline_js(pin), await_promise=False, timeout=6)
            if not isinstance(baseline, dict) or baseline.get('ok') is not True:
                reason = str((baseline or {}).get('reason') or 'not_ready')
                if reason in ('composer_draft', 'busy'):
                    return reason
                if 'pin' in reason:
                    return 'pin_mismatch'
                return reason if reason else 'not_ready'
            turns = list(baseline.get('turns') or [])
            inserted = client.evaluate(
                insert_js(payload, pin, op_token, turns), await_promise=False, timeout=8)
            if not isinstance(inserted, dict) or inserted.get('ok') is not True:
                reason = str((inserted or {}).get('reason') or 'insert_failed')
                return 'composer_draft' if reason == 'composer_draft' else (
                    'pin_mismatch' if 'pin' in reason else reason)
            settle()
            ready = None
            for _ in range(8):
                ready = client.evaluate(
                    probe_send_js(payload, pin, op_token), await_promise=False, timeout=4)
                if isinstance(ready, dict) and ready.get('ok') is True and ready.get('ready') is True:
                    break
                if isinstance(ready, dict) and ready.get('ok') is False:
                    reason = str(ready.get('reason') or 'probe_failed')
                    if reason in ('composer_draft', 'busy') or 'pin' in reason:
                        return 'pin_mismatch' if 'pin' in reason else reason
                settle()
            else:
                return str((ready or {}).get('reason') or 'send_not_ready')
            clicked = client.evaluate(
                click_send_js(payload, pin, op_token), await_promise=False, timeout=12)
            if not isinstance(clicked, dict) or clicked.get('ok') is not True or not clicked.get('clicked'):
                return str((clicked or {}).get('reason') or 'click_failed')
            for _ in range(20):
                settle()
                ack = client.evaluate(
                    ack_js(payload, pin, op_token, turns), await_promise=False, timeout=4)
                if isinstance(ack, dict) and ack.get('ok') is True and ack.get('confirmed') is True:
                    return 'sent'
                if isinstance(ack, dict) and ack.get('ok') is False:
                    reason = str(ack.get('reason') or '')
                    if reason and reason not in ('no_new_user_turn', 'op_missing_or_changed'):
                        if 'pin' in reason:
                            return 'pin_mismatch'
            return 'uncertain'
    finally:
        closer = getattr(client, 'close', None)
        if callable(closer):
            try:
                closer()
            except Exception:
                pass


def _conversation_id_from_url(url: str) -> str:
    text = (url or '').split('?', 1)[0].rstrip('/')
    marker = '/c/'
    if marker not in text:
        return ''
    return text.rsplit(marker, 1)[-1].strip()


def open_chatgpt_page_for_pin(pin: str, *, port: int = 9222, open_client=None):
    """Resolve exactly one ChatGPT page whose conversation id matches the pin."""
    from bridge.cdp.discover import list_chatgpt_chats
    chats = list_chatgpt_chats(port)
    matches = [
        chat for chat in chats
        if _conversation_id_from_url(getattr(chat, 'url', '') or '') == pin
    ]
    if len(matches) != 1:
        raise GptReturnHeld('pin_mismatch' if matches else 'pin_missing',
                            f'gpt_targets={len(matches)}')
    target = matches[0]
    if open_client is None:
        from bridge.cdp.client import SyncCdp
        ws = getattr(target, 'ws_url', None) or getattr(target, 'webSocketDebuggerUrl', None)
        if not ws:
            raise GptReturnHeld('not_ready', 'no_ws')
        return SyncCdp(ws)
    return open_client(target)
