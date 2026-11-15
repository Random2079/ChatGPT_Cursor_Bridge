"""Post-connect GPT observation without baseline/witness chronology.

On connect/arm: every visible message ID and every visible @Cursor body hash
are marked already read. Later polls treat rows as new only when the window
still contains a known ID and unknown completed rows appear after it.

A fully unknown window (virtualization) is not proof of novelty — do not send.
Replays stay blocked by message ID and payload hash.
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
    """Mark the current DOM as already read and start watching for this pin."""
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
    """Remember currently visible IDs that are already known or follow a known floor."""
    known = set(saved.get('seen') or [])
    arm = None
    for item in saved.get('observation_arms') or []:
        if isinstance(item, dict) and item.get('armed_ids'):
            arm = item
    if arm:
        known.update(arm.get('armed_ids') or [])
    ids = []
    saw_known = False
    for row in rows:
        row_id = row.get('id')
        if not row_id:
            continue
        if row_id in known:
            saw_known = True
            ids.append(row_id)
        elif saw_known:
            # Only absorb unknowns that appear after a known row in this window.
            ids.append(row_id)
    if not ids:
        return saved
    seen = list(dict.fromkeys(list(saved.get('seen') or []) + ids))
    if seen == list(saved.get('seen') or []):
        return saved
    return dict(saved, seen=seen)


def resolve_observation_window(rows: list[dict], saved: dict, pin: str) -> dict:
    """Return new rows only when proven after a still-visible known message.

    status:
      watching_required — no arm for this pin yet
      ready — known overlap present; unknown suffix after last known ID
      idle — known tip/window, nothing new after last known
      unproven — no known ID in the window (virtualization); do not send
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

    last_known_index = None
    for index, row in enumerate(rows):
        if row.get('id') in known:
            last_known_index = index

    if last_known_index is None:
        return dict(
            status='unproven',
            rows=[],
            anchor=arm.get('tip_id'),
            floor_id=None,
            note=dict(
                code='observation_unproven',
                message=('В окне GPT нет уже известных сообщений. '
                         'Неизвестные ID после виртуализации не доказывают новизну; отправка запрещена.'),
            ),
        )

    floor_id = rows[last_known_index]['id']
    suffix = rows[last_known_index + 1:]
    if not suffix:
        return dict(status='idle', rows=[], anchor=arm.get('tip_id'), floor_id=floor_id, note=None)
    return dict(
        status='ready',
        rows=suffix,
        anchor=arm.get('tip_id'),
        floor_id=floor_id,
        note=None,
    )


def record_order_witnesses(saved: dict, pin: str, rows_after_anchor: list[dict]) -> list[dict]:
    """Deprecated no-op kept for import compatibility."""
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
