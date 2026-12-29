"""Isolated two-channel registry for BRIDGE.MULTICHAT.02.

This module is an experimental prototype. It is not wired into Production,
the installed extension, native host, inbox or the live return queue.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from copy import deepcopy
from pathlib import Path

from experiments.multichat_02.identity import pin_of, project_container_of


class RegistryError(ValueError):
    """Refusal with a stable experimental reason."""


def _lease() -> str:
    return secrets.token_hex(32)


def _binding() -> str:
    return secrets.token_hex(16)


class ChannelRegistry:
    """One Bridge-side registry of independently connected ChatGPT conversations."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else None
        self.global_stop = False
        self.channels: dict[str, dict] = {}
        self.pin_index: dict[str, str] = {}
        self.documents: dict[str, dict] = {}  # document_id -> ownership
        self.tasks: dict[str, dict] = {}
        self.results: dict[str, dict] = {}
        self.offers: dict[str, dict] = {}
        self.agent_busy: dict[str, str] = {}  # alias -> task_id
        self.agent_queue: list[str] = []
        if self.path and self.path.is_file():
            self._load()

    def connect(self, url: str, *, tab_id: int, document_id: str) -> dict:
        pin = pin_of(url)
        if not pin:
            raise RegistryError('conversation_unidentified')
        existing_id = self.pin_index.get(pin)
        if existing_id:
            channel = self.channels[existing_id]
            self._claim_document(channel, url, tab_id, document_id, renew_lease=True)
            self._save()
            return deepcopy(channel)
        channel_id = _binding()
        channel = dict(
            channel_id=channel_id,
            pin=pin,
            project_container=project_container_of(url),
            epoch=1,
            auto_send=False,
            auto_return=False,
            stopped=False,
            state='connected',
            delivery_state='idle',
            document=None,
            created_at=time.time(),
        )
        self.channels[channel_id] = channel
        self.pin_index[pin] = channel_id
        self._claim_document(channel, url, tab_id, document_id, renew_lease=True)
        self._save()
        return deepcopy(channel)

    def disconnect_document(self, document_id: str) -> None:
        owner = self.documents.pop(document_id, None)
        if not owner:
            return
        channel = self.channels.get(owner['channel_id'])
        if channel and channel.get('document') and channel['document']['document_id'] == document_id:
            channel['document'] = None
            channel['state'] = 'waiting_document'
            channel['delivery_state'] = 'waiting'
        self._save()

    def reload_document(self, *, old_document_id: str, new_document_id: str,
                        tab_id: int, url: str) -> dict:
        pin = pin_of(url)
        if not pin:
            raise RegistryError('conversation_unidentified')
        channel_id = self.pin_index.get(pin)
        if not channel_id:
            raise RegistryError('channel_missing')
        self.disconnect_document(old_document_id)
        channel = self.channels[channel_id]
        channel['epoch'] += 1
        self._claim_document(channel, url, tab_id, new_document_id, renew_lease=True)
        self._save()
        return deepcopy(channel)

    def spa_navigate(self, *, document_id: str, tab_id: int, new_url: str) -> dict:
        owner = self.documents.get(document_id)
        new_pin = pin_of(new_url)
        if owner:
            old = self.channels[owner['channel_id']]
            if new_pin != old['pin']:
                self.disconnect_document(document_id)
        return dict(previous=deepcopy(owner) if owner else None, new_pin=new_pin,
                    tab_id=tab_id, document_id=document_id)

    def accept_task(self, *, channel_id: str, document_id: str, lease: str,
                    response_id: str, text: str, alias: str) -> dict:
        channel = self._require_channel(channel_id)
        if self.global_stop or channel['stopped']:
            raise RegistryError('stopped')
        self._assert_live_source(channel, document_id, lease)
        if not channel['auto_send']:
            raise RegistryError('auto_send_off')
        origin = dict(
            channel_id=channel_id,
            pin=channel['pin'],
            binding_epoch=channel['epoch'],
            document_id=document_id,
            lease_sha256=hashlib.sha256(lease.encode()).hexdigest(),
            response_id=response_id,
            project_container=channel.get('project_container'),
        )
        task_id = secrets.token_hex(8)
        task = dict(task_id=task_id, origin=origin, text=text, alias=alias,
                    digest=hashlib.sha256(text.encode()).hexdigest(),
                    state='queued')
        self.tasks[task_id] = task
        self.agent_queue.append(task_id)
        self._pump_agent()
        self._save()
        return deepcopy(task)

    def complete_task(self, task_id: str, answer: str) -> dict:
        task = self.tasks[task_id]
        origin = deepcopy(task['origin'])
        result = dict(
            task_id=task_id,
            origin=origin,
            text=answer,
            digest=hashlib.sha256(answer.encode()).hexdigest(),
            state='ready',
        )
        self.results[task_id] = result
        task['state'] = 'answered'
        if self.agent_busy.get(task['alias']) == task_id:
            del self.agent_busy[task['alias']]
        self._pump_agent()
        channel = self.channels[origin['channel_id']]
        channel['delivery_state'] = 'ready' if channel.get('document') else 'waiting'
        self._save()
        return deepcopy(result)

    def poll(self, *, channel_id: str, document_id: str, lease: str) -> dict | None:
        channel = self._require_channel(channel_id)
        self._assert_live_source(channel, document_id, lease)
        if self.global_stop or channel['stopped'] or not channel['auto_return']:
            return None
        ready = [item for item in self.results.values()
                 if item['origin']['channel_id'] == channel_id and item['state'] == 'ready']
        if not ready:
            return None
        item = ready[0]
        offer = dict(task_id=item['task_id'], channel_id=channel_id,
                     grant=secrets.token_hex(16), document_id=document_id)
        self.offers[channel_id] = offer
        channel['delivery_state'] = 'offered'
        self._save()
        return dict(item=deepcopy(item), offer=deepcopy(offer))

    def peek_foreign(self, *, channel_id: str, task_id: str) -> None:
        item = self.results.get(task_id)
        if item is None:
            raise RegistryError('result_missing')
        if item['origin']['channel_id'] != channel_id:
            raise RegistryError('foreign_result')

    def set_permissions(self, channel_id: str, *, auto_send=None, auto_return=None) -> None:
        channel = self._require_channel(channel_id)
        if auto_send is not None:
            channel['auto_send'] = bool(auto_send)
        if auto_return is not None:
            channel['auto_return'] = bool(auto_return)
        self._save()

    def stop_channel(self, channel_id: str) -> None:
        channel = self._require_channel(channel_id)
        channel['stopped'] = True
        if channel.get('document'):
            channel['document']['lease'] = None
        self.offers.pop(channel_id, None)
        self._save()

    def stop_all(self) -> None:
        self.global_stop = True
        for channel_id in list(self.channels):
            self.stop_channel(channel_id)
        self._save()

    def mark_busy_document(self, channel_id: str) -> None:
        channel = self._require_channel(channel_id)
        channel['delivery_state'] = 'waiting_busy'
        self._save()

    def restore(self) -> None:
        if not self.path or not self.path.is_file():
            raise RegistryError('store_missing')
        self._load()
        for channel in self.channels.values():
            # A process restart drops live document leases. Pins and origins stay.
            if channel.get('document'):
                old = channel['document']['document_id']
                self.documents.pop(old, None)
                channel['document'] = None
                channel['state'] = 'waiting_document'
                if any(item['origin']['channel_id'] == channel['channel_id']
                       and item['state'] == 'ready' for item in self.results.values()):
                    channel['delivery_state'] = 'waiting'
        self.offers.clear()
        self.agent_busy.clear()
        self._save()

    def snapshot(self) -> dict:
        return dict(
            channels=deepcopy(self.channels),
            pin_index=deepcopy(self.pin_index),
            documents=deepcopy(self.documents),
            tasks=deepcopy(self.tasks),
            results=deepcopy(self.results),
            offers=deepcopy(self.offers),
            agent_busy=deepcopy(self.agent_busy),
            agent_queue=list(self.agent_queue),
            global_stop=self.global_stop,
        )

    def _claim_document(self, channel, url, tab_id, document_id, *, renew_lease):
        current = channel.get('document')
        if current and current['document_id'] != document_id:
            # One conversation keeps one live document owner. A second document waits.
            if current['document_id'] in self.documents:
                raise RegistryError('document_owner_busy')
        lease = _lease() if renew_lease or not current else current['lease']
        owner = dict(channel_id=channel['channel_id'], pin=channel['pin'],
                     tab_id=tab_id, document_id=document_id, lease=lease,
                     url=url, epoch=channel['epoch'])
        if current and current['document_id'] != document_id:
            self.documents.pop(current['document_id'], None)
        channel['document'] = owner
        channel['state'] = 'connected'
        self.documents[document_id] = owner

    def _require_channel(self, channel_id: str) -> dict:
        channel = self.channels.get(channel_id)
        if not channel:
            raise RegistryError('channel_missing')
        return channel

    def _assert_live_source(self, channel, document_id, lease) -> None:
        document = channel.get('document')
        if not document or document['document_id'] != document_id:
            raise RegistryError('document_unverified')
        if not document.get('lease') or document['lease'] != lease:
            raise RegistryError('lease_stale')
        owner = self.documents.get(document_id)
        if not owner or owner['channel_id'] != channel['channel_id']:
            raise RegistryError('document_unverified')
        if owner['epoch'] != channel['epoch']:
            raise RegistryError('epoch_stale')

    def _pump_agent(self) -> None:
        remaining = []
        for task_id in self.agent_queue:
            task = self.tasks[task_id]
            alias = task['alias']
            if task['state'] != 'queued':
                continue
            if alias in self.agent_busy:
                remaining.append(task_id)
                continue
            self.agent_busy[alias] = task_id
            task['state'] = 'running'
        self.agent_queue = remaining

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.snapshot()
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(self.path)

    def _load(self) -> None:
        data = json.loads(self.path.read_text(encoding='utf-8'))
        self.channels = data['channels']
        self.pin_index = data['pin_index']
        self.documents = data['documents']
        self.tasks = data['tasks']
        self.results = data['results']
        self.offers = data.get('offers') or {}
        self.agent_busy = data.get('agent_busy') or {}
        self.agent_queue = list(data.get('agent_queue') or [])
        self.global_stop = bool(data.get('global_stop'))
