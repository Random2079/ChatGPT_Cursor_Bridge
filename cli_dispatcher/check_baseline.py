"""Baseline vs task-related host-check failures for project_loop.

Pre-existing (baseline) failures are reported but must not alone block ``complete``.
New failures introduced after Cursor edits are task-related.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Iterable

# pytest: "FAILED tests/foo.py::test_bar" or "ERROR tests/foo.py::test_bar"
_PYTEST_NODE = re.compile(
    r"^(?:FAILED|ERROR)\s+(\S+::\S+)",
    re.MULTILINE,
)
# unittest-ish / generic "FAIL: name" lines
_GENERIC_FAIL = re.compile(
    r"^(?:FAIL(?:ED)?|ERROR):\s+(\S.+)$",
    re.MULTILINE | re.IGNORECASE,
)


@dataclass(frozen=True)
class FailureSet:
    keys: frozenset[str] = field(default_factory=frozenset)
    exit_code: int = 0
    fingerprint: str = ""

    @property
    def empty(self) -> bool:
        return not self.keys and self.exit_code == 0


@dataclass(frozen=True)
class FailureClassification:
    baseline: frozenset[str]
    current: frozenset[str]
    new: frozenset[str]
    resolved: frozenset[str]
    still_baseline: frozenset[str]
    task_related_passed: bool
    summary: str


def extract_failure_keys(stdout: str, stderr: str, exit_code: int) -> frozenset[str]:
    """Extract stable failure identities from check output."""
    blob = f"{stdout or ''}\n{stderr or ''}"
    keys: set[str] = set()
    for match in _PYTEST_NODE.finditer(blob):
        keys.add(match.group(1).strip())
    if not keys:
        for match in _GENERIC_FAIL.finditer(blob):
            keys.add(match.group(1).strip()[:200])
    if exit_code != 0 and not keys:
        # Opaque non-pytest command: one synthetic key from output fingerprint.
        digest = hashlib.sha256(blob.encode("utf-8", errors="replace")).hexdigest()[:12]
        keys.add(f"exit:{exit_code}:{digest}")
    return frozenset(keys)


def build_failure_set(stdout: str, stderr: str, exit_code: int) -> FailureSet:
    keys = extract_failure_keys(stdout, stderr, exit_code)
    fp_src = f"{exit_code}|{'|'.join(sorted(keys))}"
    fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:16]
    return FailureSet(keys=keys, exit_code=int(exit_code), fingerprint=fingerprint)


def _all_opaque(keys: Iterable[str]) -> bool:
    items = list(keys)
    return bool(items) and all(str(k).startswith("exit:") for k in items)


def classify_failures(baseline: FailureSet | Iterable[str] | None, current: FailureSet) -> FailureClassification:
    if isinstance(baseline, FailureSet):
        base_keys = set(baseline.keys)
    elif baseline is None:
        base_keys = set()
    else:
        base_keys = set(baseline)
    cur_keys = set(current.keys)
    new = frozenset(cur_keys - base_keys)
    resolved = frozenset(base_keys - cur_keys)
    still = frozenset(base_keys & cur_keys)
    # Structured failures (pytest nodeids): baseline-only red is OK.
    # Opaque exit fingerprints cannot tell pending vs wrong-result apart → require green.
    if current.exit_code == 0:
        task_ok = True
    elif _all_opaque(cur_keys) and (not base_keys or _all_opaque(base_keys)):
        task_ok = False
    else:
        task_ok = not new

    parts = [
        f"baseline={len(base_keys)}",
        f"current={len(cur_keys)}",
        f"new={len(new)}",
        f"resolved={len(resolved)}",
        f"task_related_passed={'yes' if task_ok else 'no'}",
    ]
    if new:
        parts.append("new_failures=" + ", ".join(sorted(new)[:12]))
    if still:
        parts.append("baseline_still_failing=" + ", ".join(sorted(still)[:12]))
    return FailureClassification(
        baseline=frozenset(base_keys),
        current=frozenset(cur_keys),
        new=new,
        resolved=resolved,
        still_baseline=still,
        task_related_passed=task_ok,
        summary="; ".join(parts),
    )


def format_failure_report(classification: FailureClassification) -> str:
    lines = [
        classification.summary,
        "### New (task-related) failures",
    ]
    if classification.new:
        lines.extend(f"- {k}" for k in sorted(classification.new))
    else:
        lines.append("- (none)")
    lines.append("### Pre-existing (baseline) failures still present")
    if classification.still_baseline:
        lines.extend(f"- {k}" for k in sorted(classification.still_baseline))
    else:
        lines.append("- (none)")
    lines.append("### Baseline failures resolved by this change")
    if classification.resolved:
        lines.extend(f"- {k}" for k in sorted(classification.resolved))
    else:
        lines.append("- (none)")
    return "\n".join(lines)
