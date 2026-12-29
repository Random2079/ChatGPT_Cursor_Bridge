"""Shared isolated generation holder for GPT channel registry tests."""
from __future__ import annotations

from pathlib import Path

from cli_dispatcher.gpt_channels import GptChannelRegistry
from cli_dispatcher.native_channel import (
    ChannelLease,
    clear_bridge_generation,
    publish_bridge_generation,
)


class GenerationHolder:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.lease = ChannelLease(self.root).acquire()
        self.generation = publish_bridge_generation(self.root)

    def close(self) -> None:
        clear_bridge_generation(self.root)
        self.lease.release()


def open_registry(root: Path) -> tuple[GenerationHolder, GptChannelRegistry]:
    holder = GenerationHolder(root)
    return holder, GptChannelRegistry(Path(root) / 'gpt-channels.json')
