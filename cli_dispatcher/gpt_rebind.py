"""Choose another open Bridge ChatGPT tab. Never sends, focuses, or picks at random."""
from bridge.cdp.discover import list_chatgpt_chats
from cli_dispatcher.auto_transfer_chats import chat_link

INSTRUCTION = (
    'Подходящий чат не найден. Откройте нужный чат в служебном Chrome Bridge '
    '(профиль Bridge, порт 9222) по адресу https://chatgpt.com/c/… '
    'и снова нажмите «Сменить GPT-чат». Окно само не откроется и фокус не перехватывается.'
)


def suitable_chats(targets, current_pin: str) -> list[dict]:
    """Open /c/ tabs other than the saved pin, in a stable order."""
    rows = []
    seen = set()
    for target in targets or []:
        try:
            pin, url = chat_link(getattr(target, 'url', ''))
        except ValueError:
            continue
        target_id = getattr(target, 'target_id', '')
        if not isinstance(target_id, str) or not target_id or pin == current_pin:
            continue
        key = (pin, target_id)
        if key in seen:
            continue
        seen.add(key)
        title = ' '.join(str(getattr(target, 'title', '') or '').split())[:120] or 'Чат ' + pin[:12]
        rows.append(dict(pin=pin, url=url, target_id=target_id, title=title, key='gpt:' + pin + ':' + target_id))
    rows.sort(key=lambda row: (row['pin'], row['target_id']))
    return rows


def propose_rebind(targets, current_pin: str) -> dict:
    rows = suitable_chats(targets, current_pin)
    if not rows:
        return dict(proposal='none', chats=[], instruction=INSTRUCTION)
    if len(rows) == 1:
        return dict(proposal='confirm_one', chats=rows, instruction='')
    return dict(proposal='choose', chats=rows, instruction='')


def discover_rebind(current_pin: str, *, port: int = 9222) -> dict:
    return propose_rebind(list_chatgpt_chats(port), current_pin)
