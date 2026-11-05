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


def test_attach_menu_never_brings_native_window_forward():
    from test_chatgpt_txt_attach_experiment import _FakeChooserCdp
    cdp = _FakeChooserCdp()
    original = cdp.call
    def call(method, params):
        assert method not in ('Page.bringToFront','Browser.setWindowBounds','Browser.getWindowForTarget')
        return original(method,params)
    cdp.call = call
    CdpFileAttach(cdp).ensure_upload_from_computer_trigger()
    assert any(m == 'DOM.enable' for m,_ in cdp.calls)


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

def test_structural_label_does_not_depend_on_button_language():
    html = '<form><textarea id="prompt-textarea"></textarea><input id="docs" type="file" accept=".txt"><label for="docs">任意のラベル</label></form>'
    class Eval:
        def evaluate(self, expression, **kwargs):
            return dom_eval(html,expression)
    candidates = CdpFileAttach(Eval())._query_attach_candidates()
    assert len(candidates)==1
    assert candidates[0]["why"]=="structural_upload"
    assert candidates[0]["structural"]


def test_composer_plus_testid_is_menu_not_file_upload():
    class Eval:
        def evaluate(self, expression, **kwargs):
            return dom_eval('<button data-testid="composer-plus-btn">任意</button>',expression)
    candidates = CdpFileAttach(Eval())._query_attach_candidates()
    assert len(candidates)==1 and candidates[0]["why"]=="plus_menu"
