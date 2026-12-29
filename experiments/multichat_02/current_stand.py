"""Temporary stand that drives the *current* live modules without touching Production."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.chrome_handoff.native_store import NativeStore
from cli_dispatcher.gpt_return import GptReturnQueue
from cli_dispatcher.native_channel import screen_return

PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
BIND_A = 'a' * 32
BIND_B = 'b' * 32
EXT = 'a' * 32
DOC_A = 'docA_01'
DOC_B = 'docB_01'


def write_live_channel(root: Path, *, pin: str, binding_id: str, epoch: int = 1) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    inbox = root / 'experimental-inbox.sqlite3'
    config = dict(extension_id=EXT, pin=pin, binding_id=binding_id,
                  binding_epoch=epoch, inbox=str(inbox.resolve()))
    (root / 'config.json').write_text(json.dumps(config), encoding='utf-8')
    (root / 'native-channel.json').write_text(json.dumps(dict(
        epoch=epoch, binding_id=binding_id, pin=pin, retired=[], updated_at='probe')),
        encoding='utf-8')
    NativeStore(inbox, pin, epoch_enabled=True)
    return root / 'config.json'


def hello(store: NativeStore, *, pin: str, binding_id: str, document_id: str, epoch: int = 1):
    channel = dict(strict=True, epoch=epoch, binding_id=binding_id, pin=pin, retired=[])
    return store.receive(
        dict(kind='hello', chat_id=pin, document_id=document_id),
        binding_id=binding_id,
        current_binding=lambda: (pin, binding_id, channel),
    )


def enqueue_return(queue: GptReturnQueue, *, chat_id: str, binding: str, epoch: int,
                   task_id: str, text: str):
    return queue.record_completed_answer(
        project_id='probe', chat_id=chat_id, task_id=task_id, alias='ProbeAgent',
        gpt_binding=binding, text=text, binding_epoch=epoch)


def recover_decision(item: dict, current: dict) -> dict:
    """Same screen_return gate used by Production _recover_saved_returns."""
    return screen_return(item, current)
