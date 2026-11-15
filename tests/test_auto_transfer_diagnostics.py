"""Offline diagnostics. No CDP page, model, send, or file mutation."""
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from bridge.send_journal import set_journal_path
from cli_dispatcher.auto_transfer_diagnostics import collect_auto_transfer_report, disk_build
from cli_dispatcher.desktop_service import DesktopApi, DesktopService

SECRET_TASK = "ПОЛНЫЙ ТЕКСТ ЗАДАНИЯ bearer sk-supersecretvalue НЕЛЬЗЯ ПОКАЗЫВАТЬ"
WHEN = datetime(2026, 11, 15, 21, 21, tzinfo=ZoneInfo("Asia/Yekaterinburg"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def write_case(tmp_path, *, ordering="ready"):
    root = tmp_path / "repo"
    (root / "desktop_ui" / "dist").mkdir(parents=True)
    (root / "desktop_ui" / "dist" / "index.html").write_text(
        '<script src="./assets/index-TESTBUILD1.js"></script>', encoding="utf-8")
    data = tmp_path / "data"
    cdp = data / "auto_transfer_cdp"
    cdp.mkdir(parents=True)
    (cdp / "cursor_transport.json").write_text(json.dumps({"mode": "acp"}), encoding="utf-8")
    (cdp / "state.json").write_text(json.dumps({
        "state": "stopped",
        "closure_outcome": "abandoned",
        "operation_id": "lane-old",
        "observation_baselines": [{"gpt_pin": "pinpinpin", "anchor_id": "anchor-1", "id": "receipt-1"}],
        "history": [{"text": SECRET_TASK}],
    }), encoding="utf-8")
    (data / "auto_transfer_chats.json").write_text(json.dumps({
        "selection": {"gpt_pin": "pinpinpin", "gpt_target_id": "target-1"},
    }), encoding="utf-8")
    journal = tmp_path / "journal.sqlite3"
    db = sqlite3.connect(journal)
    db.execute(
        "CREATE TABLE send_operations (operation_id TEXT, phase TEXT, result TEXT, "
        "exception_text TEXT, manual_outcome TEXT, updated_at REAL, send_payload TEXT)"
    )
    payload = SECRET_TASK if ordering == "blocked" else "обычный текст тоже не показывать"
    result = "uncertain" if ordering == "blocked" else "ok"
    phase = "inflight" if ordering == "blocked" else "resolved"
    db.execute(
        "INSERT INTO send_operations VALUES (?,?,?,?,?,?,?)",
        ("op-1", phase, result, "stop reason only", "abandoned" if ordering == "blocked" else None, 10, payload),
    )
    db.commit()
    db.close()
    return root, data, journal


def targets():
    return [SimpleNamespace(target_id="target-1", url="https://chatgpt.com/c/pinpinpin", title="Main GPT")]


def report(tmp_path, ordering="ready", memory=None):
    root, data, journal = write_case(tmp_path, ordering=ordering)
    if memory is None and ordering == "ready":
        memory = {"ordering_status": "ready", "anchor": "anchor-1", "error": ""}
    if memory is None:
        memory = {}
    before = {path: digest(path) for path in (
        data / "auto_transfer_cdp" / "state.json",
        data / "auto_transfer_chats.json",
        journal,
    )}
    text = collect_auto_transfer_report(
        data, journal, ui_build="https://app/assets/index-TESTBUILD1.js", transport="acp",
        memory=memory, list_targets=targets, agent_present=lambda: True,
        dist_root=root, now=WHEN,
    )
    after = {path: digest(path) for path in before}
    assert after == before
    return text


def test_ready_report_hides_task_text_and_keeps_files(tmp_path):
    text = report(tmp_path)
    assert "Время: 2026-11-15 21:21:00 +0500" in text
    assert "Сборка окна: index-TESTBUILD1.js" in text
    assert "Сборки совпадают: да" in text
    assert "CDP: доступен, вкладок 1" in text
    assert "Состояние pin: совпадает с открытой вкладкой" in text
    assert "Установлена: да" in text
    assert "Anchor: виден (anchor-1)" in text
    assert "Порядок новых сообщений: доказан" in text
    assert "CLI: найден, процесс не запускался" in text
    assert "Текст задания: не включён" in text
    assert "Итог: READY" in text
    assert "Отправка не включена" in text
    assert SECRET_TASK not in text
    assert "обычный текст тоже не показывать" not in text
    assert "sk-" not in text


def test_uncertain_journal_blocks_without_leaking_payload(tmp_path):
    text = report(tmp_path, ordering="blocked", memory={"ordering_status": "ready", "anchor": "anchor-1"})
    assert "Итог: BLOCKED" in text
    assert "op-1 inflight/uncertain" in text
    assert "uncertain: да" in text
    assert "abandoned: да" in text
    assert "Не отправляйте эту операцию снова" in text
    assert SECRET_TASK not in text
    assert "sk-" not in text
    assert text.count("Действие:") == 1


def test_missing_anchor_visibility_is_explicit(tmp_path):
    text = report(tmp_path, memory={"ordering_status": "ordering_unproven", "anchor": "anchor-1",
                                    "error": "Граница не видна"})
    assert "Anchor: не виден (anchor-1)" in text
    assert "Порядок новых сообщений: не доказан" in text
    assert "Итог: BLOCKED" in text
    assert "Прокрутите историю" in text
    assert SECRET_TASK not in text


def test_service_button_uses_memory_and_does_not_call_provider(tmp_path, monkeypatch):
    set_journal_path(tmp_path / "missing-journal.sqlite3")
    service = DesktopService(tmp_path / "state", [], lambda *_: pytest.fail("provider"), "", is_fixture=True)
    monkeypatch.setattr(service, "_diagnostic_targets", targets)
    monkeypatch.setattr(service, "_diagnostic_agent", lambda: True)
    try:
        (service.data_dir / "auto_transfer_cdp").mkdir(parents=True)
        (service.data_dir / "auto_transfer_cdp" / "cursor_transport.json").write_text(
            json.dumps({"mode": "acp"}), encoding="utf-8")
        (service.data_dir / "auto_transfer_chats.json").write_text(json.dumps({
            "selection": {"gpt_pin": "pinpinpin", "gpt_target_id": "target-1"},
        }), encoding="utf-8")
        state = service.data_dir / "auto_transfer_cdp" / "state.json"
        state.write_text(json.dumps({
            "state": "idle",
            "observation_baselines": [{"gpt_pin": "pinpinpin", "anchor_id": "anchor-1", "id": "r"}],
            "history": [{"text": SECRET_TASK}],
        }), encoding="utf-8")
        before = digest(state)
        service.auto_transfer_binding = {"confirmed_gpt_pin": "pinpinpin", "opened_gpt_target_id": "target-1"}
        service.acp_pair = SimpleNamespace(ordering_status="witness_ready", anchor="anchor-1", error="", close=lambda: None)
        result = DesktopApi(service).copy_auto_transfer_diagnostics(disk_build(Path(__file__).resolve().parents[1]))
        assert result["ok"], result
        text = result["data"]["text"]
        assert "Итог: READY" in text
        assert "Текст задания: не включён" in text
        assert "witness" in text
        assert SECRET_TASK not in text
        assert digest(state) == before
        assert not (tmp_path / "missing-journal.sqlite3").exists()
    finally:
        service.close()
        set_journal_path(None)
