"""Real submits stay behind the host grant. Fake CDP only — no Live Send."""
from __future__ import annotations

import ast
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.cdp.discover import ChatTarget
from bridge.durable_submit import gated_adapter_submit
from bridge.host_send_gate import HostSendDenied, bound_submit
from cli_dispatcher.desktop_fixture import create_fixture, fixture_command
from cli_dispatcher.desktop_r2 import LiveSendGuardProvider, ensure_sandbox_root
from cli_dispatcher.desktop_service import DesktopService
from cli_dispatcher.live_send_auth import CONFIRM_PHRASE, disarm_live_send
from cli_dispatcher.providers.base import TurnResult
from cli_dispatcher.task_authorization import TaskAuthorization, scoped_readiness
from tests.chatgpt_phased_fake_cdp import PhasedFakeCdp

ROOT = Path(__file__).resolve().parents[1]


def _target() -> ChatTarget:
    return ChatTarget(
        port=9222,
        target_id="T1",
        title="Bridge only",
        url="https://chatgpt.com/c/PINNED-ID-111",
        ws_url="ws://127.0.0.1:9/devtools/page/T1",
        kind="chatgpt",
    )


@pytest.fixture
def fake_cdp(monkeypatch):
    PhasedFakeCdp.instances.clear()
    monkeypatch.setattr("bridge.adapters.cdp_chatgpt.SyncCdp", PhasedFakeCdp)
    yield
    PhasedFakeCdp.instances.clear()


def _until(predicate, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _close(service):
    if getattr(service, "busy", False):
        try:
            service.stop_task(service.operation)
        except Exception:
            pass
        _until(lambda: not service.busy)
    service.close()


def _adapter() -> ChatGPTCdpAdapter:
    ad = ChatGPTCdpAdapter(_target())
    ad.send_button_timeout = 0.08
    ad.ack_timeout = 0.08
    ad.send_poll_interval = 0.001
    return ad


def test_direct_and_experiment_submit_do_not_touch_cdp(fake_cdp):
    ad = _adapter()
    with pytest.raises(HostSendDenied):
        ad.paste_and_send("ping", poll_interval=0.001)
    with pytest.raises(HostSendDenied):
        gated_adapter_submit(ad, "ping")
    assert PhasedFakeCdp.instances[-1].click_count == 0
    tree = ast.parse((ROOT / "bridge" / "experiments" / "txt_attach_live_e2e.py").read_text(encoding="utf-8"))
    assert not any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "paste_and_send"
        for node in ast.walk(tree)
    )


def test_live_attach_phrase_does_not_grant_the_experiment(tmp_path, monkeypatch):
    from bridge.experiments import txt_attach_live_e2e as live
    from bridge.experiments.chatgpt_txt_attach import CONFIRM_TXT_ATTACH_LIVE

    sends = []

    class FakeAdapter:
        def __init__(self, target):
            self.target = target
            self.pinned_conversation_id = "abc"
            self._cdp = object()

        def _page_state(self):
            return {
                "href": "https://chatgpt.com/c/abc",
                "conversationId": "abc",
                "hasComposer": True,
                "streaming": False,
                "body": "",
                "draft": "",
            }

        def paste_and_send(self, *args, **kwargs):
            sends.append(args)
            raise AssertionError("experiment sent without a host grant")

        def close(self):
            return None

    class FakeHelper:
        def __init__(self, _cdp):
            return None

        def inventory_file_inputs(self):
            return {"count": 1}

        def resolve_unique_txt_input(self, _inv):
            return SimpleNamespace(to_dict=lambda: {"ok": True})

        def attach_via_file_chooser(self, *_a, **_k):
            raise AssertionError("attach without a host grant")

    monkeypatch.setattr(live, "ChatGPTCdpAdapter", FakeAdapter)
    monkeypatch.setattr(live, "CdpFileAttach", FakeHelper)
    monkeypatch.setattr(
        live,
        "_pick_bridge_chat",
        lambda port=9222: ChatTarget(port, "T", "Bridge", "https://chatgpt.com/c/abc", "ws://unused", "chatgpt"),
    )
    plan = live.prepare_live_txt_e2e(
        work_dir=tmp_path / "txt",
        execute_live=True,
        arm_live_send_phrase=CONFIRM_PHRASE,
        arm_txt_attach_phrase=CONFIRM_TXT_ATTACH_LIVE,
    )
    assert plan.verdict == "NO-GO"
    assert "host_grant_missing" in plan.blockers
    assert sends == []
    assert plan.executed.get("sent") is False


def test_forged_grant_cannot_open_the_gate(tmp_path, fake_cdp):
    root = ensure_sandbox_root(tmp_path / "sandbox")
    project = create_fixture(root / "projects")
    service = DesktopService(
        root / "state", [project], lambda p: (_ for _ in ()).throw(AssertionError("no providers")),
        fixture_command(), chrome_session_id="test-pin", sandbox_root=root, is_fixture=False,
        allowed_paths=["result.txt"], readiness_probe=lambda: {}, supports_task_permissions=True,
    )
    try:
        service.prepare_task(service.get_snapshot()["selected"], "Write ready")
        assert _until(lambda: not service.busy), service.message
        assert service.preview, service.message
        grant = TaskAuthorization(service.preview, service.preview_id)
        with pytest.raises(HostSendDenied):
            with bound_submit(grant, payload="ping"):
                pass
        ad = _adapter()
        with pytest.raises(HostSendDenied):
            ad.paste_and_send("ping", poll_interval=0.001)
        assert PhasedFakeCdp.instances[-1].click_count == 0
    finally:
        _close(service)


def test_granted_host_path_passes_the_same_gate(tmp_path, fake_cdp):
    disarm_live_send()
    root = ensure_sandbox_root(tmp_path / "sandbox")
    project = create_fixture(root / "projects")
    clicks = {}

    def evidence():
        return dict(
            status="disarmed", ready=False, live_send_armed=False, blockers=["live_send_disarmed"],
            backend_ok=True, cdp={"cdp_ok": True}, pin_open=True, chat={"authorized": True},
            cursor_available=True, legacy_guard={"ok": True, "blocked": False},
        )

    class Chrome:
        reply_timeout = 20

        def send(self, prompt, **kwargs):
            ad = _adapter()
            ad.paste_and_send(prompt, poll_interval=0.001, ack_timeout=0.2, send_button_timeout=0.2)
            clicks["n"] = PhasedFakeCdp.instances[-1].click_count
            plan = dict(summary="Записать результат", steps=["Изменить result.txt"], files=["result.txt"],
                        change_size="small", requires_approval=False)
            return TurnResult(json.dumps(dict(action="complete", instruction="", reason="checked", plan=plan)),
                              session_id="test-pin", outcome="ok")

        def stop(self):
            return None

    class Cursor:
        reply_timeout = 20
        calls = 0

        def execute(self, prompt, **kwargs):
            self.calls += 1
            raise AssertionError("complete plan must not execute")

        def stop(self):
            return None

    chrome, cursor = Chrome(), Cursor()

    def factory(path, *, authorization=None):
        assert authorization is not None and path == project
        check = lambda: scoped_readiness(evidence(), authorization, project=project, pin="test-pin")
        return (
            LiveSendGuardProvider(chrome, readiness_check=check, pin="test-pin",
                                  sessions_path=tmp_path / "legacy.json", authorization=authorization, project=project),
            LiveSendGuardProvider(cursor, readiness_check=check, authorization=authorization, project=project),
        )

    service = DesktopService(
        root / "state", [project], factory, fixture_command(), chrome_session_id="test-pin",
        sandbox_root=root, is_fixture=False, allowed_paths=["result.txt"],
        readiness_probe=evidence, readiness_guard=evidence, supports_task_permissions=True,
    )
    try:
        service.prepare_task(service.get_snapshot()["selected"], "Write ready to result.txt")
        assert _until(lambda: not service.busy), service.message
        assert service.preview, service.message
        service.request_plan(service.preview_id, "granted-send", True)
        assert _until(lambda: not service.busy), service.message
        assert clicks.get("n") == 1, service.message
        assert cursor.calls == 0
        assert not any(getattr(item, "click_count", 0) > 1 for item in PhasedFakeCdp.instances)
    finally:
        _close(service)
        disarm_live_send()


def test_granted_large_prompt_retargets_before_the_same_gate(tmp_path, fake_cdp):
    disarm_live_send()
    root = ensure_sandbox_root(tmp_path / "sandbox")
    project = create_fixture(root / "projects")
    clicks = {}
    from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider

    class Recording:
        def __init__(self):
            self.sent = []
            self.attachment = None
            plan = dict(summary="Записать результат", steps=["Изменить result.txt"], files=["result.txt"],
                        change_size="small", requires_approval=False)
            self.reply = json.dumps(dict(action="complete", instruction="", reason="checked", plan=plan))

        def paste_and_send(self, text, *, cancel=None, attachment=None):
            self.sent.append(text)
            self.attachment = attachment
            _adapter().paste_and_send(text, poll_interval=0.001, ack_timeout=0.2, send_button_timeout=0.2)
            clicks["n"] = PhasedFakeCdp.instances[-1].click_count

        def is_generating(self):
            return False

        def copy_last_response(self):
            return self.reply

        def close(self):
            return None

    class Cursor:
        calls = 0

        def execute(self, prompt, **kwargs):
            self.calls += 1
            raise AssertionError("packed plan must not execute")

        def stop(self):
            return None

    recording, cursor = Recording(), Cursor()

    def evidence():
        return dict(
            status="disarmed", ready=False, live_send_armed=False, blockers=["live_send_disarmed"],
            backend_ok=True, cdp={"cdp_ok": True}, pin_open=True, chat={"authorized": True},
            cursor_available=True, legacy_guard={"ok": True, "blocked": False},
        )

    def factory(path, *, authorization=None):
        assert authorization is not None and path == project
        check = lambda: scoped_readiness(evidence(), authorization, project=project, pin="test-pin")
        chrome = ChromeGptProvider(tmp_path, pin="test-pin", adapter=recording, reply_timeout=5)
        return (
            LiveSendGuardProvider(chrome, readiness_check=check, pin="test-pin",
                                  sessions_path=tmp_path / "legacy.json", authorization=authorization, project=project),
            LiveSendGuardProvider(cursor, readiness_check=check, authorization=authorization, project=project),
        )

    service = DesktopService(
        root / "state", [project], factory, fixture_command(), chrome_session_id="test-pin",
        sandbox_root=root, is_fixture=False, allowed_paths=["result.txt"],
        readiness_probe=evidence, readiness_guard=evidence, supports_task_permissions=True,
    )
    try:
        service.prepare_task(service.get_snapshot()["selected"], "Write ready " + ("z" * 3000))
        assert _until(lambda: not service.busy), service.message
        assert service.preview, service.message
        service.request_plan(service.preview_id, "granted-txt", True)
        assert _until(lambda: not service.busy, seconds=20), service.message
        assert clicks.get("n") == 1, service.message
        assert len(recording.sent) == 1
        assert "Bridge context file attached" in recording.sent[0]
        assert len(recording.sent[0]) < 2500
        assert recording.attachment is not None
        body = Path(recording.attachment).read_text(encoding="utf-8")
        assert "zzzz" in body and len(body) > len(recording.sent[0])
        assert cursor.calls == 0
    finally:
        _close(service)
        disarm_live_send()


def test_real_chrome_provider_large_prompt_does_not_click_without_a_grant(tmp_path, fake_cdp):
    from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider

    adapter = _adapter()
    provider = ChromeGptProvider(tmp_path, pin="PINNED-ID-111", adapter=adapter, reply_timeout=2)
    result = provider.send("PROTOCOL\n" + ("z" * 3000), session_id="PINNED-ID-111")
    assert result.outcome == "error"
    assert "нет разрешения host" in (result.error or "")
    assert PhasedFakeCdp.instances[-1].click_count == 0


def test_cursor_execute_does_not_spawn_without_a_host_grant(tmp_path):
    from cli_dispatcher.providers.cursor_cli import CursorCliProvider

    spawned = []

    def fake_popen(cmd, **_kwargs):
        spawned.append(cmd)
        raise AssertionError("cursor spawned without a host grant")

    with (
        patch("cli_dispatcher.providers.cursor_cli.find_agent_cmd", return_value=["C:/fake/agent.exe"]),
        patch("cli_dispatcher.providers.cursor_cli.subprocess.Popen", side_effect=fake_popen),
    ):
        with pytest.raises(HostSendDenied):
            CursorCliProvider(tmp_path).execute("edit files", session_id=None, workspace=tmp_path)
        with pytest.raises(HostSendDenied):
            CursorCliProvider(tmp_path).send("ask files", session_id=None, mode="ask", workspace=tmp_path)
        with pytest.raises(HostSendDenied):
            CursorCliProvider(tmp_path).send("plan files", session_id=None, mode="plan", workspace=tmp_path)
    assert spawned == []


def test_direct_phase_without_submit_entry_is_refused(fake_cdp):
    ad = _adapter()
    with pytest.raises(HostSendDenied):
        ad._send_phases("ping", cancel=None, btn_timeout=0.05, ack_timeout=0.05, poll=0.001)
    assert PhasedFakeCdp.instances[-1].click_count == 0
