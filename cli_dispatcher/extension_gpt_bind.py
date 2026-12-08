"""Rebind the Chrome-extension GPT pin without touching Cursor agent registry.

Observation still starts when the owner clicks «Наблюдать» on the chosen tab
in ordinary Chrome. This module merges open Bridge-Chrome tabs, sidebar titles
and the saved pin into one catalog. It never arms send and never replays history.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

_UUID = r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
PIN_RE = re.compile(_UUID)
CONV_RE = re.compile(rf'(?:/g/g-p-[A-Za-z0-9_-]+)?/c/({_UUID})/?')

# Availability for the mini settings list. Only ``open`` is selectable for rebind.
AVAILABILITY = ('open', 'sidebar-only', 'saved-unavailable', 'ambiguous')


def conversation_id(url: str) -> str:
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != 'https' or parsed.hostname != 'chatgpt.com'
                or parsed.port not in (None, 443) or parsed.username is not None
                or parsed.password is not None):
            return ''
    except (ValueError, TypeError, AttributeError):
        return ''
    match = CONV_RE.fullmatch(parsed.path)
    return match.group(1).lower() if match else ''


def read_config(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_pin(path: Path, pin: str) -> dict:
    from experiments.chrome_handoff.native_host import rebind
    from experiments.chrome_handoff.native_store import NativeStore

    if not PIN_RE.fullmatch(pin or ''):
        raise ValueError('Нужен conversation id вида /c/<uuid>')
    path = Path(path)
    data = read_config(path)
    if not data.get('extension_id') or not data.get('inbox'):
        raise ValueError('Файл native-host config повреждён')
    previous = data.get('pin') if isinstance(data.get('pin'), str) else ''
    store = NativeStore(data['inbox'], previous or pin)
    updated = rebind(data, path, store, dict(kind='rebind', chat_id=pin.lower()))
    return dict(pin=updated['pin'], previous_pin=previous, config=str(path))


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
            source='open',
            availability='open',
            selectable=True,
            key='gpt:' + pin + ':' + (getattr(chat, 'target_id', '') or 'open'),
        ))
    rows.sort(key=lambda item: (item['title'].lower(), item['pin']))
    return rows


def _sidebar_rows(*, port: int = 9222, discover=None) -> tuple[list[dict], dict]:
    if discover is None:
        from bridge.cdp.discover import discover_chatgpt_sidebar
        discover = discover_chatgpt_sidebar
    try:
        result = discover(port)
    except Exception as exc:  # noqa: BLE001
        return [], dict(ok=False, error=f'{type(exc).__name__}: {exc}', chats=[])
    if not isinstance(result, dict):
        return [], dict(ok=False, error='sidebar_invalid', chats=[])
    rows = []
    for item in result.get('chats') or []:
        if not isinstance(item, dict):
            continue
        pin = str(item.get('conversation_id') or '').strip().lower()
        if not PIN_RE.fullmatch(pin):
            continue
        title = str(item.get('title') or 'ChatGPT').strip() or 'ChatGPT'
        url = str(item.get('url') or '').strip() or ('https://chatgpt.com/c/' + pin)
        if conversation_id(url) != pin:
            continue
        rows.append(dict(
            pin=pin,
            target_id=str(item.get('target_id') or ''),
            title=title,
            url=url,
            source='sidebar',
            availability='sidebar-only',
            selectable=False,
            key='gpt:' + pin + ':sidebar',
        ))
    return rows, result


def merge_gpt_catalog(
    *,
    current_pin: str = '',
    open_rows: list[dict] | None = None,
    sidebar_rows: list[dict] | None = None,
) -> list[dict]:
    """Deduplicate by conversation id. Prefer open tabs over sidebar titles."""
    by_pin: dict[str, list[dict]] = {}
    for row in list(open_rows or []) + list(sidebar_rows or []):
        pin = str(row.get('pin') or '')
        if not PIN_RE.fullmatch(pin):
            continue
        by_pin.setdefault(pin, []).append(dict(row))

    if current_pin and PIN_RE.fullmatch(current_pin) and current_pin not in by_pin:
        by_pin[current_pin] = [dict(
            pin=current_pin,
            target_id='',
            title='Сохранённый GPT-чат',
            url='https://chatgpt.com/c/' + current_pin,
            source='saved',
            availability='saved-unavailable',
            selectable=False,
            key='gpt:' + current_pin + ':saved',
        )]

    merged: list[dict] = []
    for pin, group in by_pin.items():
        open_hits = [row for row in group if row.get('availability') == 'open' or row.get('source') == 'open']
        if len(open_hits) > 1:
            # Same conversation open in multiple Bridge tabs — refuse selection.
            base = open_hits[0]
            merged.append(dict(
                pin=pin,
                target_id='',
                title=base.get('title') or 'ChatGPT',
                url=base.get('url') or ('https://chatgpt.com/c/' + pin),
                source='open',
                availability='ambiguous',
                selectable=False,
                status=f'{len(open_hits)} вкладки · выбор неоднозначен',
                key='gpt:' + pin + ':ambiguous',
                open_count=len(open_hits),
            ))
            continue
        if len(open_hits) == 1:
            row = dict(open_hits[0])
            row['availability'] = 'open'
            row['source'] = 'open'
            row['selectable'] = True
            row['status'] = 'Открыт'
            row['key'] = 'gpt:' + pin + ':' + (row.get('target_id') or 'open')
            merged.append(row)
            continue
        sidebar_hits = [row for row in group if row.get('source') == 'sidebar']
        if sidebar_hits:
            row = dict(sidebar_hits[0])
            row['availability'] = 'sidebar-only'
            row['source'] = 'sidebar'
            row['selectable'] = False
            row['status'] = 'Только в боковой панели · вкладка не открыта'
            row['key'] = 'gpt:' + pin + ':sidebar'
            merged.append(row)
            continue
        saved = group[0]
        row = dict(saved)
        row['availability'] = 'saved-unavailable'
        row['source'] = 'saved'
        row['selectable'] = False
        row['status'] = 'Сохранён · сейчас недоступен'
        row['key'] = 'gpt:' + pin + ':saved'
        merged.append(row)

    merged.sort(key=lambda item: (
        0 if item.get('availability') == 'open' else
        1 if item.get('availability') == 'sidebar-only' else
        2 if item.get('availability') == 'ambiguous' else 3,
        str(item.get('title') or '').lower(),
        item['pin'],
    ))
    return merged


def build_catalog(
    *,
    config_path: Path,
    port: int = 9222,
    list_chats=None,
    discover=None,
) -> dict:
    """Merged GPT catalog for settings. Does not change the pin."""
    current = read_config(config_path).get('pin')
    current_pin = current if isinstance(current, str) else ''
    open_error = ''
    try:
        open_rows = list_open_chatgpt(port=port, list_chats=list_chats)
    except Exception as exc:  # noqa: BLE001
        open_rows = []
        open_error = f'{type(exc).__name__}: {exc}'
    sidebar_rows, sidebar_meta = _sidebar_rows(port=port, discover=discover)
    chats = merge_gpt_catalog(
        current_pin=current_pin,
        open_rows=open_rows,
        sidebar_rows=sidebar_rows,
    )
    return dict(
        current_pin=current_pin,
        chats=chats,
        sources=dict(
            open=dict(ok=not open_error, count=len(open_rows), error=open_error or None),
            sidebar=dict(
                ok=bool(sidebar_meta.get('ok')),
                count=len(sidebar_rows),
                error=sidebar_meta.get('error'),
                empty_reason=sidebar_meta.get('empty_reason'),
            ),
            saved=dict(pin=current_pin or None),
        ),
        checked_at_ms=int(time.time() * 1000),
        instruction=(
            'Выберите открытый GPT-чат, затем на его вкладке в обычном Chrome '
            'нажмите «Наблюдать» у расширения Bridge. Старые сообщения не исполняются.'
        ),
    )


def propose(*, config_path: Path, port: int = 9222, list_chats=None, discover=None) -> dict:
    return build_catalog(
        config_path=config_path,
        port=port,
        list_chats=list_chats,
        discover=discover,
    )


def confirm(
    *,
    config_path: Path,
    pin: str,
    target_id: str = '',
    port: int = 9222,
    list_chats=None,
    discover=None,
) -> dict:
    """Replace the native-host pin. Does not arm send and does not replay history."""
    if not PIN_RE.fullmatch(pin or ''):
        raise ValueError('Нужен conversation id вида /c/<uuid>')
    catalog = build_catalog(
        config_path=config_path,
        port=port,
        list_chats=list_chats,
        discover=discover,
    )
    matches = [
        row for row in catalog['chats']
        if row['pin'] == pin and row.get('availability') == 'open' and row.get('selectable') is True
    ]
    if target_id:
        exact = [row for row in matches if row.get('target_id') == target_id]
        if exact:
            matches = exact
    if len(matches) != 1:
        # Surface a precise reason for the UI.
        any_rows = [row for row in catalog['chats'] if row['pin'] == pin]
        if any_rows and any_rows[0].get('availability') == 'sidebar-only':
            raise ValueError('Чат есть только в боковой панели. Откройте вкладку /c/… в Bridge Chrome.')
        if any_rows and any_rows[0].get('availability') == 'ambiguous':
            raise ValueError('Выбор неоднозначен: один conversation открыт в нескольких вкладках.')
        if any_rows and any_rows[0].get('availability') == 'saved-unavailable':
            raise ValueError('Сохранённый чат сейчас недоступен. Откройте его в Bridge Chrome.')
        raise ValueError('Выбранный чат больше не открыт в Bridge Chrome. Обновите список.')
    chosen = matches[0]
    written = write_pin(config_path, chosen['pin'])
    return dict(
        ok=True,
        pin=written['pin'],
        previous_pin=written['previous_pin'],
        target_id=chosen.get('target_id') or target_id or '',
        title=chosen.get('title') or 'ChatGPT',
        url=chosen.get('url') or ('https://chatgpt.com/c/' + chosen['pin']),
        key=chosen.get('key') or ('gpt:' + chosen['pin']),
        availability='open',
        source='open',
        observe_required=True,
        detail='Pin обновлён. На вкладке этого чата в обычном Chrome нажмите «Наблюдать».',
    )


class GptCatalogRefresh:
    """Bounded single-flight refresh with a generation guard.

    A slow older refresh must not overwrite a newer completed list.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._inflight = False
        self._generation = 0
        self._latest: dict | None = None
        self._latest_generation = 0

    def view(self) -> dict | None:
        with self._lock:
            return dict(self._latest) if isinstance(self._latest, dict) else None

    def refresh(self, builder) -> dict:
        with self._lock:
            if self._inflight:
                # Another refresh owns the flight; return the last good catalog if any.
                if isinstance(self._latest, dict):
                    out = dict(self._latest)
                    out['refresh'] = 'in_flight'
                    return out
            self._inflight = True
            self._generation += 1
            generation = self._generation
        try:
            result = builder()
            if not isinstance(result, dict):
                raise TypeError('gpt catalog builder must return dict')
            with self._lock:
                if generation >= self._latest_generation:
                    self._latest = dict(result)
                    self._latest_generation = generation
                    out = dict(self._latest)
                else:
                    out = dict(self._latest or result)
                out['refresh_generation'] = self._latest_generation
                return out
        finally:
            with self._lock:
                if generation == self._generation:
                    self._inflight = False
