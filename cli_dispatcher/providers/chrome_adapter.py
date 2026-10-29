"""Dispatcher-only ACK/reply handling for a virtualized ChatGPT transcript.

The Bridge adapter and its journal stay unchanged. Pre-submit guards and the
one-click latch remain inherited; only the post-submit evidence rule changes.
"""
import json
import time
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.base import AdapterAmbiguity, AdapterSendUncertain
from bridge.adapters import chatgpt_send_js as shared

_OLD_DELTA = '''  if (current.length !== baseline.length + 1 || !sameTurns(current.slice(0,-1),baseline))
    return {ok:false,reason:'ambiguous_user_turn_delta'};'''
_NEW_DELTA = '''  const prefix = current.slice(0,-1);
  // Virtualization may remove only an old prefix. No overlap means no proof.
  const dropped = baseline.length - prefix.length;
  if (dropped < 0 || (baseline.length > 0 && prefix.length === 0)
      || !sameTurns(prefix, baseline.slice(dropped)))
    return {ok:false,reason:'ambiguous_user_turn_delta',baselineCount:baseline.length,currentCount:current.length};'''


def dispatcher_phase(expression: str, phase: str) -> str:
    if phase == 'ack':
        if expression.count(_OLD_DELTA) != 1:
            raise AdapterSendUncertain('Dispatcher ACK template changed; refuse retry')
        expression = expression.replace(_OLD_DELTA, _NEW_DELTA)
    return expression


def reply_js(pin, turn_id, text):
    # Reuse exact role/container/identity validation, but pair DOM neighbours,
    # not users[i] with assistants[i] (virtualization invalidates that pairing).
    return ('(() => { const pinned=' + json.dumps(pin) + '; const wantedId=' + json.dumps(turn_id)
            + '; const wantedText=' + json.dumps(text) + ';' + shared._COMMON_HELPERS + r'''
      const bad=pinCheck(pinned); if(bad) return bad;
      const op=readOp();
      const main=document.querySelector('main, [role="main"]');
      if(!op || !op.submitted || op.turnScope !== main || op.text !== wantedText)
        return {ok:false,reason:'reply_operation_changed'};
      const users=listUserTurns();
      const index=users.findIndex(t=>t.id===wantedId && t.text===wantedText);
      if(index<0) return {ok:false,reason:'acknowledged_user_not_visible'};
      const heads=[...main.querySelectorAll('h4.sr-only, h5.sr-only, h6.sr-only')].filter(h=>
        /^(Вы сказали:|You said:|ChatGPT сказал:|ChatGPT said:)$/i.test(h.textContent.trim()));
      const userHeads=heads.filter(h=>/^(Вы сказали:|You said:)$/i.test(h.textContent.trim()));
      if(userHeads.length!==users.length) return {ok:false,reason:'unverifiable_reply_structure'};
      const next=heads[heads.indexOf(userHeads[index])+1];
      if(!next) return {ok:true,ready:false};
      if(!/^(ChatGPT сказал:|ChatGPT said:)$/i.test(next.textContent.trim()))
        return {ok:false,reason:'no_adjacent_assistant'};
      const candidates=[...next.parentElement.querySelectorAll('[data-markdown-text-style="assistant-message"], .markdown')];
      const blocks=candidates.filter(n=>!candidates.some(parent=>parent!==n && parent.contains(n)));
      if(!blocks.length) return {ok:true,ready:false};
      if(blocks.length!==1) return {ok:false,reason:'ambiguous_reply_content'};
      const text=String(blocks[0].innerText||'').trim();
      return {ok:true,ready:!!text,text,turnId:wantedId};
    })()''')


# ACK near-deadline polls must never drop below this CDP floor.
_ACK_CDP_FLOOR = 0.35
_DEFAULT_PHASE_CAP = 2.0
# Insert needs a separate capped budget (not a blind raise of ack/probe/click).
# Live hello packs (~2k payload / writeComposerExact) left a full draft while the
# 2s CDP wait timed out — floor raised from evidence, still hard-capped.
_INSERT_PHASE_FLOOR = 5.0
_INSERT_PHASE_CAP = 8.0
_INSERT_CHARS_PER_EXTRA_SEC = 4_000


def dispatcher_phase_budget(phase: str, timeout: float, expression: str = "") -> float:
    """Dispatcher CDP budgets: ACK floor 0.35s; insert sized 5–8s; other phases ≤2s."""
    if phase == "insert":
        extra = len(expression) // _INSERT_CHARS_PER_EXTRA_SEC
        return float(
            max(
                _INSERT_PHASE_FLOOR,
                min(int(_INSERT_PHASE_CAP), 2 + extra),
            )
        )
    return max(_ACK_CDP_FLOOR, min(_DEFAULT_PHASE_CAP, float(timeout or 2.0)))


class DispatcherChatGPTAdapter(ChatGPTCdpAdapter):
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
        ack = getattr(self, '_dispatcher_ack', None)
        if not ack or not self._pending_outbound:
            raise AdapterAmbiguity('Dispatcher: no acknowledged outbound; refuse stale reply')
        def read():
            if self.is_generating():
                raise AdapterAmbiguity('ChatGPT still generating')
            data = self._cdp.evaluate(reply_js(self.pinned_conversation_id, ack, self._pending_outbound),
                                      await_promise=False, timeout=5)
            if not isinstance(data, dict) or not data.get('ok'):
                raise AdapterAmbiguity('Dispatcher reply: ' + str(data))
            if not data.get('ready'):
                raise AdapterAmbiguity('ChatGPT: correlated reply unstable')
            return data['text']
        first = read()
        time.sleep(.4)
        if read() != first:
            raise AdapterAmbiguity('ChatGPT: correlated reply unstable')
        return first
