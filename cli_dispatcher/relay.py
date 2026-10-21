"""Codex ↔ Cursor relay test mode — hard-capped hops, no infinite loops."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from cli_dispatcher.providers.base import ChatProvider, OnDelta, OnEvent, OnStatus, TurnResult

RELAY_HISTORY_KEY = "Relay"
MAX_RELAYS = 2
PROVIDERS = ("Codex", "Cursor")


def other_provider(name: str) -> str:
    if name == "Codex":
        return "Cursor"
    if name == "Cursor":
        return "Codex"
    raise ValueError(f"unknown provider: {name}")


def format_relay_prompt(*, from_provider: str, to_provider: str, text: str) -> str:
    return (
        f"[Relay test · {from_provider} → {to_provider}]\n"
        f"Previous reply:\n"
        f"{text.strip()}\n\n"
        f"Reply briefly in plain text to continue this exchange test. "
        f"Do not call tools. Do not ask for permissions."
    )


@dataclass
class RelayTurn:
    index: int  # 0 = starter user prompt; 1..N = relays
    provider: str
    prompt: str
    result: TurnResult
    is_relay: bool


@dataclass
class RelayRunResult:
    starter: str
    turns: list[RelayTurn] = field(default_factory=list)
    relays_done: int = 0
    stopped: bool = False
    error: str | None = None
    sessions: dict[str, str | None] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.stopped


OnTurnStart = Callable[[int, str, str, bool], None]  # index, provider, prompt, is_relay


def run_relay(
    providers: dict[str, ChatProvider],
    *,
    starter: str,
    user_prompt: str,
    sessions: dict[str, str | None] | None = None,
    max_relays: int = MAX_RELAYS,
    on_turn_start: OnTurnStart | None = None,
    on_delta: OnDelta | None = None,
    on_status: OnStatus | None = None,
    on_event: OnEvent | None = None,
    should_stop: Callable[[], bool] | None = None,
    active_provider_out: list[str] | None = None,
) -> RelayRunResult:
    """Run starter turn + up to ``max_relays`` cross-provider forwards.

    Total agent calls ≤ 1 + max_relays. Never loops forever.
    """
    if starter not in PROVIDERS:
        return RelayRunResult(
            starter=starter,
            error=f"Invalid starter '{starter}'. Use Codex or Cursor.",
        )
    if max_relays < 0:
        return RelayRunResult(starter=starter, error="max_relays must be >= 0")
    if max_relays > MAX_RELAYS:
        return RelayRunResult(
            starter=starter,
            error=f"max_relays={max_relays} exceeds hard cap {MAX_RELAYS}",
        )
    prompt = (user_prompt or "").strip()
    if not prompt:
        return RelayRunResult(starter=starter, error="Empty prompt")

    for name in PROVIDERS:
        if name not in providers:
            return RelayRunResult(
                starter=starter,
                error=f"Provider '{name}' is not configured",
            )

    sess = {
        "Codex": (sessions or {}).get("Codex"),
        "Cursor": (sessions or {}).get("Cursor"),
    }
    out = RelayRunResult(starter=starter, sessions=sess)
    current_provider = starter
    current_prompt = prompt
    is_relay = False

    # Hard bound: starter + max_relays forwards (no while-True).
    for turn_index in range(1 + max_relays):
        if should_stop and should_stop():
            out.stopped = True
            out.error = "Stopped by user"
            break

        if active_provider_out is not None:
            active_provider_out.clear()
            active_provider_out.append(current_provider)

        if on_turn_start:
            on_turn_start(turn_index, current_provider, current_prompt, is_relay)
        if on_status:
            kind = "relay" if is_relay else "start"
            on_status(
                f"{kind} {turn_index}/{max_relays if is_relay else 0} → {current_provider}"
            )

        provider = providers[current_provider]
        result = provider.send(
            current_prompt,
            session_id=sess.get(current_provider),
            on_delta=on_delta,
            on_status=on_status,
            on_event=on_event,
            should_stop=should_stop,
        )
        if result.session_id:
            sess[current_provider] = result.session_id
            out.sessions[current_provider] = result.session_id

        turn = RelayTurn(
            index=turn_index,
            provider=current_provider,
            prompt=current_prompt,
            result=result,
            is_relay=is_relay,
        )
        out.turns.append(turn)
        if is_relay:
            out.relays_done += 1

        if result.stopped or (should_stop and should_stop()):
            out.stopped = True
            out.error = "Stopped by user"
            break

        text = (result.text or "").strip()
        if result.error and not text:
            out.error = f"{current_provider} error: {result.error}"
            break
        if not text:
            out.error = f"{current_provider} returned empty reply — relay aborted"
            break

        # Last planned turn: do not schedule another forward.
        if turn_index >= max_relays:
            break

        nxt = other_provider(current_provider)
        current_prompt = format_relay_prompt(
            from_provider=current_provider,
            to_provider=nxt,
            text=text,
        )
        current_provider = nxt
        is_relay = True

    if active_provider_out is not None:
        active_provider_out.clear()

    return out
