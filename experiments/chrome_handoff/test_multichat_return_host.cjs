// MULTICHAT.06.1-C — isolated worker return through a real native host.
// Temp registry/inbox/return queue only. No executors, no user Chrome, no live Send.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { spawnSync } = require('node:child_process');
const { webcrypto } = require('node:crypto');

const script = name => fs.readFileSync(path.join(__dirname, 'extension', name), 'utf8');
const pinOf = value => {
  try {
    const u = new URL(value);
    if (u.origin !== 'https://chatgpt.com') return null;
    const match = u.pathname.match(/\/c\/([0-9a-fA-F-]{36})\/?$/);
    return match ? match[1].toLowerCase() : null;
  } catch (_) { return null; }
};
const PIN_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';
const PIN_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb';
const PIN_C = 'cccccccc-cccc-cccc-cccc-cccccccccccc';
const TASK_A = '@bridge\ntarget: Alpha\nfrom-a\n@endbridge';
const TASK_B = '@bridge\ntarget: Beta\nfrom-b\n@endbridge';
const SECRET_A = 'secret-result-alpha-only';
const SECRET_B = 'secret-result-beta-only';
const urlOf = pin => 'https://chatgpt.com/c/' + pin;
const event = () => ({ addListener(fn) { this.invoke = fn; } });
const tick = () => new Promise(resolve => setImmediate(resolve));
const timers = { setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 40)), clearTimeout };
const CONFIG = process.env.BRIDGE_CONFIG;
const PYTHON = process.env.BRIDGE_PYTHON || 'py';
const HOST = path.join(__dirname, 'native_host.py');
const ORIGIN = 'chrome-extension://' + 'a'.repeat(32) + '/';

function frame(message) {
  const payload = Buffer.from(JSON.stringify(message));
  const header = Buffer.alloc(4);
  header.writeUInt32LE(payload.length);
  return Buffer.concat([header, payload]);
}

function readReply(stdout) {
  const buf = Buffer.from(stdout);
  const size = buf.readUInt32LE(0);
  return JSON.parse(buf.subarray(4, 4 + size).toString('utf8'));
}

function nativeHost(message) {
  const args = PYTHON.endsWith('py') || PYTHON === 'py'
    ? ['-3.12', '-I', HOST, CONFIG, ORIGIN]
    : ['-I', HOST, CONFIG, ORIGIN];
  const result = spawnSync(PYTHON === 'py' ? 'py' : PYTHON, args, {
    input: frame(message),
    timeout: 20000,
    windowsHide: true,
  });
  if (result.status !== 0) {
    throw Error('native_host_failed:' + (result.stderr || result.stdout || result.status));
  }
  return readReply(result.stdout);
}

function makeWorker({ tabs, local, session } = {}) {
  const state = session || {};
  const watch = local || {};
  const pages = tabs || new Map([
    [1, { id: 1, url: urlOf(PIN_A), documentId: 'doc-a', status: 'complete', active: true }],
    [2, { id: 2, url: urlOf(PIN_B), documentId: 'doc-b', status: 'complete', active: false }],
  ]);
  let activeTab = [...pages.values()].find(tab => tab.active)?.id || [...pages.keys()][0];
  const storage = data => ({
    get: async keys => {
      if (keys === undefined) return { ...data };
      if (typeof keys === 'string') return { [keys]: data[keys] };
      if (Array.isArray(keys)) return Object.fromEntries(keys.map(k => [k, data[k]]));
      return { ...data };
    },
    set: async value => Object.assign(data, value),
    clear: async () => { for (const key of Object.keys(data)) delete data[key]; },
  });
  const onMessage = event();
  const chrome = {
    runtime: {
      id: 'a'.repeat(32), getURL: name => ORIGIN + name,
      onMessage, onStartup: event(),
      sendNativeMessage: async (_, request) => nativeHost(request),
      getManifest: () => ({ version: '0.1.15', permissions: [] }),
    },
    storage: { session: storage(state), local: storage(watch) },
    permissions: { contains: async () => true },
    webNavigation: {
      getFrame: async ({ tabId, documentId }) => {
        const tab = pages.get(tabId);
        if (!tab) return null;
        if (documentId && documentId !== tab.documentId) return null;
        return { url: tab.url, documentId: tab.documentId, documentLifecycle: 'active' };
      },
    },
    tabs: {
      onUpdated: event(), onRemoved: event(), onActivated: event(),
      query: async spec => {
        const all = [...pages.values()];
        if (spec?.active) return all.filter(tab => tab.id === activeTab);
        return all;
      },
      get: async id => {
        const tab = pages.get(id);
        if (!tab) throw Error('missing_tab');
        return tab;
      },
      sendMessage: async (_id, message) => message?.kind === 'ping' ? { ok: true } : { ok: true },
    },
    scripting: {
      executeScript: async request => {
        const tab = pages.get(request.target.tabId);
        return [{ documentId: tab.documentId, frameId: 0 }];
      },
    },
    alarms: { onAlarm: event(), get: async () => ({ name: 'bridge-resume' }), create: async () => {} },
  };
  vm.runInNewContext(script('worker.js'), {
    chrome, BridgeHandoff: { pinOf }, importScripts() {}, console,
    AbortController, URL, TextEncoder, crypto: webcrypto, ...timers,
  });
  const popup = { id: chrome.runtime.id, url: chrome.runtime.getURL('popup.html') };
  const sender = tabId => {
    const tab = pages.get(tabId);
    return { id: chrome.runtime.id, tab: { id: tabId }, url: tab.url, documentId: tab.documentId,
      frameId: 0, documentLifecycle: 'active' };
  };
  const send = (message, from = popup) => new Promise(resolve => onMessage.invoke(message, from, resolve));
  const connect = async tabId => {
    activeTab = tabId;
    for (const tab of pages.values()) tab.active = tab.id === tabId;
    const pending = send({ kind: 'rebind' });
    await tick();
    const hello = await send({ kind: 'hello', chat_id: pinOf(pages.get(tabId).url) }, sender(tabId));
    return { reply: await pending, hello };
  };
  const candidate = (tabId, responseId, text) => {
    const pin = pinOf(pages.get(tabId).url);
    const channel = (state.channels || {})[pin] || {};
    const now = Date.now();
    return send({
      kind: 'candidate',
      binding_id: channel.bindingId,
      binding_epoch: channel.bindingEpoch,
      event: {
        chat_id: pin, response_id: responseId, anchor_id: 'anchor-' + responseId,
        text, complete: true, transition: 'streaming_to_complete',
        completed_at_ms: now - 900,
      },
    }, sender(tabId));
  };
  const poll = (tabId, scope) => send({
    kind: 'return_poll', insert_guard: true,
    scope: scope || scopeOf(state, tabId, pages),
  }, sender(tabId));
  return { pages, state, send, connect, candidate, poll, sender,
    listeners: {
      update: (...args) => chrome.tabs.onUpdated.invoke(...args),
      remove: (...args) => chrome.tabs.onRemoved.invoke(...args),
      startup: () => chrome.runtime.onStartup.invoke(),
    } };
}

function scopeOf(state, tabId, pages) {
  const pin = pinOf(pages.get(tabId).url);
  const channel = (state.channels || {})[pin] || {};
  return {
    pin: channel.pin || pin, binding_id: channel.bindingId,
    document_id: channel.documentId || pages.get(tabId).documentId,
    binding_epoch: channel.bindingEpoch,
  };
}

async function settled(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('no reply from worker')), 8000);
    })]);
  } finally { clearTimeout(timer); }
}

async function waitOffer(rig, tabId, scope, secret, timeout = 12000) {
  const end = Date.now() + timeout;
  let last = null;
  while (Date.now() < end) {
    last = await settled(rig.poll(tabId, scope));
    if (last?.ok && last.offer && String(last.offer.payload || '').includes(secret)) return last;
    await new Promise(resolve => setTimeout(resolve, 80));
  }
  throw Error('offer_timeout:' + JSON.stringify(last));
}

(async () => {
  if (!CONFIG) throw Error('BRIDGE_CONFIG missing');

  const rig = makeWorker();
  const a = await rig.connect(1);
  const b = await rig.connect(2);
  assert.equal(a.hello.ok, true, a.hello.error);
  assert.equal(b.hello.ok, true, b.hello.error);
  assert.equal((await settled(rig.candidate(1, 'retA', TASK_A))).ok, true);
  assert.equal((await settled(rig.candidate(2, 'retB', TASK_B))).ok, true);

  const pollA = await waitOffer(rig, 1, a.hello.scope, SECRET_A);
  const pollB = await waitOffer(rig, 2, b.hello.scope, SECRET_B);
  assert.equal(JSON.stringify(pollA).includes(SECRET_B), false);
  assert.equal(JSON.stringify(pollB).includes(SECRET_A), false);
  console.log('host independent offers: PASS');

  const stolen = await settled(rig.poll(1, b.hello.scope));
  assert.equal(stolen.ok, false);
  assert.equal(JSON.stringify(stolen).includes(SECRET_A), false);
  assert.equal(JSON.stringify(stolen).includes(SECRET_B), false);
  const mixed = await settled(rig.send({
    kind: 'return_prepare', scope: a.hello.scope,
    item_id: pollB.offer.item_id, binding_id: pollB.offer.binding_id,
    grant: pollB.offer.grant, payload_sha256: pollB.offer.payload_sha256,
  }, rig.sender(1)));
  assert.equal(mixed.ok, false);
  assert.equal(JSON.stringify(mixed).includes(SECRET_B), false);
  console.log('host cross delivery refused: PASS');

  const step = (tabId, scope, offer, kind, extra = {}) => settled(rig.send({
    kind, scope, item_id: offer.item_id, binding_id: offer.binding_id,
    grant: offer.grant, payload_sha256: offer.payload_sha256, ...extra,
  }, rig.sender(tabId)));
  assert.equal((await step(2, b.hello.scope, pollB.offer, 'return_prepare')).prepared, true);
  assert.equal((await step(2, b.hello.scope, pollB.offer, 'return_commit')).committed, true);
  assert.equal((await step(2, b.hello.scope, pollB.offer, 'return_ack',
    { outcome: 'sent', turn_id: 'turn-b' })).recorded, true);
  assert.equal((await step(1, a.hello.scope, pollA.offer, 'return_prepare')).prepared, true);
  assert.equal((await step(1, a.hello.scope, pollA.offer, 'return_commit')).committed, true);
  const lost = await step(1, a.hello.scope, pollA.offer, 'return_ack',
    { outcome: 'uncertain', turn_id: '', reason: 'receipt_lost' });
  assert.equal(lost.ok, true, lost.error);
  const againA = await settled(rig.poll(1, a.hello.scope));
  assert.equal(againA.ok, true, againA.error);
  assert.equal(againA.offer, null);
  console.log('host ack and lost confirmation: PASS');

  const first = makeWorker();
  assert.equal((await first.connect(1)).hello.ok, true);
  assert.equal((await first.connect(2)).hello.ok, true);
  const restarted = makeWorker({
    local: { watchPins: [PIN_A, PIN_B] },
    session: { channels: first.state.channels },
  });
  await restarted.listeners.startup();
  await tick();
  const stale = await settled(restarted.poll(1, {
    pin: PIN_A, binding_id: a.hello.scope.binding_id,
    document_id: 'doc-a', binding_epoch: a.hello.scope.binding_epoch,
  }));
  assert.equal(stale.ok, false);
  const helloA = await settled(restarted.send({ kind: 'hello', chat_id: PIN_A }, restarted.sender(1)));
  const helloB = await settled(restarted.send({ kind: 'hello', chat_id: PIN_B }, restarted.sender(2)));
  assert.equal(helloA.ok, true, helloA.error);
  assert.equal(helloB.ok, true, helloB.error);
  const afterB = await settled(restarted.poll(2, helloB.scope));
  assert.equal(afterB.ok, true, afterB.error);
  console.log('host worker restart: PASS');

  const spa = makeWorker();
  const spaA = await spa.connect(1);
  const spaB = await spa.connect(2);
  const staleSender = { ...spa.sender(1) };
  spa.pages.get(1).url = urlOf(PIN_C);
  spa.pages.get(1).documentId = 'doc-c';
  await spa.listeners.update(1, { url: urlOf(PIN_C) });
  await tick();
  const late = await settled(spa.send({
    kind: 'return_poll', insert_guard: true, scope: spaA.hello.scope,
  }, staleSender));
  assert.equal(late.ok, false);
  const keepB = await settled(spa.poll(2, spaB.hello.scope));
  assert.equal(keepB.ok, true, keepB.error);
  console.log('host SPA A keeps B: PASS');

  await rig.listeners.remove(1);
  await tick();
  const closed = await settled(rig.poll(1, a.hello.scope));
  assert.equal(closed.ok, false);
  console.log('host close A refuses A: PASS');

  console.log('MULTICHAT.06.1-C host return: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
