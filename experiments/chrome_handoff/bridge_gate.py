"""One delivery gate for a captured extension event. No service Chrome and no old listener.

The native host never imports this module. DesktopService calls it while the
auto-send switch is on, or while a leftover one-shot permit is armed. Without
that permit the function returns before Cursor is touched.
"""
import hashlib
import json
import os
import time
from dataclasses import replace
from pathlib import Path

from cli_dispatcher.auto_transfer import parse_addressed_command
from cli_dispatcher.automatic_send_auth import claim, redeem, status, automatic_revision, stopped
from cli_dispatcher.delivery_dedupe import remember, seen
from cli_dispatcher.gpt_agent_commands import parse_control
from cli_dispatcher.process_identity import process_creation, process_identity_state
from experiments.chrome_handoff.native_store import DISPATCH_AGE_MS, event_result, source_epoch_matches


def _isolated_capture_current(root, event, pin):
    from cli_dispatcher.gpt_channels import ChannelRegistryError, GptChannelRegistry
    from cli_dispatcher.native_channel import ChannelError

    try:
        registry = GptChannelRegistry(Path(root) / 'gpt-channels.json', generation_root=root)
        registry.verify_document_stamp(
            event.get('binding_id'), pin=pin, document_id=event.get('document_id'),
            tab_id=event.get('tab_id'), lease_hash=event.get('lease_hash'),
            epoch=event.get('binding_epoch'))
        return True
    except (ChannelRegistryError, ChannelError, OSError, ValueError, TypeError):
        return False


def dispatch_once(store, event_id, cursor, *, journal, ledger, owner_live_go=False,
                  approved_event_id=None, multi_agent=None, on_cursor_sent=None, gpt_binding=None,
                  on_agent_control=None, binding_current=None, channel=None, isolated_root=None):
    if not owner_live_go:
        return 'offline_only'
    if approved_event_id != event_id:
        return 'exact_event_approval_required'
    revision = automatic_revision()
    owner_pid = os.getpid()
    owner_created = process_creation(owner_pid)
    isolated = isolated_root is not None
    gate_reason = None
    if stopped():
        gate_reason = 'source_conflict_or_stop'
    elif not isolated and status()['mode'] not in ('once', 'on'):
        gate_reason = 'one_shot_required'
    elif journal is None:
        gate_reason = 'journal_unavailable'
    elif journal.find_blocking_operation():
        gate_reason = 'journal_pending_or_uncertain'
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM events WHERE id=?', (event_id,)).fetchone()
        if not row or row['state'] != 'captured':
            return 'duplicate_or_uncertain'
        event_pin = row['pin']
        isolated = isolated_root is not None
        if not isolated and event_pin != store.pin:
            return 'pin_content_or_age_unproven'
        meta = event_result(row['result'])

        def refuse(outcome, *, reason=None):
            reason = reason or outcome
            if reason == 'event_expired' and meta.get('dispatch_reason'):
                meta.setdefault('expired_at_ms', int(time.time()*1000))
            elif meta.get('dispatch_reason') != reason:
                meta['dispatch_reason'] = reason
                meta.setdefault('dispatch_refusals', []).append(
                    dict(reason=reason, at_ms=int(time.time()*1000)))
            serialized = json.dumps(meta, ensure_ascii=False)
            if serialized != row['result']:
                db.execute('UPDATE events SET result=? WHERE id=?', (serialized, event_id))
            return outcome

        if gate_reason:
            return refuse(gate_reason)
        if owner_created is None:
            return refuse('owner_identity_unavailable')
        event = json.loads(row['envelope'])
        epoch = None
        if isolated:
            from cli_dispatcher import gpt_channel_auth
            epoch = event.get('binding_epoch')
            gpt_binding = event.get('binding_id') or gpt_binding
            if not gpt_channel_auth.send_ready(isolated_root, gpt_binding):
                return refuse('one_shot_required')
            revision = gpt_channel_auth.send_revision(isolated_root, gpt_binding)
        elif channel is not None:
            from cli_dispatcher.native_channel import screen_capture
            verdict = screen_capture(event, channel)
            if not verdict['allowed']:
                db.execute("UPDATE events SET state='refused' WHERE id=?", (event_id,))
                return refuse('refused', reason=verdict['reason'])
            if not source_epoch_matches(db, event):
                return refuse('refused', reason='source_epoch_unverified')
            epoch = event['binding_epoch']
        if seen(ledger, event_pin, event['response_id']):
            return refuse('already_seen_by_other_source')
        content_ok = (
            row['digest'] == hashlib.sha256(event['text'].encode('utf-8')).hexdigest()
            and event.get('complete') is True
            and event.get('transition') == 'streaming_to_complete'
            and (binding_current is None or binding_current())
        )
        if isolated:
            origin_ok = (
                event.get('chat_id') == event_pin
                and (not event.get('binding_id') or event.get('binding_id') == gpt_binding)
                and _isolated_capture_current(isolated_root, event, event_pin)
            )
        else:
            source = db.execute('SELECT * FROM source WHERE id=1').fetchone()
            origin_ok = (
                event['chat_id'] == store.pin
                and (not event.get('binding_id') or event['binding_id'] == gpt_binding)
                and source and source['pin'] == store.pin and source['doc'] == event['document_id']
                and hashlib.sha256(source['lease'].encode()).hexdigest() == event['lease_hash']
            )
        if not content_ok or not origin_ok:
            return refuse('pin_content_or_age_unproven', reason='source_or_content_changed')
        if abs(time.time() * 1000 - event['native_received_at_ms']) > DISPATCH_AGE_MS:
            return refuse('pin_content_or_age_unproven', reason='event_expired')
        try:
            parsed = parse_addressed_command(event['text'])
            control = parse_control(parsed) if parsed else None
        except ValueError:
            return refuse('invalid_command')
        if not parsed or not parsed.body:
            return refuse('invalid_command')
        body, target = parsed.body, parsed.target
        if control is None and target is None and multi_agent is not None and (
                parsed.model or not multi_agent.is_agents_status_request(body)):
            registry = getattr(multi_agent, 'registry', None)
            target = getattr(registry, 'default_alias', '') or None
            if target is not None:
                selected_at = getattr(registry, 'default_selected_at_ms', 0)
                if selected_at and int(event.get('native_received_at_ms') or 0) < selected_at:
                    return refuse('executor_retargeted')
                parsed = replace(parsed, target=target)
        # Targeted route: resolve before default Cursor verify. Unknown target must
        # not fall through to the currently selected chat.
        routed = None
        status_only = False
        if control is not None:
            if not callable(on_agent_control):
                return refuse('control_unavailable')
        elif multi_agent is not None and target is None and parsed.model is None and multi_agent.is_agents_status_request(body):
            # Local roster request: never deliver to Cursor.
            status_only = True
        elif target is not None:
            if multi_agent is None:
                return refuse('unknown_target')
            from bridge.send_journal.store import _pid_alive
            for active in db.execute("SELECT state,result FROM events WHERE state IN ('pending','uncertain')"):
                prior = event_result(active['result'])
                if str(prior.get('target') or '').casefold() != target.casefold():
                    continue
                if (active['state'] == 'pending' and prior.get('owner_pid') == owner_pid
                        and prior.get('owner_created') == owner_created):
                    continue  # The live lane owns serialization and reports its busy state.
                pid = prior.get('unconfirmed_pid') or prior.get('executor_pid')
                created = prior.get('executor_created') if pid == prior.get('executor_pid') else None
                state = process_identity_state(pid, created)
                if state == 'alive' or (state == 'unknown' and type(pid) is int and pid > 0 and _pid_alive(pid)):
                    return refuse('executor_busy')
            routed = multi_agent.route(parsed, source_id=event['response_id'],
                                       received_at_ms=event['native_received_at_ms'], gpt_binding=gpt_binding,
                                       gpt_pin=event_pin,
                                       visual_path=event.get('visual_path') or '',
                                       visual_sha256=event.get('visual_sha256') or '',
                                       **({'binding_epoch': epoch, 'inbox_event_id': event_id}
                                          if epoch is not None else {}))
            if not routed.get('ok'):
                return refuse(routed.get('result') or 'unknown_target', reason=routed.get('reason'))
            target = routed.get('alias') or target
        elif channel is not None:
            return refuse('refused', reason='production_target_required')
        elif parsed.model:
            return refuse('model_requires_cli_target')
        elif not cursor.verify():
            return refuse('cursor_unverified', reason=(
                'recipient_not_selected' if getattr(cursor, 'reason', '') == 'not_selected' else 'cursor_unverified'))
        else:
            # A chat chosen after this command was captured is a different destination.
            bound_at = getattr(cursor, 'bound_at_ms', 0) or 0
            if bound_at and int(event.get('native_received_at_ms') or 0) < int(bound_at):
                return refuse('cursor_retargeted')
        if not remember(ledger, event_pin, event['response_id']):
            return refuse('already_seen_by_other_source')
        meta.pop('dispatch_reason', None)
        meta.update(owner_pid=owner_pid, owner_created=owner_created, gpt_binding=gpt_binding, **{
            key: routed[key] for key in ('project_id', 'chat_id', 'executor') if routed and key in routed})
        if epoch is not None:
            meta['binding_epoch'] = epoch
        received_at = int(time.time() * 1000)
        db.execute("UPDATE events SET state='pending',result=? WHERE id=?",
                   (json.dumps(dict(meta, bridge_received_at_ms=received_at, target=target,
                                    route_task_id=(routed or {}).get('task_id'))), event_id))
    result = 'uncertain'
    reason = ''
    roster = ''
    execution = {}
    try:
        if control is not None:
            if isolated_root is not None:
                from cli_dispatcher import gpt_channel_auth
                permit = (gpt_channel_auth.claim_send(isolated_root, gpt_binding)
                          if gpt_channel_auth.send_revision(isolated_root, gpt_binding) == revision
                          else None)
                redeemed = permit is not None and gpt_channel_auth.redeem_send(
                    isolated_root, gpt_binding, permit)
            else:
                permit = claim() if automatic_revision() == revision else None
                redeemed = permit is not None and redeem(permit)
            if not redeemed:
                result = 'stopped'
            else:
                result, reason = on_agent_control(control, event['response_id'], revision)
        elif status_only:
            roster = multi_agent.roster_text()
            multi_agent.results.store(
                project_id='bridge', chat_id='local', task_id=event['response_id'],
                alias='bridge', status='roster', text=roster, detail='bridge: agents')
            multi_agent.contexts.note_result('bridge', event['response_id'], 'roster')
            # Best-effort clipboard for the owner to paste back into GPT. Not the only store.
            try:
                from cli_dispatcher.result_delivery import copy_result
                copy_result(roster)
            except Exception:
                pass
            result = 'sent'
            reason = 'bridge_agents_roster'
        elif routed is not None:
            # Lane owns auth/claim per delivery. Never wait=True here: Codex/ask turns
            # would HOL-block the inbox poll and bypass max_parallel / worktree locks.
            # Keep inbox pending while queued or running; DesktopService drains completions.
            reports = list(multi_agent.process_ready(wait=False))
            reports.extend(multi_agent.drain_completions())
            if callable(on_cursor_sent):
                for report in reports:
                    task = report.get('task') if isinstance(report, dict) else None
                    if report.get('result') == 'sent' and isinstance(task, dict):
                        try:
                            on_cursor_sent(task)
                        except Exception:
                            pass
            mine = next((item for item in reports if item.get('task', {}).get('task_id') == routed.get('task_id')), None)
            if mine is None:
                result = 'pending'
                reason = 'queued_on_agent'
            else:
                result = mine.get('result') if mine.get('result') in (
                    'sent', 'refused', 'stopped', 'unavailable', 'error', 'duplicate') else 'uncertain'
                reason = str((mine.get('task') or {}).get('detail') or mine.get('reason') or '')
                execution = {key: mine['task'][key] for key in ('session_id', 'unconfirmed_pid')
                             if (mine.get('task') or {}).get(key)}
        else:
            permit = claim()
            if permit is None or stopped():
                result = 'stopped'
            else:
                cursor.deliver_auto(body, permit=permit, trace_id=event['response_id'])
                result = cursor.last_result if cursor.last_result in ('sent', 'refused', 'stopped', 'disarmed') else 'uncertain'
                reason = str(getattr(cursor, 'refusal_reason', '') or '')
                if result == 'sent' and callable(on_cursor_sent):
                    try:
                        on_cursor_sent(dict(
                            project_id='default',
                            chat_id=getattr(cursor, 'pin', '') or '',
                            task_id=event['response_id'],
                            alias='default',
                            status='sent',
                            gpt_binding=gpt_binding,
                            **({'binding_epoch': epoch} if epoch is not None else {}),
                        ))
                    except Exception:
                        pass
    finally:
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT result FROM events WHERE id=?', (event_id,)).fetchone()
            latest = event_result(row['result']) if row else {}
            db.execute("UPDATE events SET state=?,result=? WHERE id=? AND state='pending'",
                       (result, json.dumps(dict(latest, result=result, bridge_received_at_ms=received_at,
                            delivery_returned_at_ms=int(time.time() * 1000),
                            reason=reason or (result if result not in ('sent', 'pending') else ''), target=target,
                            route_task_id=(routed or {}).get('task_id'),
                            roster_chars=len(roster) if roster else 0, **execution),
                        ensure_ascii=False), event_id))
    return result
