"""Provider protocol for CLI-backed chat."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from cli_dispatcher.cli_events import CliEvent


OnDelta = Callable[[str], None]
OnStatus = Callable[[str], None]
OnEvent = Callable[[CliEvent], None]


@dataclass
class TurnResult:
    text: str
    session_id: str | None = None
    raw_events: list[dict] = field(default_factory=list)
    stopped: bool = False
    error: str | None = None
    model: str | None = None
    # ok | stopped | error | stalled | disconnect | uncertain
    outcome: str = "ok"
    exit_code: int | None = None
    unconfirmed_pid: int | None = None
    exit_diagnostics: dict[str, int | str] = field(default_factory=dict)


class ChatProvider(Protocol):
    name: str

    def send(
        self,
        prompt: str,
        *,
        session_id: str | None,
        on_delta: OnDelta | None = None,
        on_status: OnStatus | None = None,
        on_event: OnEvent | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> TurnResult:
        ...

    def stop(self) -> None:
        ...
