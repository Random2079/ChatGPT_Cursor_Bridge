"""Offline restore/connect readiness — no real CDP, no send/insert."""

from __future__ import annotations

import time

import pytest

from bridge.adapters.base import AdapterAmbiguity
from bridge.adapters.chatgpt_guard import pin_mismatch_message
from cli_dispatcher.providers import chrome_gpt as chrome_gpt_mod
from cli_dispatcher.providers.chrome_gpt import ChromeGptProvider


def _blank_mismatch(pin: str) -> AdapterAmbiguity:
    return AdapterAmbiguity(
        pin_mismatch_message(pinned=pin, current=None, href="about:blank")
    )


def test_restore_waits_while_metadata_c_url_but_dom_about_blank(monkeypatch):
    """create_tab metadata /c/ is not readiness; wait until live pin+composer."""
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    created = []
    states = {"n": 0}
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(
        setup,
        "create_tab",
        lambda port, url: created.append((port, url)) or {"id": "T1"},
    )
    # Metadata already claims /c/ while DOM is still blank — must not stop early.
    monkeypatch.setattr(
        provider,
        "_raw_target",
        lambda tid: {"id": tid, "url": "https://chatgpt.com/c/want-id"},
    )
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_WAIT_S", 2.0)

    def connect(*, pin, target_id=None):
        states["n"] += 1
        if states["n"] < 3:
            raise _blank_mismatch(pin)
        return pin

    monkeypatch.setattr(provider, "connect", connect)
    assert provider.restore("want-id") == "want-id"
    assert created == [(9222, "https://chatgpt.com/c/want-id")]
    assert states["n"] == 3


def test_restore_waits_for_delayed_composer_then_ready(monkeypatch):
    provider = ChromeGptProvider()
    monkeypatch.setattr(
        provider, "_open_tab_targets", lambda: [{"conversation_id": "open-id"}]
    )
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    attempts = {"n": 0}

    def connect(*, pin, target_id=None):
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise RuntimeError(
                "Чат открыт, но поле сообщения недоступно. Проверьте вход и загрузку страницы в Chrome."
            )
        return pin

    monkeypatch.setattr(provider, "connect", connect)
    assert provider.restore("open-id") == "open-id"
    assert attempts["n"] == 2


def test_restore_already_open_loading_tab_waits_without_new_tab(monkeypatch):
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    monkeypatch.setattr(
        provider, "_open_tab_targets", lambda: [{"conversation_id": "loading-id"}]
    )
    monkeypatch.setattr(
        setup, "create_tab", lambda *a: (_ for _ in ()).throw(AssertionError("no new tab"))
    )
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    n = {"c": 0}

    def connect(*, pin, target_id=None):
        n["c"] += 1
        if n["c"] == 1:
            raise _blank_mismatch(pin)
        return pin

    monkeypatch.setattr(provider, "connect", connect)
    assert provider.restore("loading-id") == "loading-id"
    assert n["c"] == 2


def test_restore_wrong_pin_fails_immediately_without_waiting(monkeypatch):
    provider = ChromeGptProvider()
    monkeypatch.setattr(
        provider, "_open_tab_targets", lambda: [{"conversation_id": "want"}]
    )
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_WAIT_S", 5.0)
    slept = []

    def connect(*, pin, target_id=None):
        raise AdapterAmbiguity(
            pin_mismatch_message(
                pinned=pin,
                current="other-id",
                href="https://chatgpt.com/c/other-id",
            )
        )

    monkeypatch.setattr(provider, "connect", connect)
    monkeypatch.setattr(chrome_gpt_mod.time, "sleep", lambda s: slept.append(s))
    t0 = time.monotonic()
    with pytest.raises(AdapterAmbiguity, match="other-id"):
        provider.restore("want")
    assert time.monotonic() - t0 < 1.0
    assert slept == []


def test_restore_login_href_fails_safely(monkeypatch):
    provider = ChromeGptProvider()
    monkeypatch.setattr(
        provider, "_open_tab_targets", lambda: [{"conversation_id": "want"}]
    )
    monkeypatch.setattr(
        provider,
        "connect",
        lambda *, pin, target_id=None: (_ for _ in ()).throw(
            AdapterAmbiguity("Not on /c/ conversation: https://chatgpt.com/auth/login")
        ),
    )
    with pytest.raises(AdapterAmbiguity, match="auth/login"):
        provider.restore("want")


def test_restore_bounded_timeout_preserves_no_send(monkeypatch):
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    created = []
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(
        setup,
        "create_tab",
        lambda port, url: created.append(url) or {"id": "T-timeout"},
    )
    monkeypatch.setattr(
        provider,
        "_raw_target",
        lambda tid: {"id": tid, "url": "https://chatgpt.com/c/slow-id"},
    )
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_WAIT_S", 0.05)
    monkeypatch.setattr(provider, "connect", lambda *, pin, target_id=None: (_ for _ in ()).throw(_blank_mismatch(pin)))
    with pytest.raises(RuntimeError, match="10 секунд|за .*секунд"):
        provider.restore("slow-id")
    assert created == ["https://chatgpt.com/c/slow-id"]
    assert len(created) == 1


def test_restore_keeps_created_target_id_and_never_duplicates(monkeypatch):
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    creates = []
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(
        setup,
        "create_tab",
        lambda port, url: creates.append({"id": "ONLY", "url": url}) or creates[-1],
    )
    meta_reads = []

    def raw(tid):
        meta_reads.append(tid)
        if len(meta_reads) < 2:
            return {"id": tid, "url": "about:blank"}
        return {"id": tid, "url": "https://chatgpt.com/c/once-id"}

    monkeypatch.setattr(provider, "_raw_target", raw)
    monkeypatch.setattr(chrome_gpt_mod, "_RESTORE_POLL_S", 0.01)
    monkeypatch.setattr(provider, "connect", lambda *, pin, target_id=None: pin)
    assert provider.restore("once-id") == "once-id"
    assert len(creates) == 1
    assert meta_reads and all(t == "ONLY" for t in meta_reads)


def test_restore_refuses_when_created_tab_navigates_to_other_conversation(monkeypatch):
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(setup, "create_tab", lambda *a: {"id": "T2"})
    monkeypatch.setattr(
        provider,
        "_raw_target",
        lambda tid: {"id": tid, "url": "https://chatgpt.com/c/foreign"},
    )
    monkeypatch.setattr(
        provider, "connect", lambda *, pin, target_id=None: (_ for _ in ()).throw(AssertionError("no connect"))
    )
    with pytest.raises(RuntimeError, match="другой разговор"):
        provider.restore("wanted")


def test_restore_create_without_target_id_fails_closed(monkeypatch):
    import cli_dispatcher.chrome_setup as setup

    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(setup, "create_tab", lambda *a: {"url": "https://chatgpt.com/c/x"})
    with pytest.raises(RuntimeError, match="id новой вкладки"):
        provider.restore("x")


def test_connect_error_kind_classifies_transitional_vs_fatal():
    assert chrome_gpt_mod._connect_error_kind(_blank_mismatch("p")) == "wait"
    assert (
        chrome_gpt_mod._connect_error_kind(
            RuntimeError("Чат открыт, но поле сообщения недоступно. x")
        )
        == "wait"
    )
    assert (
        chrome_gpt_mod._connect_error_kind(
            AdapterAmbiguity(
                pin_mismatch_message(
                    pinned="a", current="b", href="https://chatgpt.com/c/b"
                )
            )
        )
        == "fail"
    )
    assert (
        chrome_gpt_mod._connect_error_kind(
            AdapterAmbiguity("Not on /c/ conversation: https://chatgpt.com/auth/login")
        )
        == "fail"
    )


def test_created_target_probe_failure_never_falls_back_to_other_tab(monkeypatch):
    import cli_dispatcher.chrome_setup as setup
    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(setup, "create_tab", lambda *a: {"id": "chosen"})
    monkeypatch.setattr(provider, "_raw_target", lambda tid: (_ for _ in ()).throw(OSError("CDP offline")))
    monkeypatch.setattr(provider, "connect", lambda **kw: pytest.fail("must not fall back"))
    with pytest.raises(RuntimeError, match="CDP offline"):
        provider.restore("wanted")


def test_created_target_identity_is_passed_to_actual_connect(monkeypatch):
    import cli_dispatcher.chrome_setup as setup
    provider = ChromeGptProvider()
    monkeypatch.setattr(provider, "_open_tab_targets", lambda: [])
    monkeypatch.setattr(setup, "create_tab", lambda *a: {"id": "chosen"})
    monkeypatch.setattr(provider, "_raw_target", lambda tid: {"id": tid, "url": "https://chatgpt.com/c/wanted"})
    seen = []
    def connect(**kw):
        seen.append(kw)
        return kw["pin"]
    monkeypatch.setattr(provider, "connect", connect)
    assert provider.restore("wanted") == "wanted"
    assert seen == [{"pin": "wanted", "target_id": "chosen"}]
