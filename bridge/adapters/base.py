"""Agent window adapter contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum, auto


class AgentRole(Enum):
    CHATGPT = auto()
    CURSOR = auto()
    MOCK_A = auto()
    MOCK_B = auto()


@dataclass
class WindowRef:
    title: str
    handle: int | None = None
    role: AgentRole | None = None


class AgentAdapter(ABC):
    """Talk to one chat surface (real or mock)."""

    role: AgentRole
    name: str

    @abstractmethod
    def focus(self) -> None:
        ...

    @abstractmethod
    def is_generating(self) -> bool:
        """True if a reply is still streaming. Prefer pause over guessing."""
        ...

    @abstractmethod
    def copy_last_response(self) -> str:
        """
        Copy last completed assistant reply into clipboard and return it.
        Must raise AdapterAmbiguity if Copy / completion cannot be confirmed.
        """
        ...

    @abstractmethod
    def paste_and_send(self, text: str) -> None:
        ...

    @abstractmethod
    def describe(self) -> str:
        ...


class AdapterAmbiguity(RuntimeError):
    """UI state unclear — bridge must stop, not guess."""


class AdapterSendUncertain(AdapterAmbiguity):
    """
    Paste/send may have already fired in the page, but CDP did not confirm.
    Must pause — never auto-retry (duplicate risk).
    """
