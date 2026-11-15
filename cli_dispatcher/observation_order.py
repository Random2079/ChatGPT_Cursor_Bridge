"""Post-connect tip tracking for GPT history.

On connect/arm: every visible message ID and every visible @Cursor body hash
are marked already seen. Later polls treat only a contiguous unknown suffix at
the tip as new. Scroll-loaded older IDs above a known tip are absorbed into
seen and never launched. Replays stay blocked by message ID and payload hash.
"""
from __future__ import annotations

import time
import uuid

from cli_dispatcher.auto_transfer import addressed_command, sha


def _arm_for_pin(saved: dict, pin: str) -> dict | None:
    arms = [a for a in saved.get('observation_arms') or []
            if isinstance(a, dict) and a.get('gpt_pin') == pin and a.get('id')]
    return arms[-1] if arms else None


def _cursor_hashes(rows: list[dict]) -> list[str]:
    ignored = []
    for row in rows:
        if row.get('role') != 'assistant' or row.get('non_text'):
            continue
        try:
            body = addressed_command(row.get('text') or '')
        except ValueError:
            body = None
        if body is not None:
            ignored.append(sha(body))
    return ignored


def arm_observation(rows: list[dict], saved: dict, pin: str) -> dict:
    """Mark the current DOM as already read and start tip watching for this pin."""
    ids = [row['id'] for row in rows]
    ignored = _cursor_hashes(rows)
    receipt = dict(
        id=uuid.uuid4().hex,
        gpt_pin=pin,
        tip_id=ids[-1] if ids else None,
        armed_ids=list(ids),
        ignored_payloads=list(ignored),
        at=time.time(),
    )
    data = dict(saved)
    data['seen'] = list(dict.fromkeys(list(data.get('seen') or []) + ids))
    data['baseline_ignored_payloads'] = list(dict.fromkeys(
        list(data.get('baseline_ignored_payloads') or []) + ignored))
    arms = [a for a in data.get('observation_arms') or [] if isinstance(a, dict)]
    arms.append(receipt)
    data['observation_arms'] = arms
    history = list(data.get('history') or [])
    history.append(dict(event='observation_armed', **receipt))
    data['history'] = history
    return data


def absorb_visible_ids(saved: dict, rows: list[dict]) -> dict:
    """Remember every currently visible ID so scroll-up history cannot become 'new'."""
    ids = [row['id'] for row in rows if row.get('id')]
    if not ids:
        return saved
    seen = list(dict.fromkeys(list(saved.get('seen') or []) + ids))
    if seen == list(saved.get('seen') or []):
        return saved
    return dict(saved, seen=seen)


def resolve_observation_window(rows: list[dict], saved: dict, pin: str) -> dict:
    """Return the tip window of messages that appeared after the last arm.

    status:
      watching_required — no arm for this pin yet (connect should arm automatically)
      ready — unknown contiguous suffix at the tip
      idle — tip is already known (no new messages)
    """
    arm = _arm_for_pin(saved, pin)
    if arm is None:
        return dict(status='watching_required', rows=[], anchor=None, floor_id=None, note=dict(
            code='watching_required',
            message='После подключения Bridge отметит видимые сообщения и будет ждать только новые.',
        ))

    known = set(saved.get('seen') or [])
    known.update(arm.get('armed_ids') or [])
    if arm.get('tip_id'):
        known.add(arm['tip_id'])

    if not rows:
        return dict(status='idle', rows=[], anchor=arm.get('tip_id'), floor_id=arm.get('tip_id'), note=None)

    tip = rows[-1]
    tip_id = tip.get('id')
    if tip_id in known:
        return dict(status='idle', rows=[], anchor=arm.get('tip_id'), floor_id=tip_id, note=None)

    # Contiguous unknown suffix at the tip only. IDs above a known row stay ignored.
    start = len(rows)
    for index in range(len(rows) - 1, -1, -1):
        row_id = rows[index].get('id')
        if row_id in known:
            break
        start = index
    suffix = rows[start:]
    return dict(
        status='ready',
        rows=suffix,
        anchor=arm.get('tip_id'),
        floor_id=suffix[0]['id'] if suffix else tip_id,
        note=None,
    )


def record_order_witnesses(saved: dict, pin: str, rows_after_anchor: list[dict]) -> list[dict]:
    """Deprecated no-op kept for import compatibility. Tip tracking does not use witnesses."""
    return list(saved.get('order_witnesses') or [])


def candidate_commands(window_rows: list[dict], saved: dict) -> list[dict]:
    """Strict completed first-line @Cursor rows not already seen/ignored/used by ID or hash."""
    ignored = set(saved.get('baseline_ignored_payloads') or []) | set(saved.get('used_payloads') or [])
    seen = set(saved.get('seen') or [])
    out = []
    for row in window_rows:
        if row['id'] in seen or row.get('role') != 'assistant' or row.get('non_text'):
            continue
        if row.get('complete') is not True:
            continue
        try:
            body = addressed_command(row.get('text') or '')
        except ValueError:
            continue
        if body is None or sha(body) in ignored:
            continue
        out.append(row)
    return out
