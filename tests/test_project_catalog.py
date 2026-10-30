"""Offline tests for project catalog scan + persistence."""

from __future__ import annotations

from pathlib import Path

from cli_dispatcher.project_catalog import ProjectCatalog, looks_like_project, scan_projects
from cli_dispatcher.project_stages import build_stage_rows


def test_scan_projects_finds_marked_folders(tmp_path: Path):
    root = tmp_path / "DS"
    root.mkdir()
    a = root / "Alpha"
    a.mkdir()
    (a / ".git").mkdir()
    b = root / "Beta"
    b.mkdir()
    (b / "package.json").write_text("{}", encoding="utf-8")
    noise = root / "node_modules"
    noise.mkdir()
    (noise / "x").mkdir()
    found = {p["name"] for p in scan_projects(root, max_depth=2)}
    assert "Alpha" in found and "Beta" in found
    assert "node_modules" not in found


def test_catalog_persists_root_selected_and_binding(tmp_path: Path):
    cat = ProjectCatalog(tmp_path / "project_catalog.json")
    root = tmp_path / "root"
    proj = root / "P1"
    proj.mkdir(parents=True)
    (proj / "MAP.md").write_text("#", encoding="utf-8")
    cat.set_root(str(root))
    items = cat.list_projects()
    assert any(Path(i["path"]).name == "P1" for i in items)
    cat.set_selected(str(proj.resolve()))
    cat.update_binding(
        str(proj),
        chrome_session_id="pin-1",
        test_cmd="python check_result.py",
        last_goal="hello",
    )
    again = ProjectCatalog(tmp_path / "project_catalog.json")
    assert again.root == str(root)
    assert Path(again.selected).resolve() == proj.resolve()
    bind = again.binding_for(str(proj))
    assert bind.chrome_session_id == "pin-1"
    assert bind.test_cmd == "python check_result.py"
    assert bind.last_goal == "hello"


def test_catalog_extra_project_outside_root(tmp_path: Path):
    cat = ProjectCatalog(tmp_path / "c.json")
    other = tmp_path / "elsewhere" / "Z"
    other.mkdir(parents=True)
    (other / ".git").mkdir()
    cat.set_root(str(tmp_path / "empty_root"))
    (tmp_path / "empty_root").mkdir()
    cat.add_extra(str(other))
    paths = [i["path"] for i in cat.list_projects()]
    assert str(other.resolve()) in paths


def test_looks_like_project_rejects_dot_dirs(tmp_path: Path):
    d = tmp_path / ".hidden"
    d.mkdir()
    (d / ".git").mkdir()
    assert looks_like_project(d) is False


def test_stage_rows_follow_real_phase_not_fiction():
    rows = build_stage_rows(phase="executor", state="running", executor_count=1)
    by_id = {r["id"]: r for r in rows}
    assert by_id["cursor_exec"]["status"] == "active"
    assert by_id["host_check"]["status"] == "pending"
    assert by_id["gpt_plan"]["status"] == "pending"  # no completion evidence
    evidenced = build_stage_rows(phase="executor", state="running", history=[
        {"event": "pending", "phase": "coordinator", "operation_id": "plan"},
        {"event": "finish_pending", "operation_id": "plan", "outcome": "ok"},
    ])
    assert evidenced[0]["status"] == "done"
    done = build_stage_rows(phase="complete", state="complete", reason="ok")
    assert done[-1]["status"] == "done"
    blocked = build_stage_rows(phase="needs_user", state="needs_user", error="stop")
    assert blocked[-1]["status"] == "blocked"
