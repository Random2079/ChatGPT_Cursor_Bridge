"""Offline experiment: TXT attach via file-chooser intercept (no Live Send)."""
from __future__ import annotations

import http.server
import json
import socketserver
import threading
import time
from pathlib import Path

import pytest

from bridge.experiments.chatgpt_txt_attach import (
    CONFIRM_TXT_ATTACH_LIVE,
    LIVE_GATE,
    AmbiguousFileInput,
    AttachmentTimeout,
    CdpFileAttach,
    LiveAttachNotArmed,
    NoEligibleFileInput,
    build_context_txt,
    evaluate_reply_for_operation,
    probe_attachment_ready_js,
    resolve_unique_txt_input,
)

FIXTURE_HTML = Path(__file__).resolve().parent / "fixtures" / "txt_attach_form.html"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format, *args):  # noqa: A003
        return


@pytest.fixture()
def fixture_server():
    directory = str(FIXTURE_HTML.parent)
    handler = lambda *a, **k: _QuietHandler(*a, directory=directory, **k)  # noqa: E731
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/{FIXTURE_HTML.name}"
    try:
        httpd.shutdown()
    except Exception:
        pass
    try:
        httpd.server_close()
    except Exception:
        pass


def test_build_and_reply_guards(tmp_path: Path):
    a = build_context_txt(tmp_path / "a")
    b = build_context_txt(tmp_path / "b")
    assert a.operation_id != b.operation_id
    out = evaluate_reply_for_operation("done", operation_id=a.operation_id, marker=a.marker)
    assert out.status == "uncertain" and out.resend_allowed is False


def test_resolve_unique_and_ambiguous():
    inv = {
        "ok": True,
        "count": 4,
        "inputs": [
            {"index": 0, "accept": "image/*", "disabled": False, "inComposer": True, "multiple": False},
            {"index": 1, "accept": "image/*,video/*", "disabled": False, "inComposer": True, "multiple": True},
            {"index": 2, "accept": "image/*", "disabled": False, "inComposer": True, "multiple": True},
            {"index": 7, "accept": "", "disabled": False, "inComposer": True, "multiple": True, "id": "files"},
        ],
    }
    assert resolve_unique_txt_input(inv).index == 7
    with pytest.raises(AmbiguousFileInput):
        resolve_unique_txt_input(
            {
                "ok": True,
                "count": 2,
                "inputs": [
                    {"index": 0, "accept": "", "disabled": False, "inComposer": True, "multiple": True},
                    {"index": 1, "accept": "", "disabled": False, "inComposer": True, "multiple": True},
                ],
            }
        )
    with pytest.raises(NoEligibleFileInput):
        resolve_unique_txt_input(
            {
                "ok": True,
                "count": 1,
                "inputs": [
                    {"index": 0, "accept": "image/*", "disabled": False, "inComposer": True, "multiple": False},
                ],
            }
        )


class _FakeChooserCdp:
    """Simulates fileChooserOpened + exact file on input after set."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self._files_set = False
        self._backend = 99
        self._events: list[dict] = []
        self.filename = "bridge_context.txt"

    def call(self, method: str, params: dict | None = None, timeout: float | None = None):
        params = params or {}
        self.calls.append((method, params))
        if method in ("Page.enable", "DOM.enable", "Page.bringToFront"):
            return {}
        if method == 'Browser.getWindowForTarget':
            return {'windowId': 1, 'bounds': {'windowState': 'normal'}}
        if method == "Page.setInterceptFileChooserDialog":
            return {}
        if method == "DOM.setFileInputFiles":
            assert params.get("backendNodeId") == self._backend
            assert params.get("files")
            self._files_set = True
            return {}
        if method == "DOM.getDocument":
            return {"root": {"nodeId": 1}}
        if method == "DOM.querySelector":
            return {"nodeId": 7}
        if method == "DOM.getBoxModel":
            return {"model": {"content": [10, 10, 30, 10, 30, 30, 10, 30]}}
        if method == "Input.dispatchMouseEvent":
            return {}
        if method == "Runtime.evaluate":
            return {"result": {"objectId": "x"}}
        if method == "DOM.requestNode":
            return {"nodeId": 42}
        raise AssertionError(method)

    def clear_event_buffer(self, method: str | None = None):
        self._events.clear()

    def wait_event(self, method: str, *, timeout: float = 10.0):
        assert method == "Page.fileChooserOpened"
        return {"backendNodeId": self._backend, "mode": "selectSingle"}

    def evaluate(self, expression: str, *, await_promise: bool = False, timeout: float | None = None):
        if 'attachPageVisible' in expression:
            return {'attachPageVisible': True}
        if "candidates" in expression and "fixture_attach_btn" in expression:
            return {
                "ok": True,
                "candidates": [
                    {
                        "why": "fixture_attach_btn",
                        "rank": 100,
                        "tag": "BUTTON",
                        "id": "attach-btn",
                        "testid": "",
                        "aria": "",
                        "text": "Attach TXT",
                    }
                ],
            }
        if "count" in expression and "inComposer" in expression:
            return {
                "ok": True,
                "count": 2,
                "inputs": [
                    {
                        "index": 0,
                        "accept": "image/*",
                        "disabled": False,
                        "files": 0,
                        "fileNames": [],
                        "inComposer": True,
                        "multiple": False,
                        "id": "img",
                        "name": "",
                        "testid": "",
                        "className": "",
                        "visibleBox": False,
                        "contextHint": "",
                    },
                    {
                        "index": 1,
                        "accept": "",
                        "disabled": False,
                        "files": 1 if self._files_set else 0,
                        "fileNames": [self.filename] if self._files_set else [],
                        "inComposer": True,
                        "multiple": True,
                        "id": "file",
                        "name": "",
                        "testid": "",
                        "className": "",
                        "visibleBox": False,
                        "contextHint": "attach file",
                    },
                ],
            }
        if "want" in expression or "inputHits" in expression:
            if self._files_set:
                return {
                    "ok": True,
                    "ready": True,
                    "reason": "ok",
                    "fileOk": True,
                    "chipOk": True,
                    "uploading": False,
                    "inputHits": [{"id": "file", "accept": "", "name": self.filename, "size": 10}],
                    "chipHits": [{"text": f"{self.filename} (10 bytes)", "tag": "SPAN"}],
                    "want": self.filename,
                }
            return {
                "ok": True,
                "ready": False,
                "reason": "no_exact_file",
                "fileOk": False,
                "chipOk": False,
                "uploading": False,
                "inputHits": [],
                "chipHits": [],
                "want": self.filename,
            }
        return {"ok": False}


def test_attach_via_file_chooser_uses_backend_node_id(tmp_path: Path):
    bundle = build_context_txt(tmp_path)
    fake = _FakeChooserCdp()
    fake.filename = bundle.context_path.name
    helper = CdpFileAttach(fake)
    out = helper.attach_via_file_chooser([bundle.context_path])
    assert out["ok"]
    assert out["event"]["backendNodeId"] == 99
    assert "fileChooserOpened" in out["method"]
    assert "CDP_mouse" in out["method"]
    methods = [m for m, _ in fake.calls]
    assert "Page.setInterceptFileChooserDialog" in methods
    assert "Input.dispatchMouseEvent" in methods
    set_call = next(p for m, p in fake.calls if m == "DOM.setFileInputFiles")
    assert set_call["backendNodeId"] == 99
    assert "nodeId" not in set_call
    ready = helper.wait_attachment_ready(bundle.context_path.name, timeout_s=1.0)
    assert ready["ready"] is True
    assert ready["fileOk"] is True


def test_live_gate_and_uncertain():
    LIVE_GATE.disarm()
    with pytest.raises(ValueError):
        LIVE_GATE.arm(live_send_phrase="x", txt_attach_phrase=CONFIRM_TXT_ATTACH_LIVE)
    LIVE_GATE.arm(
        live_send_phrase="OWNER_ALLOWS_LIVE_SEND",
        txt_attach_phrase=CONFIRM_TXT_ATTACH_LIVE,
    )
    assert LIVE_GATE.status()["armed"]
    LIVE_GATE.disarm()
    with pytest.raises(LiveAttachNotArmed):
        LIVE_GATE.require_armed()


def test_cancel_or_pin_change_during_chooser_never_uploads(tmp_path):
    """Stop/navigation after chooser opens must prevent DOM.setFileInputFiles."""
    bundle = build_context_txt(tmp_path)
    fake = _FakeChooserCdp()
    opened = False
    original_wait = fake.wait_event

    def wait(*args, **kwargs):
        nonlocal opened
        opened = True
        return original_wait(*args, **kwargs)

    def guard():
        if opened:
            raise RuntimeError("cancelled or pin changed")

    fake.wait_event = wait
    with pytest.raises(RuntimeError, match="cancelled or pin changed"):
        CdpFileAttach(fake).attach_via_file_chooser([bundle.context_path], guard=guard)
    assert not fake._files_set
    assert ("Page.setInterceptFileChooserDialog", {"enabled": False}) in fake.calls


def _chrome_up(port: int = 9222) -> bool:
    try:
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


@pytest.mark.skipif(not _chrome_up(), reason="Bridge Chrome CDP :9222 not up")
def test_fixture_noise_without_file_is_not_ready(tmp_path: Path, fixture_server: str):
    """Sidebar 'контекст' / 'Загрузка…' must NOT make ready=true."""
    from bridge.cdp.client import SyncCdp, browser_ws_url, list_targets

    browser = SyncCdp(browser_ws_url(9222), enable_runtime=False)
    page = None
    target_id = None
    try:
        created = browser.call("Target.createTarget", {"url": fixture_server}, timeout=10)
        target_id = created.get("targetId")
        page_info = None
        for _ in range(30):
            for t in list_targets(9222):
                if (t.get("id") == target_id or FIXTURE_HTML.name in (t.get("url") or "")) and t.get(
                    "webSocketDebuggerUrl"
                ):
                    page_info = t
                    break
            if page_info:
                break
            time.sleep(0.15)
        assert page_info
        page = SyncCdp(page_info["webSocketDebuggerUrl"])
        for _ in range(20):
            if page.evaluate(
                "(() => document.readyState==='complete' && !!document.getElementById('noise'))()",
                await_promise=False,
                timeout=3,
            ):
                break
            time.sleep(0.15)
        helper = CdpFileAttach(page)
        probe = helper.probe_attachment("bridge_context.txt")
        assert probe["ready"] is False
        assert probe["fileOk"] is False
        assert probe["inputHits"] == []
        # Old bug: chipHits would fire on sidebar; new probe must stay empty/not ready.
        assert probe["ready"] is False
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
        if target_id:
            try:
                browser.call("Target.closeTarget", {"targetId": target_id}, timeout=5)
            except Exception:
                pass
        try:
            browser.close()
        except Exception:
            pass


@pytest.mark.skipif(not _chrome_up(), reason="Bridge Chrome CDP :9222 not up")
def test_real_cdp_file_chooser_intercept_on_fixture(tmp_path: Path, fixture_server: str):
    from bridge.cdp.client import SyncCdp, browser_ws_url, list_targets

    bundle = build_context_txt(tmp_path)
    browser = SyncCdp(browser_ws_url(9222), enable_runtime=False)
    page = None
    target_id = None
    try:
        created = browser.call("Target.createTarget", {"url": fixture_server}, timeout=10)
        target_id = created.get("targetId")
        page_info = None
        for _ in range(30):
            for t in list_targets(9222):
                if (t.get("id") == target_id or FIXTURE_HTML.name in (t.get("url") or "")) and t.get(
                    "webSocketDebuggerUrl"
                ):
                    page_info = t
                    break
            if page_info:
                break
            time.sleep(0.15)
        assert page_info
        page = SyncCdp(page_info["webSocketDebuggerUrl"])
        for _ in range(20):
            if page.evaluate(
                "(() => !!document.getElementById('file'))()",
                await_promise=False,
                timeout=3,
            ):
                break
            time.sleep(0.15)

        helper = CdpFileAttach(page)
        # Before attach: noise must not pass
        assert helper.probe_attachment(bundle.context_path.name)["ready"] is False

        out = helper.attach_via_file_chooser([bundle.context_path], chooser_timeout_s=8.0)
        assert out["ok"]
        assert out["event"]["backendNodeId"]
        time.sleep(0.35)
        ready = helper.wait_attachment_ready(bundle.context_path.name, timeout_s=8.0)
        assert ready["ready"] is True
        assert ready["fileOk"] is True
        assert len(ready["inputHits"]) == 1
        assert ready["inputHits"][0]["name"] == bundle.context_path.name

        check = page.evaluate(
            "(() => ({n: document.getElementById('file').files.length,"
            " name: document.getElementById('file').files[0]?.name || ''}))()",
            await_promise=False,
            timeout=3,
        )
        assert check.get("n") == 1
        assert check.get("name") == bundle.context_path.name
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
        if target_id:
            try:
                browser.call("Target.closeTarget", {"targetId": target_id}, timeout=5)
            except Exception:
                pass
        try:
            browser.close()
        except Exception:
            pass


def test_probe_js_mentions_false_pass_guard():
    js = probe_attachment_ready_js("bridge_context.txt")
    assert "inputHits" in js
    assert "контекст" in js  # documents the guard comment/path
    assert "includes(stem)" not in js
