from .base import AdapterAmbiguity, AgentAdapter, AgentRole, WindowRef
from .cdp_chatgpt import ChatGPTCdpAdapter
from .cdp_cursor import CursorCdpAdapter
from .mock import MockAgentAdapter, MockChatWindow
from .simple_mock import SimpleMockAgent, demo_pair_limit3

__all__ = [
    "AdapterAmbiguity",
    "AgentAdapter",
    "AgentRole",
    "WindowRef",
    "ChatGPTCdpAdapter",
    "CursorCdpAdapter",
    "MockAgentAdapter",
    "MockChatWindow",
    "SimpleMockAgent",
    "demo_pair_limit3",
]
