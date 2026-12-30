// MULTICHAT.06.2-A — popup connect through a real native host.
// Temp registry/inbox only. No executors, no user Chrome, no installed extension.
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
const urlOf = pin => 'https://chatgpt.com/c/' + pin;
const event = () => ({ addListener(fn) { this.invoke = fn; } });
const tick = () => new Promise(resolve => setImmediate(resolve));
const timers = { setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 40)), clearTimeout };
const CONFIG = process.env.BRIDGE_CONFIG;
const PYTHON = process.env.BRIDGE_PYTHON || 'py';
const HOST = path.join(__dirname, 'native_host.py');
const ORIGIN = 'chrome-extension://' + 'a'.repeat(32) + '/';
const STORE = path.join(path.dirname(CONFIG), 'gpt-channels.json');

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

function registry() {
  return JSON.parse(fs.readFileSync(STORE, 'utf8'));
}

function makeWorker({ tabs, local, session } = {}) {
  const state = session || {};
  const watch = local || {};
  const pages = tabs || new Map([
    [1, { id: 1, url: urlOf(PIN_A), documentId: 'doc-a', status: 'complete', active: true }],
    [2, { id: 2, url: urlOf(PIN_B), documentId: 'doc-b', status: 'complete', active: false }],
    [3, { id: 3, url: urlOf(PIN_C), documentId: 'doc-c', status: 'complete', active: false }],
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
      id: 'bridge', getURL: name => 'chrome-extension://bridge/' + name,
      onMessage, onStartup: event(),
      sendNativeMessage: async (_, request) => nativeHost(request),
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
        if (spec?.url) return all;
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
  const activate = tabId => {
    activeTab = tabId;
    for (const tab of pages.values()) tab.active = tab.id === tabId;
  };
  const connect = async tabId => {
    activate(tabId);
    const pending = send({ kind: 'rebind' });
    await tick();
    const hello = await send({ kind: 'hello', chat_id: pinOf(pages.get(tabId).url) }, sender(tabId));
    return { reply: await pending, hello };
  };
  return { pages, state, watch, send, connect, activate };
}

(async () => {
  if (!CONFIG) throw Error('BRIDGE_CONFIG missing');
  const before = registry();
  const channelA = before.channels.find(row => row.pin === PIN_A);
  const channelB = before.channels.find(row => row.pin === PIN_B);
  assert.equal(before.channels.some(row => row.pin === PIN_C), false);

  const rig = makeWorker();
  const first = await rig.connect(1);
  assert.equal(first.hello.ok, true, first.hello.error);
  const second = await rig.connect(2);
  assert.equal(second.hello.ok, true, second.hello.error);
  const third = await rig.connect(3);
  assert.equal(third.hello.ok, true, third.hello.error);
  assert.equal(rig.state.channels[PIN_A].documentId, 'doc-a');
  assert.equal(rig.state.channels[PIN_B].documentId, 'doc-b');
  assert.equal(rig.state.channels[PIN_C].documentId, 'doc-c');

  const afterConnect = registry();
  const pins = afterConnect.channels.map(row => row.pin).sort();
  assert.deepEqual(pins, [PIN_A, PIN_B, PIN_C]);
  assert.equal(afterConnect.channels.filter(row => row.pin === PIN_A).length, 1);
  assert.equal(afterConnect.channels.find(row => row.pin === PIN_A).binding_id, channelA.binding_id);
  assert.equal(afterConnect.channels.find(row => row.pin === PIN_B).binding_id, channelB.binding_id);
  assert.equal(afterConnect.channels.find(row => row.pin === PIN_A).auto_send, channelA.auto_send);
  assert.equal(afterConnect.channels.find(row => row.pin === PIN_A).auto_return, channelA.auto_return);

  rig.activate(1);
  const statusA = await rig.send({ kind: 'popup_status' });
  assert.equal(statusA.ok, true, statusA.error);
  assert.equal(statusA.connected, true);
  assert.equal(statusA.pin, PIN_A);

  const again = await rig.connect(1);
  assert.equal(again.hello.ok, true, again.hello.error);
  const afterReconnect = registry();
  assert.equal(afterReconnect.channels.filter(row => row.pin === PIN_A).length, 1);
  assert.equal(afterReconnect.channels.find(row => row.pin === PIN_A).binding_id, channelA.binding_id);

  rig.activate(3);
  const stopped = await rig.send({ kind: 'stop' });
  assert.equal(stopped.ok, true, stopped.error);
  assert.equal(Boolean(rig.state.channels[PIN_C]?.lease), false);
  assert.equal(rig.state.channels[PIN_A].documentId, 'doc-a');
  assert.equal(rig.state.channels[PIN_B].documentId, 'doc-b');
  const afterStop = registry();
  const keptC = afterStop.channels.find(row => row.pin === PIN_C);
  assert.equal(Boolean(keptC), true);
  assert.equal(keptC.binding_id, afterConnect.channels.find(row => row.pin === PIN_C).binding_id);
  assert.equal(afterStop.channels.find(row => row.pin === PIN_A).state, 'connected');
  assert.equal(afterStop.channels.find(row => row.pin === PIN_B).state, 'connected');

  const home = makeWorker({
    tabs: new Map([
      [4, { id: 4, url: 'https://chatgpt.com/', documentId: 'doc-home', status: 'complete', active: true }],
    ]),
    local: rig.watch,
    session: rig.state,
  });
  const refused = await home.send({ kind: 'rebind' });
  assert.equal(refused.ok, false);
  assert.equal(registry().channels.some(row => row.pin === PIN_C), true);

  console.log('MULTICHAT.06.2-A popup host: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
