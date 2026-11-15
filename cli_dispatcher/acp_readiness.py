"""Read-only ACP source readiness. Never constructs a Cursor client or grants."""
import json
import sqlite3
import threading
from types import SimpleNamespace

from bridge.send_journal.store import _is_unresolved_row
from cli_dispatcher.observation_order import candidate_commands, resolve_observation_window
from cli_dispatcher.auto_transfer_cdp import UnreadableTurn


def source_state(directory, journal_path, pin, target_id, *, legacy_check, probe):
    result = dict(state='disconnected', cursor_transport='acp', preview=None,
        permitted=False, live_available=False, observing=False, baseline_required=True,
        confirmed_gpt_pin=None, confirmed_cursor_pin=None, opened_gpt_target_id=target_id,
        connection_state='disconnected', connection_error='', error='',
        acp_handoff_available=True, source_ready=False, gpt_status='disconnected',
        cursor_cdp_status='not_required', ordering_status='disconnected',
        can_initialize_baseline=False, baseline_block_reason='')
    try:
        path = directory / 'state.json'
        saved = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        result.update(state=saved.get('state', 'disconnected'),
                      closure_outcome=saved.get('closure_outcome'), operation_id=saved.get('operation_id'))
        if saved.get('state') not in (None, 'idle', 'complete', 'stopped'):
            raise ValueError('Незавершённая передача: pending/uncertain сохранены')
        if journal_path.is_file():
            with sqlite3.connect(journal_path.resolve().as_uri()+'?mode=ro', uri=True) as db:
                if any(_is_unresolved_row(*r) for r in db.execute('SELECT phase,result FROM send_operations')):
                    raise ValueError('Journal содержит pending/uncertain')
        if not pin or not target_id:
            return result
        if not legacy_check(pin):
            raise ValueError('GPT journal/pending/uncertain блокирует подключение')
        snap = probe(pin, target_id)
        if not snap.get('ok') or snap.get('pin') != pin:
            raise ValueError('GPT pin/composer не подтверждён')
        result.update(confirmed_gpt_pin=pin, gpt_pin=pin, gpt_target_id=target_id,
                      gpt_status='ready', connection_state='gpt_ready')
        if snap.get('streaming') or snap.get('draft'):
            raise ValueError('GPT: дождитесь завершения ответа и уберите черновик')
        window = resolve_observation_window(snap.get('rows') or [], saved, pin)
        result['ordering_status'] = window['status']
        result['observation_note'] = window.get('note')
        result['baseline_anchor'] = window.get('anchor')
        if window['status'] == 'baseline_required':
            result['gpt_status'] = 'baseline_required'
            return result
        result['baseline_required'] = False
        if window['status'] == 'ordering_unproven':
            raise ValueError(window['note']['message'])
        if window['status'] == 'idle_offscreen':
            result.update(source_ready=True, observing=False)
            return result
        # ready or witness_ready
        result.update(source_ready=True, observing=True)
        candidates = candidate_commands(window['rows'], saved)
        if len(candidates) > 1:
            raise ValueError('Несколько новых заданий @Cursor; автоматический выбор запрещён')
        result['detected_message_id'] = candidates[0]['id'] if candidates else None
    except UnreadableTurn as exc:
        if exc.pin == pin:
            result.update(confirmed_gpt_pin=pin, gpt_status='content_unverified',
                          connection_error_domain='content', connection_state='error',
                          error=str(exc), connection_error=str(exc))
        else:
            result.update(gpt_status='blocked', connection_error_domain='gpt',
                          connection_state='error', error='GPT pin не совпадает',
                          connection_error='GPT pin не совпадает')
    except Exception as exc:
        result.update(source_ready=False, gpt_status='blocked', connection_state='error',
                      connection_error=str(exc), error=str(exc), connection_error_domain='gpt',
                      can_initialize_baseline=False, baseline_block_reason=str(exc))
    return result


def probe_gpt(pin, target_id):
    from bridge.cdp.discover import list_chatgpt_chats
    from cli_dispatcher.auto_transfer_chats import chat_link
    from cli_dispatcher.auto_transfer_cdp import CdpEndpoint
    targets = [t for t in list_chatgpt_chats(9222) if t.target_id == target_id]
    if len(targets) != 1 or chat_link(targets[0].url)[0] != pin:
        raise ValueError('Выбранный GPT target/URL не совпадает с pin')
    endpoint = CdpEndpoint(targets[0], SimpleNamespace(cancel=threading.Event(), auth=None))
    try:
        return endpoint.read()
    finally:
        endpoint.close()
