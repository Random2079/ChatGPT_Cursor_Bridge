"""Command grammar shared by the isolated native host and the Bridge backend."""
import re
from typing import NamedTuple

CURSOR_TASK_START = '<<<CURSOR_TASK>>>'
CURSOR_TASK_END = '<<<END_CURSOR_TASK>>>'
TARGET_LINE = re.compile(r'(?ai)^target:[ \t]*([A-Za-z0-9][A-Za-z0-9_.-]{0,63})[ \t]*$')
MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._\[\]=,+-]{0,127}\Z')
SESSION_ID = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')


class CommandSyntax(NamedTuple):
    protocol: str
    body: str
    target: str | None = None
    model: str | None = None
    mode: str | None = None
    session: str | None = None


def _legacy_block(text, lines):
    markers = [(i, line.strip()) for i, line in enumerate(lines)
               if line.strip() in (CURSOR_TASK_START, CURSOR_TASK_END)]
    if markers:
        if [marker for _, marker in markers] != [CURSOR_TASK_START, CURSOR_TASK_END]:
            raise ValueError('Ровно один закрытый блок CURSOR_TASK на ответ')
        return '\n'.join(lines[markers[0][0]+1:markers[1][0]]).strip()
    compact = text.strip()
    if compact.startswith(CURSOR_TASK_END) and compact.endswith(CURSOR_TASK_START):
        raise ValueError('END_CURSOR_TASK стоит раньше начала блока')
    if compact.startswith(CURSOR_TASK_START) and compact.endswith(CURSOR_TASK_END):
        if compact.count(CURSOR_TASK_START) != 1 or compact.count(CURSOR_TASK_END) != 1:
            raise ValueError('Ровно один закрытый блок CURSOR_TASK на ответ')
        return compact[len(CURSOR_TASK_START):-len(CURSOR_TASK_END)].strip()
    return None


def _payload(protocol, body):
    first, _, rest = body.partition('\n')
    match = TARGET_LINE.fullmatch(first.strip())
    if match is None and (protocol == 'bridge' or first.strip().lower().startswith('target:')):
        raise ValueError('Нужна строка target: с точным именем исполнителя')
    target = match[1] if match else None
    if match:
        body = rest.strip()
    metadata = {}
    while body:
        first, _, rest = body.partition('\n')
        key, sep, value = first.strip().partition(':')
        key, value = key.lower(), value.strip()
        if not sep or key not in ('model', 'mode', 'session'):
            break
        if key in metadata or not value:
            raise ValueError(f'Нужна одна корректная строка {key}:')
        metadata[key] = value
        body = rest.lstrip()
    model, mode, session = (metadata.get(key) for key in ('model', 'mode', 'session'))
    if model and not MODEL_ID.fullmatch(model):
        raise ValueError('Нужна корректная строка model:')
    mode = mode.lower() if mode else None
    if (mode is not None or session is not None) and (not target or mode not in ('ask', 'agent')):
        raise ValueError('Для mode: или session: укажите target: и режим Ask или Agent')
    if session and (mode != 'agent' or not SESSION_ID.fullmatch(session) or session.lower() == 'new'):
        raise ValueError('session: принимает ID существующей сессии ACP в режиме Agent')
    if mode == 'agent' and not session:
        raise ValueError('В режиме Agent укажите session: <ID существующей ACP-сессии>')
    if not body:
        raise ValueError('После заголовков нужно непустое задание')
    return CommandSyntax(protocol, body, target, model, mode, session)


def parse_command(text):
    if not isinstance(text, str) or len(text.encode('utf-8')) > 20000:
        raise ValueError('Сообщение слишком большое или неверного типа')
    lines = re.split(r'\r?\n', text)
    if lines[0].lower() == '@bridge':
        end = len(lines)
        while end > 1 and not lines[end-1].strip():
            end -= 1
        markers = [i for i in range(1, end) if lines[i].lower() in ('@bridge', '@endbridge')]
        if end < 4 or markers != [end-1] or lines[end-1].lower() != '@endbridge':
            raise ValueError('Нужна одна команда @bridge, завершающаяся строкой @endbridge')
        return _payload('bridge', '\n'.join(lines[1:end-1]))
    block = _legacy_block(text, lines)
    if block is not None:
        return _payload('cursor_task', block)
    if not text.startswith('@'):
        return None
    match = re.fullmatch(r'(?ai:@Cursor)\r?\n([\s\S]+)', text)
    if not match:
        raise ValueError('Нужен заголовок @bridge или @cursor на отдельной строке')
    body = match[1]
    if not body.strip() or re.search(r'(?m)^@[A-Za-z]', body):
        raise ValueError('Пустое задание или несколько адресатов')
    return CommandSyntax('cursor', body)
