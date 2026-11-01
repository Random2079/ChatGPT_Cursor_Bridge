"""Dispatcher background CDP + ACK/reply handling for a virtualized transcript.

Pre-submit guards, journal and one-click latch remain inherited. The renderer
can stay active without activating a native browser window or a tab.
"""
import json
import time
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.adapters import chatgpt_send_js as shared
from bridge.cdp.background import background_page

# Shared chatgpt_send_js ACK now includes virtualization-tolerant delta + attachment
# text matching. Keep this hook for phase budgets / future patches only.
_SHARED_ACK_DELTA_MARK = "const prefix = current.slice(0,-1);"


def dispatcher_phase(expression: str, phase: str) -> str:
    if phase == 'ack':
        if _SHARED_ACK_DELTA_MARK not in expression:
            raise AdapterSendUncertain(
                'Dispatcher ACK template missing shared virtualization delta; refuse retry'
            )
        if 'ackTextMatches' not in expression:
            raise AdapterSendUncertain(
                'Dispatcher ACK template missing attachment ackTextMatches; refuse retry'
            )
    return expression


def reply_js(pin, turn_id, text):
    # Reuse exact role/container/identity validation, but pair DOM neighbours,
    # not users[i] with assistants[i] (virtualization invalidates that pairing).
    # wantedText may still carry CRLF; transcript/op.text are LF + ChatGPT markdown strip.
    return ('(() => { const pinned=' + json.dumps(pin) + '; const wantedId=' + json.dumps(turn_id)
            + '; let wantedText=' + json.dumps(text) + ';'
            + 'wantedText=String(wantedText).replace(/\\r\\n/g,\'\\n\').replace(/\\r/g,\'\\n\');'
            + shared._COMMON_HELPERS + r'''
      const bad=pinCheck(pinned); if(bad) return bad;
      const op=readOp();
      const main=document.querySelector('main, [role="main"]');
      if(!op || !op.submitted || op.turnScope !== main || !textsMatch(op.text, wantedText))
        return {ok:false,reason:'reply_operation_changed'};
      const users=listUserTurns();
      const index=users.findIndex(t=>t.id===wantedId && ackTextMatches(t.text, wantedText));
      if(index<0) return {ok:false,reason:'acknowledged_user_not_visible'};
      const heads=[...main.querySelectorAll('h4.sr-only, h5.sr-only, h6.sr-only')].filter(h=>
        userLabel(headerLabel(h)) || assistantLabel(headerLabel(h)));
      const userHeads=heads.filter(h=>userLabel(headerLabel(h)));
      if(userHeads.length!==users.length) return {ok:false,reason:'unverifiable_reply_structure'};
      const next=heads[heads.indexOf(userHeads[index])+1];
      if(!next) return {ok:true,ready:false};
      if(!assistantLabel(headerLabel(next)))
        return {ok:false,reason:'no_adjacent_assistant'};
      const candidates=[...next.parentElement.querySelectorAll('[data-markdown-text-style="assistant-message"], .markdown')];
      const blocks=candidates.filter(n=>!candidates.some(parent=>parent!==n && parent.contains(n)));
      if(!blocks.length) return {ok:true,ready:false,streaming:false};
      if(blocks.length!==1) return {ok:false,reason:'ambiguous_reply_content'};
      // Same streaming signals as page-state / is_generating — atomic with the text read.
      const streaming = !!(
        document.querySelector('.result-streaming')
        || document.querySelector('button[data-testid="stop-button"]')
        || [...document.querySelectorAll('button')].some(b => {
          const a = (b.getAttribute('aria-label') || '') + (b.innerText || '');
          return /stop streaming|остановить генерац|stop generating/i.test(a);
        })
      );
      const text=String(blocks[0].innerText||'').trim();
      // Partial bubbles during generation must not look "ready".
      return {ok:true,ready:!!text && !streaming,text,turnId:wantedId,streaming};
    })()''')


# Correlated reply settle: require identical snapshots while not streaming.
# Fixed sleep(1) after one ready read was a race (live hello: ACK ok, mid-render JSON).
_REPLY_STABLE_SAMPLES = 3
_REPLY_STABLE_GAP = 0.35
_REPLY_STABLE_BUDGET = 12.0

# ACK near-deadline polls must never drop below this CDP floor.
_ACK_CDP_FLOOR = 0.35
_DEFAULT_PHASE_CAP = 2.0
# Insert needs a separate capped budget (not a blind raise of ack/probe/click).
# Live hello ~2k writeComposerExact: 2s/5s/8s CDP timeouts left drafts; RO diag
# insert_ms≈18s with probe ready — floor/cap from that evidence.
_INSERT_PHASE_FLOOR = 20.0
_INSERT_PHASE_CAP = 30.0
_INSERT_CHARS_PER_EXTRA_SEC = 2_000


_CLICK_PHASE_FLOOR = 8.0
_CLICK_PHASE_CAP = 15.0


def dispatcher_phase_budget(phase: str, timeout: float, expression: str = "") -> float:
    """Dispatcher CDP budgets: ACK floor 0.35s; insert 20–30s; click 8–15s; else ≤2s."""
    if phase == "insert":
        extra = len(expression) // _INSERT_CHARS_PER_EXTRA_SEC
        return float(
            max(
                _INSERT_PHASE_FLOOR,
                min(_INSERT_PHASE_CAP, 12.0 + extra),
            )
        )
    if phase == "click_send":
        return float(
            max(_CLICK_PHASE_FLOOR, min(_CLICK_PHASE_CAP, float(timeout or _CLICK_PHASE_FLOOR)))
        )
    return max(_ACK_CDP_FLOOR, min(_DEFAULT_PHASE_CAP, float(timeout or 2.0)))


class DispatcherChatGPTAdapter(ChatGPTCdpAdapter):
    def _page_state(self):
        with background_page(self._cdp):
            return super()._page_state()

    def _send_context(self):
        return background_page(self._cdp)

    def _evaluate_send_phase(self, expression, *, phase, cancel=None, timeout=2.0):
        expression = dispatcher_phase(expression, phase)
        budget = dispatcher_phase_budget(phase, timeout, expression)
        try:
            result = super()._evaluate_send_phase(
                expression,
                phase=phase,
                cancel=cancel,
                timeout=budget,
            )
        except AdapterSendUncertain as exc:
            msg = str(exc)
            # Normalize empty/opaque losses (incl. bare TimeoutError) with phase+budget.
            if "refuse retry ()" in msg or msg.rstrip().endswith("()"):
                raise AdapterSendUncertain(
                    f"ChatGPT phase={phase}: CDP evaluate timed out or dropped "
                    f"(budget={budget:.2f}s); refuse retry — check the browser, do not resend"
                ) from exc
            raise
        if phase == 'baseline':
            self._dispatcher_ack = None
        if phase == 'ack' and result.get('confirmed'):
            self._dispatcher_ack = result['turnId']
        return result

    def copy_last_response(self):
        if not getattr(self, '_dispatcher_ack', None) or not self._pending_outbound:
            raise AdapterAmbiguity('Dispatcher: no acknowledged outbound; refuse stale reply')
        with background_page(self._cdp):
            return self._copy_last_response_background()

    def _copy_last_response_background(self):
        """Return the assistant reply paired to the ACK'd outbound, only when settled.

        Fail closed: no ack/outbound, pin/op mismatch, or settle budget exhausted
        without identical non-streaming snapshots. Does not resend or clear uncertain.
        """
        ack = getattr(self, '_dispatcher_ack', None)
        if not ack or not self._pending_outbound:
            raise AdapterAmbiguity('Dispatcher: no acknowledged outbound; refuse stale reply')
        samples = int(getattr(self, 'reply_stable_samples', _REPLY_STABLE_SAMPLES) or _REPLY_STABLE_SAMPLES)
        gap = float(getattr(self, 'reply_stable_gap', _REPLY_STABLE_GAP) or _REPLY_STABLE_GAP)
        budget = float(getattr(self, 'reply_stable_budget', _REPLY_STABLE_BUDGET) or _REPLY_STABLE_BUDGET)
        samples = max(2, samples)
        gap = max(0.05, gap)
        budget = max(gap * samples, budget)
        deadline = time.monotonic() + budget
        stable_text = None
        streak = 0
        while time.monotonic() < deadline:
            # Prefer atomic streaming from reply_js; keep page-state as a belt check.
            if self.is_generating():
                stable_text = None
                streak = 0
                time.sleep(gap)
                continue
            data = self._cdp.evaluate(
                reply_js(self.pinned_conversation_id, ack, self._pending_outbound),
                await_promise=False,
                timeout=5,
            )
            if not isinstance(data, dict) or not data.get('ok'):
                # Wrong pin / replaced op / structure — hard stop, not a settle retry signal.
                raise AdapterAmbiguity('Dispatcher reply: ' + str(data))
            if data.get('streaming') or not data.get('ready'):
                stable_text = None
                streak = 0
                time.sleep(gap)
                continue
            text = data.get('text')
            if not isinstance(text, str) or not text:
                stable_text = None
                streak = 0
                time.sleep(gap)
                continue
            if text == stable_text:
                streak += 1
            else:
                stable_text = text
                streak = 1
            if streak >= samples:
                if self.is_generating():
                    stable_text = None
                    streak = 0
                    time.sleep(gap)
                    continue
                return stable_text
            time.sleep(gap)
        # Transient for ChromeGptProvider poll until reply_timeout; never a resend.
        raise AdapterAmbiguity('ChatGPT: correlated reply unstable')
