"""Unit tests for baseline vs new host-check classification."""
from __future__ import annotations

from cli_dispatcher.check_baseline import (
    build_failure_set,
    classify_failures,
    extract_failure_keys,
)


def test_extract_pytest_nodeids() -> None:
    out = "FAILED tests/a.py::test_one - AssertionError\nFAILED tests/b.py::test_two\n"
    keys = extract_failure_keys(out, "", 1)
    assert "tests/a.py::test_one" in keys
    assert "tests/b.py::test_two" in keys


def test_baseline_only_failures_pass_task_related() -> None:
    baseline = build_failure_set(
        "FAILED shared/test_x.py::test_a\nFAILED shared/test_y.py::test_b\nFAILED shared/test_z.py::test_c\n",
        "",
        1,
    )
    current = build_failure_set(
        "FAILED shared/test_x.py::test_a\nFAILED shared/test_y.py::test_b\nFAILED shared/test_z.py::test_c\n",
        "",
        1,
    )
    c = classify_failures(baseline, current)
    assert c.task_related_passed is True
    assert not c.new
    assert len(c.still_baseline) == 3


def test_new_failure_fails_task_related() -> None:
    baseline = build_failure_set("FAILED shared/test_x.py::test_a\n", "", 1)
    current = build_failure_set(
        "FAILED shared/test_x.py::test_a\nFAILED app.py::test_hint_label\n",
        "",
        1,
    )
    c = classify_failures(baseline, current)
    assert c.task_related_passed is False
    assert "app.py::test_hint_label" in c.new


def test_green_after_baseline_red_passes() -> None:
    baseline = build_failure_set("FAILED t.py::test_a\n", "", 1)
    current = build_failure_set("", "", 0)
    c = classify_failures(baseline, current)
    assert c.task_related_passed is True
    assert "t.py::test_a" in c.resolved


def test_opaque_same_fingerprint_does_not_waive() -> None:
    """Single-script asserts often share identical stderr; do not treat as baseline-only OK."""
    baseline = build_failure_set("", "AssertionError\n", 1)
    current = build_failure_set("", "AssertionError\n", 1)
    c = classify_failures(baseline, current)
    assert c.task_related_passed is False
    assert not c.new  # same opaque key, but still not waived
