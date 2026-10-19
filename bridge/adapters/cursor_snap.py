"""Interpret Cursor CDP read snapshots (offline-testable, no CDP)."""

from __future__ import annotations

from bridge.markers import SEND_MARKER, STOP_MARKER


def classify_busy_timeout(
    *,
    still_busy: bool,
    response_len: int,
    initial_len: int,
    last_progress_age_s: float,
    last_text: str,
    progress_observed: bool,
) -> str:
    """Truthful busy timeout label — not proof of hang."""
    if not still_busy:
        return "timeout_before_idle"
    marked = SEND_MARKER in last_text or STOP_MARKER in last_text
    stable = response_len > 0 and last_progress_age_s >= 8
    if marked and stable:
        return "busy_stable_marked_response_ui_still_busy"
    if progress_observed and last_progress_age_s < 8:
        return "busy_with_response_progress"
    if last_progress_age_s >= 8:
        return "busy_no_observed_progress_suspected_stall"
    return "busy_ui_stop_visible"


def snap_busy_from_visible_stops(snap: dict) -> bool:
    return int(snap.get("visibleStopCount") or 0) > 0 or bool(snap.get("streaming"))
