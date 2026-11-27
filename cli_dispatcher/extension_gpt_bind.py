"""Rebind the Chrome-extension GPT pin without touching Cursor agent registry.

Observation still starts when the owner clicks «Наблюдать» on the chosen tab
in ordinary Chrome. This module only updates the native-host pin and lists
open Bridge-Chrome (/CDP) conversations so the mini settings can switch.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from cli_dispatcher.atomic_state import write_state

PIN_RE = re.compile(r'(?ai)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
CONV_RE = re.compile(r'(?ai)/c/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})')


def conversation_id(url: str) -> str:
    match = CONV_RE.search(url or '')
    return match.group(1) if match else ''


def read_config(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_pin(path: Path, pin: str) -> dict:
    if not PIN_RE.fullmatch(pin or ''):
        raise ValueError('Нужен conversation id вида /c/<uuid>')
    path = Path(path)
    data = read_config(path)
    if not data.get('extension_id') or not data.get('inbox'):
        raise ValueError('Файл native-host config повреждён')
    previous = data.get('pin') if isinstance(data.get('pin'), str) else ''
    data['pin'] = pin
    write_state(path, json.dumps(data, ensure_ascii=False))
    return dict(pin=pin, previous_pin=previous, config=str(path))


def list_open_chatgpt(*, port: int = 9222, list_chats=None) -> list[dict]:
    """Open ChatGPT /c/… tabs from Bridge Chrome CDP. Never creates chats."""
    if list_chats is None:
        from bridge.cdp.discover import list_chatgpt_chats
        list_chats = list_chatgpt_chats
    rows = []
    for chat in list_chats(port):
        url = getattr(chat, 'url', '') or ''
        pin = conversation_id(url)
        if not pin:
            continue
        rows.append(dict(
            pin=pin,
            target_id=getattr(chat, 'target_id', '') or '',
            title=(getattr(chat, 'title', '') or 'ChatGPT').strip() or 'ChatGPT',
            url=url,
            key='gpt:' + pin + ':' + (getattr(chat, 'target_id', '') or 'open'),
        ))
    rows.sort(key=lambda item: (item['title'].lower(), item['pin']))
    return rows


def propose(*, config_path: Path, port: int = 9222, list_chats=None) -> dict:
    current = read_config(config_path).get('pin') if isinstance(read_config(config_path).get('pin'), str) else ''
    chats = list_open_chatgpt(port=port, list_chats=list_chats)
    return dict(
        current_pin=current,
        chats=chats,
        instruction=(
            'Выберите открытый GPT-чат, затем на его вкладке в обычном Chrome '
            'нажмите «Наблюдать» у расширения Bridge. Старые сообщения не исполняются.'
        ),
    )


def confirm(*, config_path: Path, pin: str, target_id: str = '', port: int = 9222, list_chats=None) -> dict:
    """Replace the native-host pin. Does not arm send and does not replay history."""
    if not PIN_RE.fullmatch(pin or ''):
        raise ValueError('Нужен conversation id вида /c/<uuid>')
    chats = list_open_chatgpt(port=port, list_chats=list_chats)
    matches = [row for row in chats if row['pin'] == pin]
    if target_id:
        exact = [row for row in matches if row['target_id'] == target_id]
        if exact:
            matches = exact
    if len(matches) != 1:
        raise ValueError('Выбранный чат больше не открыт в Bridge Chrome. Обновите список.')
    chosen = matches[0]
    written = write_pin(config_path, chosen['pin'])
    return dict(
        ok=True,
        pin=chosen['pin'],
        previous_pin=written['previous_pin'],
        target_id=chosen.get('target_id') or target_id or '',
        title=chosen.get('title') or 'ChatGPT',
        url=chosen.get('url') or ('https://chatgpt.com/c/' + chosen['pin']),
        key=chosen.get('key') or ('gpt:' + chosen['pin']),
        observe_required=True,
        detail='Pin обновлён. На вкладке этого чата в обычном Chrome нажмите «Наблюдать».',
    )
