"""Two-tab DOM delivery on the isolated Native Messaging stand."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from experiments.multichat_072c.stand import PIN, PIN_B

TASK_A = '@bridge\ntarget: Alpha\nfrom-a\n@endbridge'
TASK_B = '@bridge\ntarget: Beta\nfrom-b\n@endbridge'
SECRET_A = 'secret-result-alpha-only'
SECRET_B = 'secret-result-beta-only'
DRAFT_A = 'draft-keep-on-a'
PAGE = (Path(__file__).with_name('chat.html')).read_text(encoding='utf-8')
CONNECT_OK = 'Этот чат подключён'
CONNECT_FAIL = (
    'не удалось', 'отклон', 'ошиб', 'не подтверж', 'откройте нужный',
    'не ответил', 'недоступ', 'занят', 'две вкладки',
)


class DeliveryError(RuntimeError):
    def __init__(self, place: str, detail: str = ''):
        super().__init__(place if not detail else f'{place}:{detail}')
        self.place = place


def _page_html(pin: str) -> str:
    return PAGE.replace('PIN_PLACEHOLDER', pin)


def _wait(predicate, timeout: float, place: str):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.1)
    raise DeliveryError(place, repr(last))


def _install_routes(context):
    pages = {
        f'https://chatgpt.com/c/{PIN}': _page_html(PIN),
        f'https://chatgpt.com/c/{PIN_B}': _page_html(PIN_B),
    }

    def handle(route):
        url = route.request.url.split('?', 1)[0].rstrip('/')
        html = pages.get(url) or pages.get(url + '/')
        if html is None:
            route.abort()
            return
        route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)

    context.route('https://chatgpt.com/**', handle)
    context.route('http://chatgpt.com/**', handle)
    context.route('https://**.openai.com/**', lambda route: route.abort())
    context.route('https://**.chatgpt.com/**', lambda route: route.abort())


def _extension_worker(context, extension_id: str):
    def find():
        for worker in context.service_workers:
            if extension_id in (worker.url or ''):
                return worker
        return None

    return _wait(find, 10, 'extension_worker_missing')


def _activate_chat(worker, chat_url: str):
    worker.evaluate(
        '''async (url) => {
          const tabs = await chrome.tabs.query({url});
          if (tabs.length !== 1) throw new Error('chat_tab_' + tabs.length);
          await chrome.tabs.update(tabs[0].id, {active: true});
        }''',
        chat_url,
    )


def _open_popup(context, worker, extension_id: str):
    popup_url = f'chrome-extension://{extension_id}/popup.html'
    # Chrome refuses openPopup while another action popup is already shown, and the
    # page connected for the previous chat stays in this context. Close it first.
    for page in list(context.pages):
        if page.url.startswith(popup_url):
            try:
                page.close()
            except Exception:
                pass
    _wait(lambda: not any(page.url.startswith(popup_url) for page in context.pages),
          5, 'popup_close')
    try:
        worker.evaluate('() => chrome.action.openPopup()')
    except Exception as exc:
        raise DeliveryError('popup_open', str(exc)) from exc

    def find():
        for page in context.pages:
            if page.url.startswith(popup_url):
                return page
        return None

    popup = _wait(find, 8, 'popup_missing')
    popup.wait_for_selector('#select', timeout=8000)
    return popup


def _connect(context, worker, extension_id: str, chat, pin: str):
    chat_url = f'https://chatgpt.com/c/{pin}'
    _activate_chat(worker, chat_url)
    chat.bring_to_front()
    popup = _open_popup(context, worker, extension_id)
    _activate_chat(worker, chat_url)
    popup.locator('#select').click()

    def status():
        text = popup.locator('#status').inner_text().strip()
        if not text or text == 'Подключаю чат…':
            return None
        return text

    text = _wait(status, 26, f'connect_{pin}_timeout')
    lowered = text.lower()
    if any(word in lowered for word in CONNECT_FAIL):
        diag = popup.locator('#diag').inner_text()
        raise DeliveryError(f'connect_{pin}', f'{text} | {diag}')
    _activate_chat(worker, chat_url)
    confirmed = popup.locator('#status').inner_text().strip()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and CONNECT_OK not in confirmed:
        confirmed = popup.locator('#status').inner_text().strip()
        time.sleep(0.1)
    if CONNECT_OK not in confirmed:
        diag = popup.locator('#diag').inner_text()
        raise DeliveryError(f'connect_{pin}', f'{confirmed or text} | {diag}')
    return confirmed


def _assert_local_chat(page, pin: str, place: str):
    if not page.url.startswith(f'https://chatgpt.com/c/{pin}'):
        raise DeliveryError(place, page.url)
    try:
        ready = page.evaluate('Boolean(window.__bridgeStand && window.__bridgeStand.pin)')
    except Exception as exc:
        raise DeliveryError(place, str(exc)) from exc
    if not ready:
        raise DeliveryError(place, 'local_page_missing')


def _clear_draft_like_user(page, place: str):
    """Clear the draft with real keystrokes.

    The extension re-runs a held return only on a trusted edit
    (``isTrusted`` in ``return_dom.js``). Assigning ``value`` from the page is not
    an edit, so the held result would never be retried and the stand would report
    a product failure that cannot happen in a real chat.
    """
    composer = page.locator('#prompt-textarea')
    composer.click()
    page.keyboard.press('Control+A')
    page.keyboard.press('Backspace')
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if page.evaluate('window.__bridgeStand.snapshot().draft') == '':
            return
        time.sleep(0.05)
    raise DeliveryError(place, 'draft_not_cleared')


def _probe_spoof(service, catalog) -> dict:
    """A task that claims another chat's binding must not pass admission.

    Read-only: the real dispatch already finished, so this asks the same
    admission path the dispatcher uses and records its verdict.
    """
    from cli_dispatcher.gpt_channels import GptChannelRegistry

    registry = GptChannelRegistry(catalog / 'gpt-channels.json', generation_root=catalog)
    channel_a = registry.get_by_pin(PIN)
    channel_b = registry.get_by_pin(PIN_B)
    task = type('SpoofTask', (), dict(
        gpt_binding=channel_b['binding_id'], binding_epoch=channel_b['binding_epoch'],
        chat_id=PIN, manual_permit=None))()
    reason = service._check_production_task(task)
    return dict(
        allowed=(reason == ''), reason=reason,
        claimed_binding=channel_b['binding_id'], chat_pin=PIN,
        real_binding=channel_a['binding_id'],
    )


def run_delivery(stand_ctx: dict) -> dict:
    import os
    os.environ['PW_CHROMIUM_ATTACH_TO_OTHER'] = '1'
    from playwright.sync_api import sync_playwright

    report = dict(ok=False, place=None)
    service = stand_ctx['service']
    catalog = stand_ctx['catalog']
    debug_port = stand_ctx['debug_port']
    extension_id = stand_ctx['extension_id']
    hold_a = threading.Event()
    started = []
    completed = []

    hub = service._multi_agent()
    repo_a = catalog.parent / 'repo-a'
    repo_b = catalog.parent / 'repo-b'
    repo_a.mkdir(exist_ok=True)
    repo_b.mkdir(exist_ok=True)
    hub.register(alias='Alpha', repo=str(repo_a), executor='codex')
    hub.register(alias='Beta', repo=str(repo_b), executor='codex')
    hub.probe_executor = lambda _agent: {'available': True}

    def deliver(task):
        started.append(task.body)
        if task.body == 'from-a':
            if not hold_a.wait(20):
                return dict(status='error', text='', detail='hold_a_timeout')
            completed.append(SECRET_A)
            return dict(status='sent', text=SECRET_A)
        completed.append(SECRET_B)
        return dict(status='sent', text=SECRET_B)

    hub.deliver = deliver
    stop = threading.Event()

    def pump():
        while not stop.wait(0.05):
            try:
                service.get_auto_transfer_live_state()
            except Exception:
                pass

    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    try:
        registry = stand_ctx['registry']
        binding_a = registry.get_by_pin(PIN)['binding_id']
        binding_b = registry.get_by_pin(PIN_B)['binding_id']
        service.arm_channel_automatic_send(binding_a)
        service.arm_channel_automatic_send(binding_b)
        service.arm_channel_gpt_return(binding_a)
        service.arm_channel_gpt_return(binding_b)

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(f'http://127.0.0.1:{debug_port}')
            context = browser.contexts[0]
            _install_routes(context)
            page_a = context.new_page()
            page_b = context.new_page()
            page_a.goto(f'https://chatgpt.com/c/{PIN}', wait_until='load')
            page_b.goto(f'https://chatgpt.com/c/{PIN_B}', wait_until='load')
            _assert_local_chat(page_a, PIN, 'navigation_a')
            _assert_local_chat(page_b, PIN_B, 'navigation_b')
            worker = _extension_worker(context, extension_id)
            report['connect_a'] = _connect(context, worker, extension_id, page_a, PIN)
            report['connect_b'] = _connect(context, worker, extension_id, page_b, PIN_B)

            page_a.evaluate(f'window.__bridgeStand.setDraft({json.dumps(DRAFT_A)})')
            page_a.evaluate(
                '([id, text]) => window.__bridgeStand.emitCommand(id, text)',
                ['cmd-a', TASK_A])
            page_b.evaluate(
                '([id, text]) => window.__bridgeStand.emitCommand(id, text)',
                ['cmd-b', TASK_B])

            _wait(lambda: SECRET_B in completed, 20, 'executor_b')
            snap_b = _wait(
                lambda: (s := page_b.evaluate('window.__bridgeStand.snapshot()'))
                and s['sendClicks'] == 1 and SECRET_B in s['text'] and s,
                25, 'return_b')
            snap_a_held = page_a.evaluate('window.__bridgeStand.snapshot()')
            if snap_a_held['draft'] != DRAFT_A:
                raise DeliveryError('draft_a_lost', snap_a_held['draft'])
            if snap_a_held['sendClicks'] != 0 or SECRET_A in snap_a_held['text']:
                raise DeliveryError('return_a_before_draft_cleared', json.dumps(snap_a_held))
            if SECRET_A in snap_b['text'] or SECRET_B in snap_a_held['text']:
                raise DeliveryError('cross_delivery')

            hold_a.set()
            _wait(lambda: SECRET_A in completed, 10, 'executor_a')
            time.sleep(1.0)
            still_held = page_a.evaluate('window.__bridgeStand.snapshot()')
            if still_held['sendClicks'] != 0:
                raise DeliveryError('return_a_while_draft', json.dumps(still_held))

            _clear_draft_like_user(page_a, 'draft_a_clear')
            snap_a = None
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                state = page_a.evaluate('window.__bridgeStand.snapshot()')
                if state['sendClicks'] == 1 and SECRET_A in state['text']:
                    snap_a = state
                    break
                time.sleep(0.1)
            if snap_a is None:
                items = service._gpt_return().queue.snapshot().get('items') or []
                raise DeliveryError('return_a', json.dumps(dict(
                    snapshot=state, started=started, completed=completed,
                    view=service._gpt_return().view(),
                    queue=[{key: item.get(key) for key in
                            ('item_id', 'status', 'detail', 'gpt_binding', 'binding_epoch',
                             'extension_attempt', 'extension_diagnostics', 'created_at')}
                           for item in items]), ensure_ascii=False, default=str))
            snap_b_final = page_b.evaluate('window.__bridgeStand.snapshot()')
            if snap_a['sendClicks'] != 1 or snap_b_final['sendClicks'] != 1:
                raise DeliveryError('send_count', f"A={snap_a['sendClicks']} B={snap_b_final['sendClicks']}")
            if SECRET_B in snap_a['text'] or SECRET_A in snap_b_final['text']:
                raise DeliveryError('cross_delivery_final')

            items = service._gpt_return().queue.snapshot().get('items') or []
            sent = [item for item in items if item.get('status') == 'sent']
            if len(sent) != 2:
                # B's receipt may still be in flight when A's Send just returned.
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and len(sent) != 2:
                    time.sleep(0.1)
                    items = service._gpt_return().queue.snapshot().get('items') or []
                    sent = [item for item in items if item.get('status') == 'sent']
            report.update(
                send_a=snap_a['sendClicks'], send_b=snap_b_final['sendClicks'],
                draft_held=True, started=started, completed=completed,
                conversation_a=snap_a['text'], conversation_b=snap_b_final['text'],
                receipts=[{
                    'item_id': item.get('item_id'),
                    'status': item.get('status'),
                    'binding': item.get('gpt_binding'),
                    'receipt': (item.get('extension_attempt') or {}).get('receipt'),
                } for item in sent],
            )
            if len(sent) != 2:
                raise DeliveryError('receipts', json.dumps(report['receipts']))
            report['spoof'] = _probe_spoof(service, catalog)
            if report['spoof']['allowed']:
                raise DeliveryError('spoof_admitted', json.dumps(report['spoof']))
            report['ok'] = True
            return report
    except DeliveryError as exc:
        report['place'] = exc.place
        report['error'] = str(exc)
        return report
    finally:
        hold_a.set()
        stop.set()
