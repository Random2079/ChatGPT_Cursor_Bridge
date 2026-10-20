"""Pure guards for ChatGPT conversation pin, draft, and reply correlation."""

from __future__ import annotations

import re

_CONV_RE = re.compile(r"/c/([a-zA-Z0-9_-]+)", re.IGNORECASE)


def extract_conversation_id(url: str) -> str | None:
    """Return /c/<id> from a ChatGPT URL, or None."""
    if not url:
        return None
    m = _CONV_RE.search(url)
    return m.group(1) if m else None


def normalize_turn(text: str) -> str:
    return " ".join((text or "").split()).strip()


def extract_composer_draft(page_state: dict) -> str:
    """Nonempty ChatGPT composer text from CDP page state (draft or legacy composerDraft)."""
    return normalize_turn(
        str(page_state.get("draft") or page_state.get("composerDraft") or "")
    )


def drafts_conflict(draft: str, outbound: str) -> bool:
    """True if composer has user text that is not the outbound we are about to send."""
    d = normalize_turn(draft)
    if not d:
        return False
    return d != normalize_turn(outbound)


def correlate_assistant_to_outbound(
    user_turns: list[str],
    assistant_turns: list[str],
    pending_outbound: str,
) -> str | None:
    """
    Find assistant reply that follows the user turn matching pending_outbound.

    Assumes chronological pairing: users[i] → assistants[i].
    Returns None if no matching user turn or no assistant after it.
    """
    want = normalize_turn(pending_outbound)
    if not want:
        return None
    match_idx: int | None = None
    for i, u in enumerate(user_turns):
        if normalize_turn(u) == want:
            match_idx = i
    if match_idx is None:
        return None
    if match_idx >= len(assistant_turns):
        return None
    reply = (assistant_turns[match_idx] or "").strip()
    return reply or None


def pin_mismatch_message(*, pinned: str, current: str | None, href: str) -> str:
    return (
        f"ChatGPT conversation mismatch — pinned={pinned!r} current={current!r} "
        f"href={href!r} — refuse (Bridge-only chat required)"
    )
