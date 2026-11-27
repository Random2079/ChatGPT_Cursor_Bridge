"""Python adapter + actual sync JS in a persistent offline Node DOM (no CDP sockets)."""
from __future__ import annotations
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
import pytest
from bridge.adapters.base import AdapterSendUncertain, AgentRole
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.chatgpt_send_js import baseline_js,insert_js,probe_send_js,click_send_js,ack_js
from bridge.cdp.discover import ChatTarget
from bridge.durable_submit import durable_paste_and_send
from bridge.engine import BridgeEngine,BridgeState
from bridge.fg_guard import FgSnapshot
from bridge.logging_util import BridgeLogger
from bridge.safety import SafetyConfig
from bridge.send_journal import SendJournal
from chatgpt_node_cdp import NodeCdp
from test_send_journal import _ChatGptSrc,_wait_paused

PIN="PINNED-ID-111"
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def node_adapter(monkeypatch):
    if not shutil.which("node"): pytest.skip("Node required for offline DOM execution")
    clients=[]
    monkeypatch.setattr("bridge.fg_guard.foreground",lambda:FgSnapshot(1,"offline"))
    def make(options=None):
        cdp=NodeCdp(options);clients.append(cdp)
        ad=ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
        ad._cdp=cdp;ad.pinned_conversation_id=PIN;ad.pinned_target_id="offline-tab"
        ad.require_conversation=True;ad._pending_outbound=None;ad._bootstrap_seed_allowed=True
        ad.name="ChatGPT offline";ad.role=AgentRole.CHATGPT
        ad.send_button_timeout=.12;ad.ack_timeout=.06;ad.send_poll_interval=.002
        ad.target=ChatTarget(9222,"offline-tab","Bridge test",f"https://chatgpt.com/c/{PIN}","ws://unused","chatgpt")
        return ad,cdp
    yield make
    for c in clients:c.close()

@pytest.mark.parametrize("options",[{}, {"delayed":True},{"delayed":True,"missingSend":True},
    {"ackDelay":True},{"labels":True},{"contenteditable":True},{"foreignSend":True,"outsideUser":True}])
def test_actual_js_delays_and_scopes_single_submit_and_ack(node_adapter,options):
    ad,cdp=node_adapter(options)
    payload='exact  text\n"%%PINNED%%"'
    ad.paste_and_send(payload)
    stats=cdp.stats()
    # Contenteditable may fire input twice (failed insertText + br fallback).
    assert stats["clicks"]==1 and stats["inserts"]>=1 and stats["receipts"]==[payload]
    assert ad._pending_outbound==payload
    assert cdp.phases.count("insert")==cdp.phases.count("click_send")==1
    assert max(cdp.timeouts)<=2
    if options.get("delayed"):assert stats["probes"]==3
    if options.get("ackDelay"):assert stats["acks"]==3

@pytest.mark.parametrize("options",[
    {"twoComposers":True},{"twoSend":True},{"missingSend":True,"foreignSend":True},
    {"noForm":True,"foreignSend":True},{"truncate":True},{"replaceOnInput":True},
    {"replaceBeforeProbe":True},{"removeBeforeClick":True},{"replaceButton":True},
    {"changeDraft":True},{"pinChange":True},{"contextLoss":True},{"transcriptBeforeClick":True}])
def test_actual_dom_changes_never_submit(node_adapter,options):
    ad,cdp=node_adapter(options)
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("exact text",send_button_timeout=.025)
    assert cdp.stats()["clicks"]==0 and cdp.stats()["receipts"]==[]
    assert ad._pending_outbound is None
    if options.get("changeDraft"):assert cdp.stats()["draft"]=="personal draft"

@pytest.mark.parametrize("options",[{"noAck":True},{"clickError":True},{"extraAck":True},
    {"noAck":True,"spoofLabels":True},{"noAck":True,"oldTexts":["same"]}])
def test_lost_or_ambiguous_confirmation_never_becomes_ok(node_adapter,options,isolated_send_journal):
    ad,cdp=node_adapter(options)
    outcome=durable_paste_and_send(ad,"same",action="offline.phased")
    assert outcome.uncertain and cdp.stats()["clicks"]==1
    assert cdp.stats()["receipts"]==["same"] and ad._pending_outbound is None
    again=durable_paste_and_send(ad,"same",action="offline.phased")
    assert again.blocked and cdp.stats()["clicks"]==1
    journal=SendJournal.open(isolated_send_journal)
    assert journal.find_blocking_operation().send_payload=="same"
    journal.close()


def test_old_same_text_needs_new_user_id(node_adapter):
    ad,cdp=node_adapter({"oldTexts":["same"]})
    ad.paste_and_send("same")
    assert cdp.stats()["receipts"]==["same"] and ad._pending_outbound=="same"


def test_repeated_click_evaluate_is_latched_even_if_text_is_restored(node_adapter):
    ad,cdp=node_adapter()
    before=cdp.evaluate(baseline_js(PIN),await_promise=False)["turns"]
    cdp.evaluate(insert_js("hello",PIN,"token",before),await_promise=False)
    assert cdp.evaluate(probe_send_js("hello",PIN,"token"),await_promise=False)["ready"]
    assert cdp.evaluate(click_send_js("hello",PIN,"token"),await_promise=False)["clicked"]
    cdp.request(cmd="eval",js="prompt.value='hello'; true")
    second=cdp.evaluate(click_send_js("hello",PIN,"token"),await_promise=False)
    assert not second["ok"] and cdp.stats()["clicks"]==1


@pytest.mark.parametrize("phase",["baseline","insert","probe_send","click_send","ack"])
def test_cancel_at_every_boundary_prevents_followup_mutation(node_adapter,phase):
    ad,cdp=node_adapter({"delayed":True})
    cancelled={"value":False}
    cdp.after_phase=lambda name,result:cancelled.update(value=True) if name==phase else None
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("hello",cancel=lambda:cancelled["value"])
    stats=cdp.stats()
    assert stats["clicks"]==(1 if phase in ("click_send","ack") else 0)
    if phase=="baseline":assert stats["inserts"]==0
    if phase!="ack":assert "ack" not in cdp.phases


@pytest.mark.parametrize("command",["pause","stop"])
def test_engine_pause_stop_during_ready_wait_blocks_submit(node_adapter,command):
    ad,cdp=node_adapter({"delayed":True})
    source=_ChatGptSrc();lines=[]
    eng=BridgeEngine(source,ad,logger=BridgeLogger(on_line=lines.append),
        safety=SafetyConfig(max_relays=2,settle_seconds=.01,poll_interval_seconds=.01))
    cdp.after_phase=lambda phase,result:getattr(eng,command)() if phase=="probe_send" else None
    try:
        eng.start()
        if command=="pause":_wait_paused(eng)
        else:eng.join(3)
        assert cdp.stats()["clicks"]==0 and eng.relays==0
        assert not any("| OK |" in line for line in lines)
    finally:eng.stop();eng.join(3)


def test_real_adapter_unknown_blocks_resume_start_and_child_process(node_adapter,isolated_send_journal):
    ad,cdp=node_adapter({"clickError":True})
    source=_ChatGptSrc();lines=[]
    eng=BridgeEngine(source,ad,logger=BridgeLogger(on_line=lines.append),
        safety=SafetyConfig(max_relays=2,settle_seconds=.01,poll_interval_seconds=.01))
    try:
        eng.start();_wait_paused(eng)
        assert cdp.stats()["clicks"]==1 and eng.relays==0
        eng.resume();_wait_paused(eng)
    finally:eng.stop();eng.join(3)
    assert not any("| OK |" in line for line in lines)
    journal=SendJournal.open(isolated_send_journal)
    record=journal.find_blocking_operation()
    assert record and record.raw_source_response and record.send_payload==cdp.stats()["receipts"][0]
    journal.close()
    before=list(cdp.phases)
    eng.start();_wait_paused(eng);eng.stop();eng.join(3)
    assert before==cdp.phases and cdp.stats()["clicks"]==1
    child=r"""
import sys,time
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.simple_mock import demo_pair_limit3
from bridge.engine import BridgeEngine,BridgeState
from bridge.send_journal import SendJournal
src,dst=demo_pair_limit3()
def fail(*a,**k):raise AssertionError('must not read or submit')
src.copy_last_response=fail;dst.paste_and_send=fail
for _ in range(2):
 e=BridgeEngine(src,dst);e.start();deadline=time.monotonic()+2
 while e.state!=BridgeState.PAUSED and time.monotonic()<deadline:time.sleep(.01)
 assert e.state==BridgeState.PAUSED and e.relays==0
 e.resume();assert e.state==BridgeState.PAUSED;e.stop();e.join(2)
j=SendJournal();assert j.find_blocking_operation().raw_source_response;j.close()
print('blocked')
"""
    proc=subprocess.run([sys.executable,'-B','-c',child],cwd=ROOT,
        env={**os.environ,"BRIDGE_SEND_JOURNAL_PATH":str(isolated_send_journal)},
        text=True,capture_output=True,timeout=10)
    assert proc.returncode==0,proc.stderr
    assert proc.stdout.strip().endswith("blocked") and cdp.stats()["clicks"]==1


@pytest.mark.parametrize("options",[{"unknownSubmit":True},{"oldTexts":["old"],"noUserIds":True}])
def test_unknown_controls_and_unverifiable_history_refuse(node_adapter,options):
    ad,cdp=node_adapter(options)
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("hello",send_button_timeout=.02)
    assert cdp.stats()["clicks"]==0
    if options.get("noUserIds"):assert cdp.stats()["inserts"]==0


def test_cancel_before_entry_has_no_cdp_or_mutation(node_adapter):
    ad,cdp=node_adapter()
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("hello",cancel=lambda:True)
    assert cdp.phases==[] and cdp.stats()["inserts"]==cdp.stats()["clicks"]==0


@pytest.mark.parametrize("timeout",[0,float('inf'),float('nan'),31])
def test_send_budget_cannot_be_unbounded(node_adapter,timeout):
    ad,cdp=node_adapter()
    with pytest.raises(ValueError):ad.paste_and_send("hello",send_button_timeout=timeout)
    assert cdp.phases==[] and cdp.stats()["clicks"]==0


@pytest.mark.parametrize("options",[
    {"modernLayout":True,"contenteditable":True,"h4Labels":True,"oldTexts":["same"]},
    {"modernLayout":True,"contenteditable":True,"h4Labels":True,"ackDelay":True,"delayed":True},
])
def test_observed_modern_chatgpt_layout_h4_identity(node_adapter,options):
    ad,cdp=node_adapter(options)
    ad.paste_and_send("same")
    assert cdp.stats()["clicks"]==1 and ad._pending_outbound=="same"


def test_h4_nested_user_text_is_one_message(node_adapter):
    ad,cdp=node_adapter({"h4Labels":True,"oldTexts":["old"],"nestedUserContent":True})
    ad.paste_and_send("hello")
    assert cdp.stats()["clicks"]==1


def test_h4_independent_user_text_containers_remain_ambiguous(node_adapter):
    ad,cdp=node_adapter({"h4Labels":True,"oldTexts":["old"],"ambiguousUserContent":True})
    with pytest.raises(AdapterSendUncertain):
        ad.paste_and_send("hello")
    assert cdp.stats()["inserts"]==cdp.stats()["clicks"]==0


def test_send_outside_modern_shell_but_inside_form_is_not_used(node_adapter):
    ad,cdp=node_adapter({"modernLayout":True,"foreignFormSend":True,"missingSend":True})
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("hello",send_button_timeout=.02)
    assert cdp.stats()["clicks"]==0


def test_h4_rerender_of_old_identical_text_is_not_ack(node_adapter):
    ad,cdp=node_adapter({"h4Labels":True,"oldTexts":["same"],"noAck":True,"recreateOldTurn":True})
    with pytest.raises(AdapterSendUncertain):ad.paste_and_send("same")
    assert cdp.stats()["clicks"]==1 and ad._pending_outbound is None


def test_no_unpinned_home_submit(node_adapter):
    from bridge.adapters.base import AdapterAmbiguity
    ad,cdp=node_adapter();ad.pinned_conversation_id=None
    with pytest.raises(AdapterAmbiguity,match="pinned"):ad.paste_and_send("hello")
    assert cdp.phases==[] and cdp.stats()["inserts"]==cdp.stats()["clicks"]==0
