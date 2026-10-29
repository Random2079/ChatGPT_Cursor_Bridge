"""Offline: contenteditable newline round-trip vs readComposerExact (strict ===)."""

from __future__ import annotations

import json
import shutil

import pytest

from bridge.adapters.base import AdapterSendUncertain, AgentRole
from bridge.adapters.cdp_chatgpt import ChatGPTCdpAdapter
from bridge.adapters.chatgpt_send_js import (
    _COMMON_HELPERS,
    insert_js,
    normalize_composer_text,
    probe_send_js,
)
from bridge.cdp.discover import ChatTarget
from chatgpt_node_cdp import NodeCdp

PIN = "PINNED-ID-111"

RU_MULTILINE = (
    "Проверка многострочного текста\n"
    "Вторая строка с кириллицей\n"
    "\n"
    "Пустая строка выше и хвост: конец."
)


@pytest.fixture
def node_adapter(monkeypatch):
    if not shutil.which("node"):
        pytest.skip("Node required for offline DOM execution")
    clients = []

    def make(options=None):
        cdp = NodeCdp(options)
        clients.append(cdp)
        ad = ChatGPTCdpAdapter.__new__(ChatGPTCdpAdapter)
        ad._cdp = cdp
        ad.pinned_conversation_id = PIN
        ad.pinned_target_id = "offline-tab"
        ad.require_conversation = True
        ad._pending_outbound = None
        ad._bootstrap_seed_allowed = True
        ad.name = "ChatGPT offline"
        ad.role = AgentRole.CHATGPT
        ad.send_button_timeout = 0.12
        ad.ack_timeout = 0.06
        ad.send_poll_interval = 0.002
        ad.target = ChatTarget(
            9222,
            "offline-tab",
            "Bridge test",
            f"https://chatgpt.com/c/{PIN}",
            "ws://unused",
            "chatgpt",
        )
        return ad, cdp

    yield make
    for c in clients:
        c.close()


def test_write_helper_present_with_br_fallback():
    assert "writeComposerExact" in _COMMON_HELPERS
    assert "readComposerExact" in _COMMON_HELPERS
    assert ".split('\\n')" in _COMMON_HELPERS
    assert "createElement('br')" in _COMMON_HELPERS


def test_chrome_like_inserttext_innertext_differs_from_payload(node_adapter):
    """DIV-per-line insertText (fixture ≈ Chrome blocks) fails strict === on \\n text."""
    _ad, cdp = node_adapter({"contenteditable": True})
    payload_js = json.dumps(RU_MULTILINE, ensure_ascii=False)
    result = cdp.evaluate(
        f"""(() => {{
      const el = document.querySelector('#prompt-textarea');
      el.focus();
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el); sel.removeAllRanges(); sel.addRange(range);
      const text = {payload_js};
      document.execCommand('insertText', false, text);
      const exact = String(el.innerText || '');
      const plain = String(el.textContent || '');
      return {{
        exact_match: exact === text,
        exact_len: exact.length,
        plain_len: plain.length,
        payload_len: text.length,
        exact_extra: exact.length - text.length,
        plain_delta: plain.length - text.length
      }};
    }})()""",
        await_promise=False,
    )
    assert result["payload_len"] == len(RU_MULTILINE)
    assert result["exact_match"] is False
    assert result["exact_extra"] > 0  # innerText grew (\n\n between block lines)
    # textContent drops structural breaks → shorter than payload (live: 1872 vs 1921).
    assert result["plain_len"] < result["payload_len"]


def test_russian_multiline_contenteditable_round_trips_exact(node_adapter):
    ad, cdp = node_adapter({"contenteditable": True})
    ad.paste_and_send(RU_MULTILINE)
    stats = cdp.stats()
    assert stats["clicks"] == 1
    assert stats["receipts"] == [RU_MULTILINE]
    assert ad._pending_outbound == RU_MULTILINE
    assert stats["inserts"] >= 1


def test_russian_multiline_textarea_still_exact(node_adapter):
    ad, cdp = node_adapter({})
    ad.paste_and_send(RU_MULTILINE)
    assert cdp.stats()["receipts"] == [RU_MULTILINE]
    assert ad._pending_outbound == RU_MULTILINE


def test_insert_rejects_when_exact_round_trip_impossible(node_adapter):
    ad, cdp = node_adapter({"contenteditable": True, "truncate": True})
    with pytest.raises(AdapterSendUncertain):
        ad.paste_and_send(RU_MULTILINE)
    assert cdp.stats()["clicks"] == 0
    assert ad._pending_outbound is None


def test_empty_and_trailing_newline_exact(node_adapter):
    ad, cdp = node_adapter({"contenteditable": True})
    payload = "одна\n\nдве\n"
    ad.paste_and_send(payload)
    assert cdp.stats()["receipts"] == [payload]


def test_normalize_composer_text_strips_crlf():
    assert normalize_composer_text("a\r\nb\rc") == "a\nb\nc"
    js = insert_js("line1\r\n\r\nline2", PIN, "tok", [])
    assert r"line1\r\n" not in js
    assert "line1\\n\\nline2" in js
    assert "line1\\n\\nline2" in probe_send_js("line1\r\n\r\nline2", PIN, "tok")


def test_ack_helper_collapses_transcript_markdown():
    assert "forAckText" in _COMMON_HELPERS
    assert ".replace(/`/g, '')" in _COMMON_HELPERS or '.replace(/`/g, "")' in _COMMON_HELPERS


def test_crlf_payload_round_trips_as_lf(node_adapter):
    ad, cdp = node_adapter({"contenteditable": True})
    payload = "Проверка\r\n\r\nхвост"
    ad.paste_and_send(payload)
    assert cdp.stats()["receipts"] == ["Проверка\n\nхвост"]
    assert ad._pending_outbound == payload
