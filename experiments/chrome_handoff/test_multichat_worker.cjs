// MULTICHAT.06.1 — isolated worker observation of two independent conversations.
// Real worker.js in a VM. Native host is scripted. No Chrome, no user profile,
// no chatgpt.com session and no installed extension.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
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

function makeRig({ isolated = true, tabs, local, session } = {}) {
  const calls = [];
  const injected = [];
  const tabStops = [];
  const owners = new Map();
  const leases = new Map();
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
      id: 'bridge', getURL: name => 'chrome-extension://bridge/' + name,
      onMessage, onStartup: event(),
      sendNativeMessage: async (_, request) => {
        calls.push(request);
        if (request.kind === 'channel_registry') {
          return { ok: true, mode: isolated ? 'isolated' : 'single' };
        }
        if (!isolated) {
          if (request.kind === 'rebind') return { ok: true, pin: request.chat_id };
          if (request.kind === 'hello') {
            return { ok: true, lease: 'single-' + request.document_id, binding_id: 'single', delivery: 'disabled' };
          }
          if (request.kind === 'stop') return { ok: true };
          return { ok: true };
        }
        if (request.kind === 'rebind') return { ok: false, error: 'isolated_rebind_forbidden' };
        if (request.kind === 'hello') {
          const pin = request.chat_id;
          const current = owners.get(pin);
          if (current && current.documentId !== request.document_id) {
            return { ok: false, error: 'document_owner_busy' };
          }
          const lease = 'lease-' + pin.slice(0, 4) + '-' + request.document_id + '-' + (leases.size + 1);
          leases.set(pin, lease);
          owners.set(pin, { tabId: request.tab_id, documentId: request.document_id, lease });
          return {
            ok: true, lease, delivery: 'disabled',
            binding_id: pin === PIN_A ? 'bind-a' : 'bind-b',
            binding_epoch: pin === PIN_A ? 3 : 5,
          };
        }
        if (request.kind === 'stop') {
          const pin = request.chat_id;
          const current = owners.get(pin);
          if (!current || current.lease !== request.lease || current.documentId !== request.document_id) {
            return { ok: false, error: 'lease_stale' };
          }
          owners.delete(pin);
          leases.delete(pin);
          return { ok: true, delivery: 'disabled' };
        }
        if (request.kind === 'observe_document') {
          for (const [pin, owner] of owners) {
            if (owner.documentId === request.document_id && pin !== request.chat_id) owners.delete(pin);
          }
          return { ok: true };
        }
        return { ok: true };
      },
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
      sendMessage: async (id, message) => {
        if (message?.kind === 'stop') tabStops.push(id);
        if (message?.kind === 'ping') return { ok: true };
        return { ok: true };
      },
    },
    scripting: {
      executeScript: async request => {
        injected.push(request);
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
  const popup = { id: 'bridge', url: chrome.runtime.getURL('popup.html') };
  const sender = (tabId) => {
    const tab = pages.get(tabId);
    return { id: 'bridge', tab: { id: tabId }, url: tab.url, documentId: tab.documentId,
      frameId: 0, documentLifecycle: 'active' };
  };
  const send = (message, from = popup) => new Promise(resolve => onMessage.invoke(message, from, resolve));
  const connect = async tabId => {
    activeTab = tabId;
    for (const tab of pages.values()) tab.active = tab.id === tabId;
    const pending = send({ kind: 'rebind' });
    await tick();
    const hello = await send({ kind: 'hello', chat_id: pinOf(pages.get(tabId).url) }, sender(tabId));
    const reply = await pending;
    return { reply, hello };
  };
  return { chrome, pages, calls, injected, tabStops, owners, state, watch, send, connect, sender, popup,
    listeners: { update: (...args) => chrome.tabs.onUpdated.invoke(...args),
      remove: (...args) => chrome.tabs.onRemoved.invoke(...args),
      startup: () => chrome.runtime.onStartup.invoke(),
      alarm: () => chrome.alarms.onAlarm.invoke({ name: 'bridge-resume' }) } };
}

async function settled(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('no reply from worker')), 600);
    })]);
  } finally { clearTimeout(timer); }
}

(async () => {
  // Default single-channel: connecting B still replaces A.
  {
    const rig = makeRig({ isolated: false });
    const first = await rig.connect(1);
    assert.equal(first.hello.ok, true);
    const second = await rig.connect(2);
    assert.equal(second.hello.ok, true);
    assert.equal(rig.state.selected.tabId, 2);
    assert.equal(rig.state.session.pin, PIN_B);
    assert.equal(rig.tabStops.includes(1), true, 'single-channel connect must stop the previous tab');
    console.log('default single-channel replace: PASS');
  }

  // Two isolated connections: B must not disconnect A.
  {
    const rig = makeRig({ isolated: true });
    const first = await rig.connect(1);
    assert.equal(first.hello.ok, true, first.hello.error);
    const second = await rig.connect(2);
    assert.equal(second.hello.ok, true, second.hello.error);
    assert.equal(rig.owners.has(PIN_A), true);
    assert.equal(rig.owners.has(PIN_B), true);
    assert.equal(rig.tabStops.includes(1), false, 'connecting B must not stop tab A');
    const channels = rig.state.channels || {};
    assert.equal(channels[PIN_A].documentId, 'doc-a');
    assert.equal(channels[PIN_B].documentId, 'doc-b');
    assert.equal(typeof channels[PIN_A].lease, 'string');
    assert.equal(typeof channels[PIN_B].lease, 'string');
    console.log('two isolated connections: PASS');
  }

  // Independent disconnect of A leaves B.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    await rig.listeners.remove(1);
    await tick();
    assert.equal(rig.owners.has(PIN_A), false);
    assert.equal(rig.owners.has(PIN_B), true);
    assert.equal(rig.state.channels[PIN_B].documentId, 'doc-b');
    console.log('independent disconnect: PASS');
  }

  // SPA: tab A leaves to an unregistered pin. A is released, B stays, C is not claimed.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    rig.pages.get(1).url = urlOf(PIN_C);
    rig.pages.get(1).documentId = 'doc-a';
    await rig.listeners.update(1, { url: urlOf(PIN_C) });
    await tick();
    assert.equal(rig.owners.has(PIN_A), false);
    assert.equal(rig.owners.has(PIN_B), true);
    assert.equal(rig.owners.has(PIN_C), false);
    console.log('SPA leave without neighbor claim: PASS');
  }

  // Reload A: new document, B untouched, stale A document rejected.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    const staleSender = { ...rig.sender(1) };
    await rig.listeners.update(1, { status: 'loading' });
    await tick();
    rig.pages.get(1).documentId = 'doc-a2';
    await rig.listeners.update(1, { status: 'complete' });
    await tick();
    const stale = await settled(rig.send({ kind: 'hello', chat_id: PIN_A }, staleSender));
    assert.equal(stale.ok, false);
    const fresh = await settled(rig.send({ kind: 'hello', chat_id: PIN_A }, rig.sender(1)));
    assert.equal(fresh.ok, true, fresh.error);
    assert.equal(rig.owners.get(PIN_A).documentId, 'doc-a2');
    assert.equal(rig.owners.get(PIN_B).documentId, 'doc-b');
    console.log('reload and stale document: PASS');
  }

  // Duplicate tab of pin A must not steal the live owner.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    rig.pages.set(3, { id: 3, url: urlOf(PIN_A), documentId: 'doc-dup', status: 'complete', active: false });
    const dup = await rig.connect(3);
    assert.equal(dup.hello.ok, false);
    assert.equal(rig.owners.get(PIN_A).documentId, 'doc-a');
    assert.equal(rig.owners.get(PIN_B).documentId, 'doc-b');
    console.log('duplicate tab refused: PASS');
  }

  // Worker restart restores watch intent and drops stale leases until a fresh hello.
  {
    const local = { watchPins: [PIN_A, PIN_B] };
    const session = {
      channels: {
        [PIN_A]: { pin: PIN_A, tabId: 1, documentId: 'doc-a', lease: 'stale-a', bindingId: 'bind-a', bindingEpoch: 3 },
        [PIN_B]: { pin: PIN_B, tabId: 2, documentId: 'doc-b', lease: 'stale-b', bindingId: 'bind-b', bindingEpoch: 5 },
      },
    };
    const rig = makeRig({ isolated: true, local, session });
    await rig.listeners.startup();
    await tick();
    const restored = rig.state.channels || {};
    assert.notEqual(restored[PIN_A]?.lease, 'stale-a');
    assert.notEqual(restored[PIN_B]?.lease, 'stale-b');
    const helloA = await settled(rig.send({ kind: 'hello', chat_id: PIN_A }, rig.sender(1)));
    const helloB = await settled(rig.send({ kind: 'hello', chat_id: PIN_B }, rig.sender(2)));
    assert.equal(helloA.ok, true, helloA.error);
    assert.equal(helloB.ok, true, helloB.error);
    assert.equal(rig.owners.has(PIN_A) && rig.owners.has(PIN_B), true);
    console.log('worker restart re-hello: PASS');
  }

  // Ambiguous pin with two live tabs is not auto-attached after restart.
  {
    const pages = new Map([
      [1, { id: 1, url: urlOf(PIN_A), documentId: 'doc-a', status: 'complete', active: true }],
      [3, { id: 3, url: urlOf(PIN_A), documentId: 'doc-dup', status: 'complete', active: false }],
      [2, { id: 2, url: urlOf(PIN_B), documentId: 'doc-b', status: 'complete', active: false }],
    ]);
    const rig = makeRig({ isolated: true, tabs: pages, local: { watchPins: [PIN_A, PIN_B] } });
    await rig.listeners.startup();
    await tick();
    assert.equal(rig.owners.has(PIN_A), false, 'ambiguous identity must not auto-transfer');
    const helloB = await settled(rig.send({ kind: 'hello', chat_id: PIN_B }, rig.sender(2)));
    assert.equal(helloB.ok, true, helloB.error);
    console.log('ambiguous pin fail-closed: PASS');
  }

  // Alarm refresh issues a new lease for live documents without dropping the peer.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    const leaseA = rig.state.channels[PIN_A].lease;
    const leaseB = rig.state.channels[PIN_B].lease;
    await rig.listeners.alarm();
    await tick();
    const helloA = await settled(rig.send({ kind: 'hello', chat_id: PIN_A }, rig.sender(1)));
    const helloB = await settled(rig.send({ kind: 'hello', chat_id: PIN_B }, rig.sender(2)));
    assert.equal(helloA.ok, true, helloA.error);
    assert.equal(helloB.ok, true, helloB.error);
    assert.notEqual(rig.state.channels[PIN_A].lease, leaseA);
    assert.notEqual(rig.state.channels[PIN_B].lease, leaseB);
    assert.equal(rig.owners.has(PIN_A) && rig.owners.has(PIN_B), true);
    console.log('lease refresh: PASS');
  }

  console.log('MULTICHAT.06.1 worker observation: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
