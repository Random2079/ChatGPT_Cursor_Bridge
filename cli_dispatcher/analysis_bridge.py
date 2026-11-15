"""GPT-only readiness and research lane; exact host preview consent is mandatory."""
from copy import deepcopy
from pathlib import Path

from cli_dispatcher.gpt_analysis import GptAnalysisOffline, OfflineAnalysisProvider, AnalysisBlocked, _pin


def probe_analysis_readiness(pin, *, port=9222, sessions_paths=()):
    """RO only: reuse exact-pin CDP/draft/authorization checks; never probe Cursor."""
    from cli_dispatcher.desktop_r2 import _cdp_ro_probe, _probe_chat_readonly, inspect_legacy_chrome_guard
    _pin(pin)
    cdp = _cdp_ro_probe(port)
    pin_open = cdp.get('cdp_ok') is True and pin in cdp.get('open_pins', [])
    chat = _probe_chat_readonly(pin, port) if pin_open else {}
    blockers = ([] if pin_open else ['analysis_pin_not_open']) + list(chat.get('blockers') or [])
    if not chat.get('authorized') or chat.get('draft_chars') != 0 or not chat.get('has_composer'):
        blockers.append('analysis_chat_not_ready')
    for path in sessions_paths:
        guard = inspect_legacy_chrome_guard(pin, sessions_path=path)
        if not guard['ok'] or guard['blocked']:
            blockers.append('analysis_sessions_blocked')
    return dict(pin=pin, backend_ok=True, cdp=cdp, pin_open=pin_open, chat=chat, blockers=list(dict.fromkeys(blockers)))


def analysis_infrastructure_ready(evidence, pin):
    return (evidence.get('pin') == pin and evidence.get('backend_ok') is True
        and (evidence.get('cdp') or {}).get('cdp_ok') is True and evidence.get('pin_open') is True
        and (evidence.get('chat') or {}).get('authorized') is True
        and (evidence.get('chat') or {}).get('has_composer') is True
        and (evidence.get('chat') or {}).get('draft_chars') == 0
        and not (evidence.get('chat') or {}).get('streaming')
        and not evidence.get('blockers'))


class _OfflineChat:
    def __init__(self, provider, preview):
        self.provider, self.preview = provider, preview

    def send(self, prompt, **kwargs):
        if prompt != self.preview['payload'] or kwargs.get('session_id') != self.preview['pin']:
            raise AnalysisBlocked('Точный запрос или pin изменился')
        return self.provider.send(deepcopy(self.preview), should_stop=kwargs['should_stop'])

    def stop(self):
        self.provider.stop()


class BridgeAnalysis(GptAnalysisOffline):
    def __init__(self, data_dir, snapshots_dir, *, sessions, port=9222, offline_provider=None, probe=None):
        from cli_dispatcher.desktop_r2 import LEGACY_SESSIONS
        super().__init__(data_dir, snapshots_dir, provider=offline_provider,
                         sessions_paths=(sessions.path, LEGACY_SESSIONS), _bridge_store=True)
        self.sessions, self.port = sessions, port
        self.transport = 'offline' if offline_provider is not None else 'chrome'
        self.probe = probe or (lambda pin: probe_analysis_readiness(pin, port=port, sessions_paths=(LEGACY_SESSIONS,)))
        self.evidence = {}
        self.authorization = None
        self.chat_provider = None
        self.sources = {}

    def readiness(self, pin, *, refresh=False, preview_id=None):
        try:
            _pin(pin)
            if refresh:
                self.evidence[pin] = self.probe(pin)
            evidence = deepcopy(self.evidence.get(pin) or {})
            blockers = list(evidence.get('blockers') or [])
            if not analysis_infrastructure_ready(evidence, pin):
                blockers.append('analysis_readiness_unverified')
            op = (self.sessions._data.get('chrome_operations') or {}).get(pin) or {}
            local = self.state['journal'].get(pin, {})
            if op.get('state') in ('pending', 'uncertain') or local.get('state') in ('pending', 'uncertain'):
                blockers.append('analysis_sessions_blocked')
        except Exception:
            evidence, blockers = {}, ['analysis_readiness_error']
        preview = self.previews.get(preview_id)
        if not preview or preview['pin'] != pin:
            blockers.append('analysis_preview_required')
        blockers = list(dict.fromkeys(blockers))
        authorized = False
        if self.authorization and preview:
            try:
                self.authorization.require_preview(preview)
                authorized = True
            except RuntimeError:
                pass
        return dict(ready=not blockers and authorized, can_confirm=not blockers,
            send_authorized=authorized, infrastructure_ready=analysis_infrastructure_ready(evidence, pin),
            status='blocked' if blockers else 'ready' if authorized else 'awaiting_consent', blockers=blockers, evidence=evidence,
            transport=self.transport, requires_cursor=False, live_send_armed=False)

    def run_authorized(self, operation_id, authorization, selected_pin):
        from cli_dispatcher.analysis_authorization import AnalysisAuthorization
        if type(authorization) is not AnalysisAuthorization or authorization.transport != self.transport:
            raise AnalysisBlocked('Нет отдельного разрешения GPT Analysis')
        preview = self.previews[operation_id]
        authorization.require_preview(preview)
        if authorization.operation_id != operation_id or selected_pin != authorization.pin:
            raise AnalysisBlocked('Разрешение относится к другому preview или pin')
        from bridge.host_send_gate import bound_submit
        with bound_submit(authorization, payload=preview['payload']):
            pass  # Fail before journal mutation for any unregistered/forged grant.
        self.authorization = authorization
        try:
            token = self.approve_offline(operation_id, selected_pin, confirm=True)
            result = self.run_offline(operation_id, token, selected_pin)
            return result
        finally:
            authorization.revoke()
            self.authorization = None
            self.chat_provider = None

    def _dispatch(self, preview, cancel):
        from cli_dispatcher.desktop_r2 import LiveSendGuardProvider, LEGACY_SESSIONS
        from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider
        auth = self.authorization
        if auth is None:
            raise AnalysisBlocked('Отправка анализа доступна только через host-разрешение')
        auth.require('factory', project=auth.project, pin=preview['pin'])
        auth.require_preview(preview)
        # The primary SessionStore is shared with project tasks, not a bypass journal.
        self.sessions.chrome_begin(preview['pin'], preview['payload'])
        owned = deepcopy(self.sessions._data['chrome_operations'][preview['pin']])
        confirmed = False
        detail = 'GPT Analysis: доставка не подтверждена; повтор запрещён'
        try:
            def check():
                auth.require('status', project=auth.project, pin=preview['pin'])
                raw = self.probe(preview['pin'])
                op = self.sessions._data['chrome_operations'].get(preview['pin']) or {}
                # Only this still-live host operation may recognise its own pending.
                owns = (self.active and self.active[0] == preview['operation_id'] and op == owned
                        and op.get('state') == 'pending' and op.get('digest') == preview['payload_sha256'])
                ready = bool(owns and not cancel.is_set() and analysis_infrastructure_ready(raw, preview['pin']))
                return dict(ready=ready, status='ready' if ready else 'blocked', blockers=[] if ready else ['analysis_conditions_changed'])
            provider = (_OfflineChat(self.provider, preview) if self.transport == 'offline'
                        else ChromeGptProvider(Path(auth.project), pin=preview['pin'], port=self.port,
                                              exact_context_operation=preview['operation_id']))
            self.chat_provider = LiveSendGuardProvider(provider, readiness_check=check, pin=preview['pin'],
                sessions_path=LEGACY_SESSIONS, authorization=auth, project=Path(auth.project))
            reply = self.chat_provider.send(preview['payload'], session_id=preview['pin'], should_stop=cancel.is_set)
            if (reply.outcome == 'ok' and not reply.error and not reply.stopped and not cancel.is_set()
                    and reply.session_id == preview['pin']):
                from cli_dispatcher.analysis_response import parse_analysis_response
                parse_analysis_response(reply.text, preview)
                confirmed = True
            detail = ('GPT Analysis: точный ответ подтверждён' if self.transport == 'chrome' else
                      'GPT Analysis OFFLINE: искусственный ответ подтверждён; реальных отправок нет') if confirmed else detail
            return reply
        finally:
            current = (self.sessions._data.get('chrome_operations') or {}).get(preview['pin'])
            if current != owned:
                raise AnalysisBlocked('Состояние общего журнала изменилось. Чужая блокировка сохранена без изменения.')
            if cancel.is_set() or auth.revoked:
                confirmed = False
                detail = 'GPT Analysis: Stop/отзыв разрешения; повтор запрещён'
            self.sessions.chrome_finish(preview['pin'], confirmed=confirmed, detail=detail)

    def stop(self, operation_id):
        if self.authorization:
            self.authorization.revoke()
        super().stop(operation_id)
        if self.chat_provider:
            self.chat_provider.stop()

    def get_state(self):
        state = super().get_state()
        state.update(transport=self.transport, requires_preview_consent=True,
                     live_send_supported=self.transport == 'chrome')
        return state
