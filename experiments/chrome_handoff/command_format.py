"""Command grammar shared by the isolated native host and the Bridge backend."""
import re
from typing import NamedTuple

CURSOR_TASK_START = '<<<CURSOR_TASK>>>'
CURSOR_TASK_END = '<<<END_CURSOR_TASK>>>'
TARGET_LINE = re.compile(r'(?ai)^target:[ \t]*([A-Za-z0-9][A-Za-z0-9_.-]{0,63})[ \t]*$')
MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._\[\]=,+-]{0,127}\Z')
SESSION_ID = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
# A local image reference for the executor: absolute path or a bare sha-named file.
IMAGE_REF = re.compile(r'[A-Za-z]:[\\/][^\r\n:*?"<>|]{1,220}\.png\Z|/mnt/[^\r\n]{1,220}\.png\Z')
# Marker id from VISUAL_BEGIN:<id> / VISUAL_END:<id>.
VISUAL_ID = re.compile(r'[A-Za-z0-9_-]{1,64}\Z')


class CommandSyntax(NamedTuple):
    protocol: str
    body: str
    target: str | None = None
    model: str | None = None
    mode: str | None = None
    session: str | None = None
    images: tuple[str, ...] = ()
    visual: str | None = None


_BLOCKS = {'@bridge': ('@endbridge', 'bridge'),
           CURSOR_TASK_START: (CURSOR_TASK_END, 'cursor_task')}
_FOOTERS = {footer for footer, _ in _BLOCKS.values()}
_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
_CODE_OR_QUOTE = re.compile(r'^(?: {4}| {0,3}[\t>])')


def _markers(lines):
    fence = None
    for index, line in enumerate(lines):
        match = _FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if match:
            fence = match[1]
            continue
        if _CODE_OR_QUOTE.match(line):
            continue
        marker = line.strip()
        if marker.startswith('@'):
            marker = marker.lower()
        if marker in _BLOCKS or marker in _FOOTERS:
            yield index, marker


def _block_payload(text, lines, cursor_header):
    markers = list(_markers(lines))
    openers = sum(marker in _BLOCKS for _, marker in markers)
    if openers + int(cursor_header) > 1:
        raise ValueError('Несколько командных блоков в одном ответе')
    if markers:
        first, marker = markers[0]
        if cursor_header or marker not in _BLOCKS:
            raise ValueError('Неверный порядок командных маркеров')
        footer, protocol = _BLOCKS[marker]
        if len(markers) == 1:
            raise ValueError(f'Нужна завершающая строка {footer}')
        if len(markers) != 2 or markers[1][1] != footer:
            raise ValueError('Несовпадение командных маркеров')
        return protocol, '\n'.join(lines[first+1:markers[1][0]]).strip()
    first = next((line for line in lines if line.strip()), '')
    compact = text.strip()
    if (not _CODE_OR_QUOTE.match(first) and compact.startswith(CURSOR_TASK_START)
            and compact.endswith(CURSOR_TASK_END)):
        if compact.count(CURSOR_TASK_START) != 1 or compact.count(CURSOR_TASK_END) != 1:
            raise ValueError('Ровно один закрытый блок CURSOR_TASK на ответ')
        return 'cursor_task', compact[len(CURSOR_TASK_START):-len(CURSOR_TASK_END)].strip()
    return None


def _payload(protocol, body):
    first, _, rest = body.partition('\n')
    # Local Bridge management commands need no executor target and never start an LLM.
    if re.match(r'(?ai)^bridge:\s*\S+', first.strip()) and not rest.strip():
        return CommandSyntax(protocol, body.strip(), None, None, None, None)
    match = TARGET_LINE.fullmatch(first.strip())
    if match is None and (protocol == 'bridge' or first.strip().lower().startswith('target:')):
        raise ValueError('Нужна строка target: с точным именем исполнителя')
    target = match[1] if match else None
    if match:
        body = rest.strip()
    metadata = {}
    images = []
    visual = None
    while body:
        first, _, rest = body.partition('\n')
        key, sep, value = first.strip().partition(':')
        key, value = key.lower(), value.strip()
        if not sep or key not in ('model', 'mode', 'session', 'image', 'visual'):
            break
        if key == 'image':
            # Several images are allowed: one `image:` line each.
            if not value or len(images) >= 4 or not IMAGE_REF.fullmatch(value):
                raise ValueError('Нужна корректная строка image:')
            if value not in images:
                images.append(value)
            body = rest.lstrip()
            continue
        if key == 'visual':
            # Id of the marked block (VISUAL_BEGIN:<id> … VISUAL_END:<id>) to capture.
            if not value or not VISUAL_ID.fullmatch(value) or visual is not None:
                raise ValueError('Нужна одна корректная строка visual:')
            visual = value
            body = rest.lstrip()
            continue
        if key in metadata or not value:
            raise ValueError(f'Нужна одна корректная строка {key}:')
        metadata[key] = value
        body = rest.lstrip()
    if visual and images:
        raise ValueError('Укажите либо visual:, либо image:, не оба сразу')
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
    return CommandSyntax(protocol, body, target, model, mode, session, tuple(images), visual)


def parse_command(text):
    if not isinstance(text, str) or len(text.encode('utf-8')) > 20000:
        raise ValueError('Сообщение слишком большое или неверного типа')
    lines = re.split(r'\r?\n', text)
    block = _block_payload(text, lines, lines[0].lower() == '@cursor')
    if block is not None:
        return _payload(*block)
    if not text.startswith('@'):
        return None
    match = re.fullmatch(r'(?ai:@Cursor)\r?\n([\s\S]+)', text)
    if not match:
        raise ValueError('Нужен заголовок @bridge или @cursor на отдельной строке')
    body = match[1]
    if not body.strip() or re.search(r'(?m)^@[A-Za-z]', body):
        raise ValueError('Пустое задание или несколько адресатов')
    return CommandSyntax('cursor', body)
