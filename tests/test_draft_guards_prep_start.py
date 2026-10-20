"""Offline regressions: Prep/Start draft guards (ChatGPT + Cursor)."""

from __future__ import annotations

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from bridge.adapters.base import AgentRole, AdapterAmbiguity
from bridge.cdp.discover import ChatTarget
from bridge.markers import SEND_MARKER
from bridge import prep_pin_live as prep
from test_prep_pin_live import _body_turns, _cg


def _cursor_wb() -> ChatTarget:
    return ChatTarget(
        9226,
        "W1",
        "Cursor Agents",
        "vscode-file://workbench",
        "ws://127.0.0.1:9/devtools/page/W1",
        "cursor",
    )


def test_diagnose_not_ready_when_chatgpt_draft_in_draft_field(monkeypatch):
    """Regression: page state uses `draft`, not composerDraft — must PREP_BLOCK."""
    monkeypatch.setattr(
        prep,
        "probe_cdp",
        lambda port: {"cdp_ok": True, "listening": True, "port": port},
    )
    monkeypatch.setattr(prep, "list_chatgpt_chats", lambda _p=9222: [_cg()])
    monkeypatch.setattr(prep, "list_cursor_workbenches", lambda _p=9226: [_cursor_wb()])
    monkeypatch.setattr(prep, "diagnose_cursor", lambda _p=9226: {"state": "ready"})

    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def is_generating(self):
            return False

        def _page_state(self):
            return {
                "body": _body_turns(("assistant", f"test ping 1\n{SEND_MARKER}")),
                "hasComposer": True,
                "streaming": False,
                "draft": "test pong 1",
            }

        def close(self):
            pass

    class FakeCursor:
        def __init__(self, *_a, **_k):
            self._cdp = self

        def evaluate(self, js):
            if "const want" in js:
                return {"found": True, "already": True, "busyStop": False}
            return {}

        def is_generating(self):
            return False

        def _snap(self):
            return {
                "hasPrompt": True,
                "promptDraft": "",
                "streaming": False,
                "visibleStopCount": 0,
            }

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    monkeypatch.setattr(prep, "CursorCdpAdapter", FakeCursor)
    rep = prep.diagnose_pin_prep()
    assert rep.chatgpt and rep.chatgpt.get("has_send") is True
    assert rep.chatgpt.get("has_draft") is True
    assert not rep.ok
    assert any("unsent text" in b.lower() for b in rep.blockers)


def test_seed_refuses_draft_even_when_send_marker_present(monkeypatch):
    body = _body_turns(("assistant", f"test ping 1\n{SEND_MARKER}"))
    sent: list[str] = []

    class FakeCG:
        pinned_conversation_id = "abc-123"

        def __init__(self, *_a, **_k):
            pass

        def _page_state(self):
            return {"body": body, "hasComposer": True, "streaming": False, "draft": "test pong 1"}

        def paste_and_send(self, text):
            sent.append(text)

        def close(self):
            pass

    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", FakeCG)
    r = prep.ensure_chatgpt_bridge_seed(_cg())
    assert r["ok"] is False
    assert r["reason"] == "composer_draft"
    assert sent == []


def test_cursor_read_js_exposes_prompt_draft():
    from tests.test_cursor_dom import _run_snap

    setup = r"""
const shell = el({ cls: 'agent-panel-conversation-shell' });
const prompt = el({ cls: 'ui-prompt-input', parent: shell, aria: 'Prompt', text: 'leftover draft' });
prompt.getAttribute = (n) => n === 'aria-label' ? 'Prompt' : null;
global.document = {
  title: 'Agents',
  querySelectorAll: (s) => {
    if (s === '[aria-label="Prompt"]') return [prompt];
    if (s === 'button') return [];
    return [];
  },
  querySelector: () => null,
  body: { innerText: '' },
};
"""
    data = _run_snap(setup)
    assert data.get("promptDraft") == "leftover draft"


def test_cursor_insert_js_refuses_foreign_draft():
    from bridge.adapters.cdp_cursor import _INSERT_JS_TMPL

    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    js = _INSERT_JS_TMPL.format(text=json.dumps("outbound only"))
    harness = r"""
const prompt = {
  innerText: 'user kept typing',
  value: '',
  className: '',
  tagName: 'DIV',
  offsetWidth: 100,
  offsetHeight: 20,
  focus() {},
};
global.document = {
  querySelector: () => null,
  querySelectorAll: (sel) => (sel.includes('Prompt') ? [prompt] : []),
  execCommand: () => false,
};
console.log(JSON.stringify(%s));
""" % js
    proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out.get("reason") == "composer_draft"


def test_validate_live_start_pair_blocks_chatgpt_draft(monkeypatch):
    monkeypatch.setattr(prep, "find_progress_blocker", lambda _j: None)
    class FakeCG:
        def _page_state(self):
            return {
                "body": _body_turns(("assistant", f"ok\n{SEND_MARKER}")),
                "hasComposer": True,
                "streaming": False,
                "draft": "test pong 1",
            }

    class FakeCu:
        def read_composer_draft(self):
            return ""

        def is_generating(self):
            return False

        def _snap(self):
            return {"hasPrompt": True, "promptDraft": ""}

    blockers = prep.validate_live_start_pair(
        FakeCG(), FakeCu(), journal=SimpleNamespace(close=lambda: None)  # type: ignore[arg-type]
    )
    assert any("ChatGPT composer" in b for b in blockers)


def test_gui_prep_logs_prep_block_on_draft(monkeypatch):
    import app as gui_module

    rep = prep.PrepReport(
        ok=False,
        chrome_ok=True,
        cursor_cdp_ok=True,
        blockers=[prep.CHATGPT_DRAFT_BLOCKER + " (test pong 1)"],
        composer_blockers=[prep.CHATGPT_DRAFT_BLOCKER],
        chatgpt={"has_send": True, "has_draft": True},
    )
    monkeypatch.setattr("bridge.durable_submit.find_progress_blocker", lambda: None)
    monkeypatch.setattr(prep, "diagnose_pin_prep", lambda **_: rep)
    monkeypatch.setattr(prep, "run_prep", lambda **_: rep)
    monkeypatch.setattr(gui_module.messagebox, "askyesno", lambda *a, **k: True)

    gui = gui_module.BridgeApp.__new__(gui_module.BridgeApp)
    lines: list[str] = []
    gui._append_log = lines.append
    gui.prep_status = SimpleNamespace(set=lambda _t: None)
    gui._apply_pin_preset = lambda: None
    gui._prep_pin_test()
    assert any("PREP_BLOCK" in line and "unsent text" in line for line in lines)


def test_gui_start_refuses_engine_on_draft(monkeypatch):
    import app as gui_module

    started: list[bool] = []

    class FakeEngine:
        def __init__(self, *args, **kwargs):
            started.append(True)

        def start(self, **kwargs):
            started.append(True)

    monkeypatch.setattr(gui_module, "BridgeEngine", FakeEngine)
    monkeypatch.setattr(
        prep,
        "validate_live_start_pair",
        lambda *a, **k: [prep.CHATGPT_DRAFT_BLOCKER],
    )

    cg = SimpleNamespace(role=AgentRole.CHATGPT, close=lambda: None)
    cu = SimpleNamespace(role=AgentRole.CURSOR, close=lambda: None)

    gui = gui_module.BridgeApp.__new__(gui_module.BridgeApp)
    gui.engine = None
    gui.mode = SimpleNamespace(get=lambda: "live")
    gui.max_relays = SimpleNamespace(get=lambda: 2)
    gui._live_adapters = []
    gui._append_log = lambda _l: None
    gui._on_state = lambda _s: None
    gui._close_live = lambda: None
    gui._build_live_pair = lambda: (cg, cu)
    monkeypatch.setattr(
        "bridge.mock_journal.journal_for_bridge_start",
        lambda *a, **k: SimpleNamespace(path="work/test-journal.sqlite3", close=lambda: None),
    )
    monkeypatch.setattr(gui_module.messagebox, "showerror", lambda *a, **k: None)

    gui._start()
    assert started == []
    assert gui.engine is None


def test_cursor_paste_and_send_refuses_draft(monkeypatch):
    from bridge.adapters.cdp_cursor import CursorCdpAdapter

    class FakeCdp:
        def evaluate(self, *args, **kwargs):
            raise AssertionError("must not insert with foreign draft")

        def close(self):
            pass

    ad = CursorCdpAdapter.__new__(CursorCdpAdapter)
    ad._cdp = FakeCdp()
    ad.settle_seconds = 0
    monkeypatch.setattr(ad, "is_generating", lambda: False)
    monkeypatch.setattr(ad, "read_composer_draft", lambda: "foreign text")
    with pytest.raises(AdapterAmbiguity, match="refuse overwrite"):
        ad.paste_and_send("bridge outbound")


@pytest.fixture(autouse=True)
def no_native_gui(monkeypatch):
    import app as gui
    for name in ("showwarning", "showerror", "showinfo"):
        monkeypatch.setattr(gui.messagebox, name, lambda *a, **k: None)


@pytest.fixture
def surfaces(monkeypatch):
    """Read-only fake surfaces; any unexpected seed is counted, never sent."""
    from bridge.adapters.cdp_cursor import CursorCdpAdapter
    state = SimpleNamespace(
        cg={"hasComposer": True, "body": _body_turns(("assistant", "ready\n" + SEND_MARKER)),
            "draft": "", "streaming": False},
        cu={"hasPrompt": True, "promptDraft": "", "streaming": False},
        already=True, switched_draft="", clicks=0, submits=[], cg_error=None, cu_error=None,
    )
    class CG:
        role = AgentRole.CHATGPT
        name = "ChatGPT offline"
        pinned_conversation_id = "abc-123"
        def __init__(self, *args): pass
        def _page_state(self):
            if state.cg_error: raise state.cg_error
            return dict(state.cg)
        def is_generating(self): return False
        def paste_and_send(self, text): state.submits.append(("cg", text))
        def close(self): pass
    class CU:
        role = AgentRole.CURSOR
        name = "Cursor offline"
        def __init__(self, *args): self._cdp = self
        def evaluate(self, js):
            if "el.click()" in js:
                state.clicks += 1
                state.already = True
                state.cu["promptDraft"] = state.switched_draft
                return {"ok": True}
            return {"found": True, "already": state.already}
        def _snap(self):
            if state.cu_error: raise state.cu_error
            return dict(state.cu)
        read_composer_draft = CursorCdpAdapter.read_composer_draft
        def is_generating(self): return False
        def copy_last_response(self): return "BRIDGE_READY"
        def paste_and_send(self, text): state.submits.append(("cu", text))
        def close(self): pass
    state.cg_adapter, state.cu_adapter = CG(), CU()
    monkeypatch.setattr(prep, "ChatGPTCdpAdapter", CG)
    monkeypatch.setattr(prep, "CursorCdpAdapter", CU)
    monkeypatch.setattr(prep, "probe_cdp", lambda port: {"cdp_ok": True})
    monkeypatch.setattr(prep, "list_chatgpt_chats", lambda *args: [_cg()])
    monkeypatch.setattr(prep, "list_cursor_workbenches", lambda *args: [_cursor_wb()])
    monkeypatch.setattr(prep, "diagnose_cursor", lambda *args: {"state": "ready"})
    monkeypatch.setattr(prep.time, "sleep", lambda *args: None)
    return state


@pytest.mark.parametrize("cg_draft,cu_draft,ready", [
    ("", "", True), ("  ", "\n", True),
    ("test pong 1", "", False), ("", "test pong 1", False),
    ("personal draft", "cursor draft", False),
])
def test_both_drafts_block_diagnose_and_all_prep_actions(surfaces, cg_draft, cu_draft, ready):
    surfaces.cg["draft"] = cg_draft
    surfaces.cu["promptDraft"] = cu_draft
    diag = prep.diagnose_pin_prep()
    assert diag.ok is ready
    report = prep.run_prep(send_cursor_seed=True)
    assert report.ok is ready
    assert surfaces.submits == [] and surfaces.clicks == 0
    assert surfaces.cg["draft"] == cg_draft
    assert surfaces.cu["promptDraft"] == cu_draft
    assert bool(report.composer_blockers) is not ready
    if not ready:
        assert report.actions_done == []


@pytest.mark.parametrize("side", ["cg", "cu"])
def test_draft_stops_prep_before_opposite_seed(surfaces, side):
    surfaces.cg["body"] = ""
    if side == "cg": surfaces.cg["draft"] = prep.CHATGPT_SEED
    else: surfaces.cu["promptDraft"] = prep.CURSOR_SEED
    report = prep.run_prep(send_cursor_seed=True)
    assert not report.ok and report.composer_blockers
    assert report.actions_done == [] and surfaces.submits == [] and surfaces.clicks == 0


@pytest.mark.parametrize("already", [True, False])
def test_cursor_selected_or_other_agent_draft_blocks_direct_select(surfaces, already):
    surfaces.already = already
    surfaces.cu["promptDraft"] = "unsent cursor text"
    out = prep.select_cursor_agent_safe(surfaces.cu_adapter)
    assert not out["ok"] and out["reason"] == "composer_draft"
    assert surfaces.clicks == 0 and surfaces.submits == []


def test_cursor_target_draft_after_switch_blocks_both_seeds(surfaces):
    surfaces.already = False
    surfaces.switched_draft = "saved target draft"
    report = prep.run_prep(send_cursor_seed=True)
    assert not report.ok
    assert surfaces.clicks == 1 and surfaces.submits == []
    assert surfaces.cu["promptDraft"] == "saved target draft"


@pytest.mark.parametrize("side", ["cg", "cu"])
def test_gui_prep_draft_blocks_before_confirmation_or_actions(surfaces, monkeypatch, side):
    import app as gui
    (surfaces.cg if side == "cg" else surfaces.cu)["draft" if side == "cg" else "promptDraft"] = "kept text"
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: pytest.fail("must not offer actions"))
    monkeypatch.setattr(prep, "run_prep", lambda **k: pytest.fail("must not prepare"))
    controller = gui.BridgeApp.__new__(gui.BridgeApp)
    lines, statuses = [], []
    controller._append_log = lines.append
    controller.prep_status = SimpleNamespace(set=statuses.append)
    controller._apply_pin_preset = lambda: None
    controller._prep_pin_test()
    assert any("PREP_BLOCK" in line for line in lines)
    assert statuses[-1].startswith("PREP_BLOCK")
    assert surfaces.submits == [] and surfaces.clicks == 0


@pytest.mark.parametrize("side", ["cg", "cu", "empty"])
@pytest.mark.parametrize("first", ["cg", "cu"])
def test_gui_start_checks_actual_pair_in_both_directions(surfaces, monkeypatch, side, first):
    import app as gui
    if side == "cg": surfaces.cg["draft"] = "unsent"
    if side == "cu": surfaces.cu["promptDraft"] = "unsent"
    # Cursor-first is allowed with no existing ChatGPT assistant seed.
    if first == "cu": surfaces.cg["body"] = ""
    started, lines = [], []
    class Engine:
        def __init__(self, *args, **kwargs): pass
        def start(self, **kwargs): started.append(True)
    monkeypatch.setattr(gui, "BridgeEngine", Engine)
    controller = gui.BridgeApp.__new__(gui.BridgeApp)
    controller.engine = None
    controller._live_adapters = []
    controller.mode = SimpleNamespace(get=lambda: "live")
    controller.max_relays = SimpleNamespace(get=lambda: 2)
    controller._append_log = lines.append
    controller._on_state = lambda *args: None
    pair = (surfaces.cg_adapter, surfaces.cu_adapter)
    controller._build_live_pair = lambda: pair if first == "cg" else pair[::-1]
    controller._start()
    assert bool(started) is (side == "empty")
    assert any("START_BLOCK" in line for line in lines) is (side != "empty")
    assert surfaces.submits == [] and surfaces.clicks == 0


@pytest.mark.parametrize("side", ["cg", "cu"])
@pytest.mark.parametrize("fault", ["missing", "error"])
def test_unknown_composer_blocks_prep_and_start(surfaces, side, fault):
    if fault == "missing":
        (surfaces.cg if side == "cg" else surfaces.cu)["hasComposer" if side == "cg" else "hasPrompt"] = False
    else:
        setattr(surfaces, side + "_error", RuntimeError("offline probe failure"))
    report = prep.run_prep()
    assert not report.ok and report.composer_blockers
    assert prep.validate_live_start_pair(surfaces.cg_adapter, surfaces.cu_adapter)
    assert surfaces.submits == [] and surfaces.clicks == 0


@pytest.mark.parametrize("draft", ["leftover draft", "outbound only"])
@pytest.mark.parametrize("surface", ["cg", "cu"])
def test_in_page_send_guard_preserves_even_equal_draft(surface, draft):
    from bridge.adapters.cdp_cursor import _INSERT_JS_TMPL
    from bridge.adapters.chatgpt_send_js import insert_js
    node = shutil.which("node")
    if not node: pytest.skip("Node required")
    js = (_INSERT_JS_TMPL.format(text=json.dumps("outbound only")) if surface == "cu"
          else insert_js("outbound only", "abc", "tok"))
    harness = r"""
const draft = %s;
const prompt = {innerText:draft,value:'',className:'',tagName:'DIV',offsetWidth:100,offsetHeight:20,
 getAttribute:()=>'',focus(){throw Error('must preserve focus') }};
global.location={href:'https://chatgpt.com/c/abc'};
global.window={getComputedStyle:()=>({display:'block',visibility:'visible',opacity:'1'})};
global.document={querySelector:()=>null,querySelectorAll:()=>[prompt],
 execCommand(){throw Error('must not mutate')}};
const result = %s;
console.log(JSON.stringify({result, kept:prompt.innerText}));
""" % (json.dumps(draft), js)
    proc = subprocess.run([node,"-e",harness],text=True,capture_output=True,timeout=10)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["result"]["reason"] == "composer_draft" and out["kept"] == draft


@pytest.mark.parametrize("draft", ["foreign text", ""])
def test_cursor_click_refuses_changed_composer_without_submit(draft):
    from bridge.adapters.cdp_cursor import _CLICK_SEND_JS
    node = shutil.which("node")
    if not node: pytest.skip("Node required")
    js = _CLICK_SEND_JS.replace("const expected = null;", 'const expected = "outbound";', 1)
    harness = r"""
const prompt={innerText:%s,className:'',offsetWidth:100,offsetHeight:20};
global.document={querySelectorAll:()=>[prompt],querySelector(){throw Error('must not seek send')}};
console.log(JSON.stringify(%s));
""" % (json.dumps(draft), js)
    proc=subprocess.run([node,"-e",harness],text=True,capture_output=True,timeout=10)
    assert proc.returncode == 0, proc.stderr
    out=json.loads(proc.stdout)
    assert not out["ok"] and not out["clicked"]
    assert out["reason"] == "composer_changed_before_click"


@pytest.mark.parametrize("side", [0, 1])
def test_direct_engine_start_resume_restart_preserves_source_until_draft_cleared(monkeypatch, side):
    from bridge.adapters.simple_mock import demo_pair_limit3
    from bridge.engine import BridgeEngine, BridgeState
    from bridge.logging_util import BridgeLogger
    from bridge.safety import SafetyConfig
    from test_send_journal import _wait_paused
    pair = demo_pair_limit3()
    drafts, reads, sends, lines = ["", ""], [], [], []
    drafts[side] = "unsent personal text"
    for index, agent in enumerate(pair):
        original_read, original_send = agent.copy_last_response, agent.paste_and_send
        monkeypatch.setattr(agent, "read_composer_draft", lambda i=index: drafts[i], raising=False)
        def read(i=index, original=original_read):
            reads.append(i)
            return original()
        def send(text, i=index, original=original_send):
            sends.append((i, text))
            return original(text)
        monkeypatch.setattr(agent, "copy_last_response", read)
        monkeypatch.setattr(agent, "paste_and_send", send)
    def engine():
        return BridgeEngine(*pair, logger=BridgeLogger(on_line=lines.append),
            safety=SafetyConfig(max_relays=1,settle_seconds=.01,poll_interval_seconds=.01))
    first = engine()
    try:
        first.start()
        _wait_paused(first)
        first.resume()
        _wait_paused(first)
        assert reads == [] and sends == [] and first.relays == 0
        assert drafts[side] == "unsent personal text"
    finally:
        first.stop()
        first.join(2)
    second = engine()
    try:
        second.start()
        _wait_paused(second)
        assert reads == [] and sends == []
        drafts[side] = ""  # User clears it manually; no automatic composer mutation.
        second.resume()
        second.join(3)
        assert second.state == BridgeState.STOPPED and second.relays == 1
        assert len(sends) == 1 and sends[0][1] == "A-seed hello"
        assert any("DRAFT_BLOCK" in line for line in lines)
    finally:
        second.stop()
        second.join(2)


@pytest.mark.parametrize("field", ["draft", "composerDraft"])
@pytest.mark.parametrize("draft", ["", " ", "test pong 1"])
def test_canonical_and_legacy_draft_fields(field, draft):
    from bridge.adapters.chatgpt_guard import extract_composer_draft
    assert bool(extract_composer_draft({field:draft})) is bool(draft.strip())


def test_relay_limit_stops_before_any_further_composer_probe(monkeypatch):
    from bridge.adapters.simple_mock import demo_pair_limit3
    from bridge.engine import BridgeEngine, BridgeState
    from bridge.safety import SafetyConfig
    pair = demo_pair_limit3()
    engine = BridgeEngine(*pair, safety=SafetyConfig(max_relays=1,settle_seconds=.01,poll_interval_seconds=.01))
    def read_draft():
        if engine.relays: raise AssertionError("must stop at limit before more CDP reads")
        return ""
    for agent in pair:
        monkeypatch.setattr(agent,"read_composer_draft",read_draft,raising=False)
    try:
        engine.start()
        engine.join(3)
        assert engine.state == BridgeState.STOPPED and engine.relays == 1
    finally:
        engine.stop()
        engine.join(2)
