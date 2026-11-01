"""Execute production attachment probes against a local jsdom, no network."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bridge.adapters.chatgpt_file_attach import AmbiguousFileInput, CdpFileAttach, NoEligibleFileInput, probe_attachment_ready_js

ROOT = Path(__file__).resolve().parents[1]


def dom_eval(html, expression):
    node = shutil.which('node')
    jsdom = ROOT / 'desktop_ui/node_modules/jsdom'
    if not node or not jsdom.exists():
        pytest.skip('Local Node/jsdom required')
    script = (
        'const {JSDOM}=require(' + json.dumps(str(jsdom)) + ');'
        'const d=new JSDOM(' + json.dumps(html) + ');global.document=d.window.document;'
        'd.window.HTMLElement.prototype.getClientRects=function(){return [{width:100,height:20}]};'
        'd.window.HTMLElement.prototype.getBoundingClientRect=function(){return {width:100,height:20}};'
        "Object.defineProperty(d.window.HTMLElement.prototype,'innerText',{get(){return this.textContent}});"
        "const input=document.querySelector('input');if(input)Object.defineProperty(input,'files',{value:[{name:'context.txt',size:20}]});"
        'console.log(JSON.stringify(eval(' + json.dumps(expression) + ')));'
    )
    return json.loads(subprocess.check_output([node, '-e', script], text=True, encoding='utf-8'))


@pytest.mark.parametrize('chip,busy,history,ready', [
    ('', '', '', False),  # selected input is not a finished upload
    ('', '', '<span>context.txt</span>', False),  # old transcript cannot satisfy it
    ('<span>context.txt</span>', '<span role="progressbar"></span>', '', False),
    ('<span>context.txt</span>', '', '', True),
    ('<span>context.txt.copy</span>', '', '', False),
    ('<span>prefix_context.txt</span>', '', '', False),
])
def test_upload_ready_requires_exact_settled_composer_chip(chip, busy, history, ready):
    html = f'<main>{history}</main><form><textarea id="prompt-textarea"></textarea><input type="file"><span data-testid="attachment-chip">{chip}{busy}</span></form>'
    result = dom_eval(html, probe_attachment_ready_js('context.txt'))
    assert result['ready'] is ready


def test_duplicate_upload_controls_remain_ambiguous():
    class Eval:
        def evaluate(self, expression, **kwargs):
            return dom_eval('<button>Upload from computer</button><button>Upload from computer</button>', expression)
    candidates = CdpFileAttach(Eval())._query_attach_candidates()
    assert len(candidates) == 2


def test_modern_composer_without_form_has_upload_scope():
    html = '<div class="ComposerLayoutRoot-main"><div><p contenteditable="true" role="textbox" class="ProseMirror"></p></div><span data-testid="attachment-chip">context.txt</span></div>'
    result = dom_eval(html, probe_attachment_ready_js('context.txt'))
    assert result['ready'] is True
    assert result['chipOk'] is True


def test_multiple_editors_cannot_confirm_attachment():
    html = '<form><textarea></textarea><div role="textbox" contenteditable="true"></div><span>context.txt</span></form>'
    result = dom_eval(html, probe_attachment_ready_js('context.txt'))
    assert result['ready'] is False
    assert result['reason'] == 'ambiguous_composer'


@pytest.mark.parametrize('extra,reason', [
    ('<span data-testid="attachment-chip">other.txt</span>','unexpected_attachments'),
    ('','no_exact_file'),
])
def test_plain_text_or_foreign_attachment_cannot_pass(extra, reason):
    card = '<span data-testid="attachment-chip">context.txt</span>' if extra else ''
    html = '<form><textarea></textarea><span>context.txt</span>'+card+extra+'</form>'
    result = dom_eval(html, probe_attachment_ready_js('context.txt'))
    assert not result['ready']
    assert result['reason'] == reason


def test_error_card_cannot_pass():
    html = '<form><textarea></textarea><span data-testid="attachment-chip"><span>context.txt</span><span role="alert">Ошибка загрузки</span></span></form>'
    result = dom_eval(html, probe_attachment_ready_js('context.txt'))
    assert not result['ready']
    assert result['reason'] == 'upload_failed'


def test_failed_activation_never_clicks_hidden_target(monkeypatch):
    class Cdp:
        calls = []
        def call(self, method, params):
            self.calls.append(method)
            return {'windowId': 1, 'bounds': {'windowState': 'normal'}}
        def evaluate(self, *args, **kwargs):
            return {'attachPageVisible': False}
    cdp = Cdp()
    clock = iter([0, 4])
    monkeypatch.setattr('bridge.adapters.chatgpt_file_attach.time.monotonic', lambda: next(clock))
    with pytest.raises(NoEligibleFileInput, match='remains hidden'):
        CdpFileAttach(cdp).ensure_upload_from_computer_trigger()
    assert cdp.calls == ['DOM.enable', 'Browser.getWindowForTarget', 'Page.bringToFront']


def test_minimized_window_is_restored_before_activation(monkeypatch):
    from test_chatgpt_txt_attach_experiment import _FakeChooserCdp
    cdp = _FakeChooserCdp()
    original = cdp.call
    def call(method, params):
        if method == 'Browser.getWindowForTarget':
            cdp.calls.append((method,params))
            return {'windowId': 42, 'bounds': {'windowState': 'minimized'}}
        if method == 'Browser.setWindowBounds':
            cdp.calls.append((method,params))
            assert params == {'windowId':42,'bounds':{'windowState':'normal'}}
            return {}
        return original(method,params)
    cdp.call = call
    CdpFileAttach(cdp).ensure_upload_from_computer_trigger()
    names = [m for m,_ in cdp.calls]
    assert names.index('Browser.setWindowBounds') < names.index('Page.bringToFront')


def test_activation_waits_for_stable_viewport():
    from test_chatgpt_txt_attach_experiment import _FakeChooserCdp
    cdp = _FakeChooserCdp()
    original = cdp.evaluate
    widths = iter([100, 120, 120])
    samples = []
    def evaluate(expression, **kwargs):
        if 'attachPageVisible' in expression:
            width = next(widths)
            samples.append(width)
            return {'attachPageVisible':True,'width':width,'height':100}
        return original(expression, **kwargs)
    cdp.evaluate = evaluate
    CdpFileAttach(cdp).ensure_upload_from_computer_trigger()
    assert samples == [100,120,120]


def test_ready_must_settle_across_two_probes():
    helper = CdpFileAttach(None)
    reads = []
    states = iter([{'ready': True}, {'ready': False}, {'ready': True}, {'ready': True}])
    def probe(name):
        reads.append(name)
        return next(states)
    helper.probe_attachment = probe
    assert helper.wait_attachment_ready('context.txt', timeout_s=2, poll_s=.01)['ready']
    assert len(reads) == 4


def test_wrong_file_size_never_becomes_ready():
    helper = CdpFileAttach(None)
    helper.probe_attachment = lambda name: {'ready':True,'inputHits':[{'size':21}]}
    with pytest.raises(AmbiguousFileInput, match='size differs'):
        helper.wait_attachment_ready('context.txt', expected_size=20)


@pytest.mark.parametrize('reason',['unexpected_attachments','upload_failed'])
def test_bad_card_state_stops_without_poll_retry(reason):
    helper = CdpFileAttach(None)
    calls = []
    def probe(name):
        calls.append(name)
        return {'ready':False,'reason':reason}
    helper.probe_attachment = probe
    with pytest.raises(AmbiguousFileInput,match=reason):
        helper.wait_attachment_ready('context.txt')
    assert calls == ['context.txt']


def test_adapter_reports_exact_phase_without_retry(tmp_path, monkeypatch):
    from bridge.adapters.base import AdapterSendUncertain
    from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
    calls = []
    class Helper:
        last_phase = 'activation_visibility'
        def __init__(self, cdp):
            pass
        def attach_via_file_chooser(self, *args, **kwargs):
            calls.append('attach')
            raise TimeoutError('read response lost')
    monkeypatch.setattr('bridge.adapters.chatgpt_file_attach.CdpFileAttach', Helper)
    adapter = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
    adapter._cdp = None
    with pytest.raises(AdapterSendUncertain, match='phase=activation_visibility.*TimeoutError'):
        adapter._attach_file_before_insert(tmp_path/'context.txt', cancel=None)
    assert calls == ['attach']
