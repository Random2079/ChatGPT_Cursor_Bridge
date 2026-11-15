"""Fail-closed ordering for virtualized GPT history.

Never infer chronology from UUIDs, titles, read time, or weak text match.
Unknown IDs while the anchor is absent stay blocked unless a durable
exact-ID + content-hash witness already proven after the boundary is still present.
"""
from __future__ import annotations

from cli_dispatcher.auto_transfer import addressed_command, sha


def _receipts_for_pin(saved: dict, pin: str) -> list[dict]:
    return [r for r in saved.get('observation_baselines') or []
            if isinstance(r, dict) and r.get('gpt_pin') == pin and r.get('anchor_id')]


def _witnesses_for_pin(saved: dict, pin: str) -> list[dict]:
    receipts = _receipts_for_pin(saved, pin)
    if not receipts:return []
    boundary = receipts[-1]
    out = []
    for item in saved.get('order_witnesses') or []:
        if not isinstance(item, dict):
            continue
        if item.get('gpt_pin') != pin or not item.get('id') or not item.get('sha256'):
            continue
        if item.get('after_anchor') is not True:
            continue
        if item.get('anchor_id') != boundary['anchor_id'] or item.get('receipt_id') != boundary.get('id'):
            continue
        out.append(item)
    return out


def resolve_observation_window(rows: list[dict], saved: dict, pin: str) -> dict:
    """Return a concrete observation window or a specific fail-closed status.

    status:
      baseline_required — no durable boundary for this pin
      ready — anchor visible; candidates are strictly after it
      witness_ready — anchor absent, but a matching post-boundary witness proves a floor
      ordering_unproven — anchor absent and unknowns present without proof
      idle_offscreen — anchor absent, no unknown IDs (already covered by seen/skipped)
    """
    receipts = _receipts_for_pin(saved, pin)
    if not receipts:
        return dict(status='baseline_required', rows=[], anchor=None, floor_id=None, note=None)
    receipt = receipts[-1]
    anchor = receipt['anchor_id']
    ids = [r['id'] for r in rows]
    seen = set(saved.get('seen') or [])
    skipped = set()
    for item in receipts:
        for mid in item.get('skipped_ids') or []:
            skipped.add(mid)
        skipped.add(item['anchor_id'])
    known = seen | skipped

    if anchor in ids:
        return dict(status='ready', rows=rows[ids.index(anchor) + 1:],
                    anchor=anchor, floor_id=anchor, note=None)

    # Anchor missing: never treat every unknown ID as newer (history may reappear).
    unknowns = [r for r in rows if r['id'] not in known]
    witnesses = _witnesses_for_pin(saved, pin)
    by_id = {r['id']: r for r in rows}
    matched = []
    for witness in witnesses:
        row = by_id.get(witness['id'])
        if row is None:
            continue
        # Older receipts only recorded assistant turns.
        if (row.get('role') != witness.get('role', 'assistant') or row.get('non_text')
                or row.get('complete') is not True or sha(row.get('text') or '') != witness['sha256']):
            continue
        matched.append((ids.index(witness['id']), witness['id']))
    if matched:
        matched.sort()
        floor_index, floor_id = matched[0]
        return dict(
            status='witness_ready',
            rows=rows[floor_index:],
            anchor=anchor,
            floor_id=floor_id,
            note=dict(
                code='anchor_offscreen_witness',
                message_id=floor_id,
                message=('Граница временно не видна; порядок доказан сохранённым '
                         'witness после границы. Старые задания не переигрываются.'),
            ),
        )

    if unknowns:
        return dict(
            status='ordering_unproven',
            rows=[],
            anchor=anchor,
            floor_id=None,
            note=dict(
                code='ordering_unproven',
                message_id=unknowns[0]['id'],
                message=('Граница не видна, а в DOM есть ID вне сохранённых seen/skipped. '
                         'Без exact witness после границы порядок недоказуем; '
                         'исторические сообщения могут вернуться. Отправка запрещена.'),
            ),
        )

    return dict(
        status='idle_offscreen',
        rows=[],
        anchor=anchor,
        floor_id=None,
        note=dict(
            code='anchor_offscreen',
            message_id=anchor,
            message=('Старая граница сейчас не в загруженном куске GPT. '
                     'Уже сохранённые задания не повторяю.'),
        ),
    )


def record_order_witnesses(saved: dict, pin: str, rows_after_anchor: list[dict]) -> list[dict]:
    """Append durable exact-ID/hash witnesses for rows already proven after the boundary."""
    receipts = _receipts_for_pin(saved, pin)
    if not receipts:return list(saved.get('order_witnesses') or [])
    boundary = receipts[-1]
    existing = {(w.get('gpt_pin'),w.get('anchor_id'),w.get('receipt_id'),w.get('id'), w.get('sha256')) for w in saved.get('order_witnesses') or []
                if isinstance(w, dict)}
    witnesses = list(saved.get('order_witnesses') or [])
    for row in rows_after_anchor:
        if row.get('role') not in ('user', 'assistant') or row.get('non_text') or row.get('complete') is not True or not row.get('text'):
            continue
        digest = sha(row.get('text') or '')
        key = (pin,boundary['anchor_id'],boundary.get('id'),row['id'],digest)
        if key in existing:
            continue
        witnesses.append(dict(id=row['id'], role=row['role'], sha256=digest, gpt_pin=pin, after_anchor=True,
                              anchor_id=boundary['anchor_id'],receipt_id=boundary.get('id')))
        existing.add(key)
    return witnesses


def candidate_commands(window_rows: list[dict], saved: dict) -> list[dict]:
    """Strict completed first-line @Cursor rows not already seen/ignored/used."""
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
