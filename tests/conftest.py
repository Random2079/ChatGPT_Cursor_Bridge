"""Keep every offline test journal separate from the installation journal."""
from __future__ import annotations

import sys
from pathlib import Path

# Sibling helpers (chatgpt_phased_fake_cdp, test_send_journal) stay importable
# after tests/ became a package so it wins over site-packages/tests.
_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

import pytest

from bridge.send_journal import set_journal_path

# These modules drive a fake CDP adapter. They are not product send paths.
# The host gate stays on; the stand-in only marks the same permit those tests
# already assumed while they inspect DOM phases. Product tests do not use it.
_FAKE_CDP_TRANSPORT = {
    "test_cdp_background",
    "test_cdp_promise_collected",
    "test_chatgpt_pin",
    "test_chatgpt_send_dom_integration",
    "test_chatgpt_send_phases",
    "test_cli_dispatcher_chrome_virtualized",
    "test_composer_multiline_exact",
    "test_draft_guards_prep_start",
}


@pytest.fixture(autouse=True)
def _fake_cdp_transport_opens_submit(request, monkeypatch):
    if request.module.__name__.rsplit(".", 1)[-1] not in _FAKE_CDP_TRANSPORT:
        return
    from bridge import host_send_gate

    def allow(payload):
        host_send_gate._opened.set(str(payload))

    monkeypatch.setattr(host_send_gate, "assert_granted_submit", allow)


@pytest.fixture(autouse=True)
def isolated_send_journal(tmp_path, monkeypatch):
    path = tmp_path / "send_journal.sqlite3"
    monkeypatch.delenv("BRIDGE_SEND_JOURNAL_PATH", raising=False)
    set_journal_path(path)
    # Mock journals are isolated per test too; production still uses work/mock-sessions.
    monkeypatch.setattr("bridge.mock_journal.default_journal_path", lambda: tmp_path / "work" / "live.sqlite3")
    try:
        yield path
    finally:
        set_journal_path(None)
