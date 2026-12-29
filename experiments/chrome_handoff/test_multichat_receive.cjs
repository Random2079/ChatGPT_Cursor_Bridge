// MULTICHAT.06.1-B — isolated worker candidates through a real native host.
// Temp registry/inbox only. No executors, no user Chrome, no installed extension.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { spawnSync } = require('node:child_process');
const { webcrypto, createHash } = require('node:crypto');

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
const TASK = '@bridge\ntarget: Helpdesk\ngo\n@endbridge';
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
  const candidate = (tabId, responseId, text = TASK) => {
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
  return { pages, state, watch, send, connect, candidate, sender,
    listeners: {
      update: (...args) => chrome.tabs.onUpdated.invoke(...args),
      remove: (...args) => chrome.tabs.onRemoved.invoke(...args),
      startup: () => chrome.runtime.onStartup.invoke(),
    } };
}

async function settled(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('no reply from worker')), 8000);
    })]);
  } finally { clearTimeout(timer); }
}

(async () => {
  if (!CONFIG) throw Error('BRIDGE_CONFIG missing');

  {
    const rig = makeWorker();
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    const [a, b] = await Promise.all([
      settled(rig.candidate(1, 'respA')),
      settled(rig.candidate(2, 'respB', '@bridge\ntarget: Helpdesk\nother\n@endbridge')),
    ]);
    assert.equal(a.ok, true, a.error);
    assert.equal(b.ok, true, b.error);
    console.log('simultaneous A/B: PASS');
  }

  {
    const rig = makeWorker();
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    const a = await settled(rig.candidate(1, 'same-id', TASK));
    const b = await settled(rig.candidate(2, 'same-id', TASK));
    assert.equal(a.ok, true, a.error);
    assert.equal(b.ok, true, b.error);
    console.log('same text two chats: PASS');
  }

  {
    const rig = makeWorker();
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    assert.equal((await settled(rig.candidate(1, 'dupA'))).ok, true);
    const again = await settled(rig.candidate(1, 'dupA'));
    assert.equal(again.ok, false);
    assert.equal(again.error, 'duplicate');
    const b = await settled(rig.candidate(2, 'keepB'));
    assert.equal(b.ok, true, b.error);
    console.log('repeat reply isolated: PASS');
  }

  {
    const rig = makeWorker();
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    await rig.listeners.remove(1);
    await tick();
    const a = await settled(rig.candidate(1, 'after-close'));
    assert.equal(a.ok, false);
    const b = await settled(rig.candidate(2, 'stillB'));
    assert.equal(b.ok, true, b.error);
    console.log('disconnect A keeps B: PASS');
  }

  {
    const first = makeWorker();
    assert.equal((await first.connect(1)).hello.ok, true);
    assert.equal((await first.connect(2)).hello.ok, true);
    const local = { watchPins: [PIN_A, PIN_B] };
    const session = { channels: first.state.channels };
    const restarted = makeWorker({ local, session });
    await restarted.listeners.startup();
    await tick();
    const stale = await settled(restarted.candidate(1, 'stale-lease'));
    assert.equal(stale.ok, false);
    assert.equal((await settled(restarted.send({ kind: 'hello', chat_id: PIN_A }, restarted.sender(1)))).ok, true);
    assert.equal((await settled(restarted.send({ kind: 'hello', chat_id: PIN_B }, restarted.sender(2)))).ok, true);
    assert.equal((await settled(restarted.candidate(1, 'after-restart-a'))).ok, true);
    assert.equal((await settled(restarted.candidate(2, 'after-restart-b'))).ok, true);
    console.log('worker restart re-hello: PASS');
  }

  {
    const rig = makeWorker();
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    const staleSender = { ...rig.sender(1) };
    await settled(rig.send({
      kind: 'note', chat_id: PIN_A, binding_id: rig.state.channels[PIN_A].bindingId,
      binding_epoch: rig.state.channels[PIN_A].bindingEpoch,
      note: { reason: 'streaming', id: 'genA' },
    }, rig.sender(1)));
    rig.pages.get(1).url = urlOf(PIN_C);
    await rig.listeners.update(1, { url: urlOf(PIN_C) });
    await tick();
    const late = await settled(rig.send({
      kind: 'candidate',
      binding_id: rig.state.channels[PIN_A]?.bindingId,
      binding_epoch: rig.state.channels[PIN_A]?.bindingEpoch,
      event: {
        chat_id: PIN_A, response_id: 'lateA', anchor_id: 'anchor-lateA',
        text: TASK, complete: true, transition: 'streaming_to_complete',
        completed_at_ms: Date.now() - 900,
      },
    }, staleSender));
    assert.equal(late.ok, false);
    const b = await settled(rig.candidate(2, 'during-spa-b'));
    assert.equal(b.ok, true, b.error);
    console.log('SPA during generation: PASS');
  }

  console.log('MULTICHAT.06.1-B worker receive: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
