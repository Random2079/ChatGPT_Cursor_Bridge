// MULTICHAT.06.1-C — isolated worker return to the originating conversation.
// Real worker.js in a VM. Scripted native host. No Chrome, no user profile,
// no installed extension, no live Send.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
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
const BIND_A = 'bind-a';
const BIND_B = 'bind-b';
const SECRET_A = 'secret-result-alpha-only';
const SECRET_B = 'secret-result-beta-only';
const urlOf = pin => 'https://chatgpt.com/c/' + pin;
const event = () => ({ addListener(fn) { this.invoke = fn; } });
const tick = () => new Promise(resolve => setImmediate(resolve));
const timers = { setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 40)), clearTimeout };
const sha = text => createHash('sha256').update(text).digest('hex');
const offerOf = (binding, item, text) => ({
  item_id: item, binding_id: binding, binding_epoch: binding === BIND_A ? 3 : 5,
  payload: text, payload_sha256: sha(text), grant: (binding === BIND_A ? 'a' : 'b').repeat(64),
});

function makeRig({ isolated = true, tabs, local, session, delayA = 0 } = {}) {
  const calls = [];
  const ticks = [];
  const owners = new Map();
  const leases = new Map();
  const prepared = new Set();
  const committed = new Set();
  const acked = new Set();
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
      id: 'a'.repeat(32), getURL: name => 'chrome-extension://' + 'a'.repeat(32) + '/' + name,
      onMessage, onStartup: event(),
      sendNativeMessage: async (_, request) => {
        calls.push(request);
        if (request.kind === 'channel_registry') {
          return { ok: true, mode: isolated ? 'isolated' : 'single' };
        }
        if (!isolated) {
          if (request.kind === 'rebind') return { ok: true, pin: request.chat_id };
          if (request.kind === 'hello') {
            return { ok: true, lease: 'single-' + request.document_id, binding_id: 'single',
              binding_epoch: 1, delivery: 'disabled' };
          }
          if (request.kind === 'return_poll') {
            return { ok: true, offer: { ...offerOf('single', 'item-single', SECRET_A), binding_epoch: 1 } };
          }
          return { ok: true };
        }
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
            binding_id: pin === PIN_A ? BIND_A : BIND_B,
            binding_epoch: pin === PIN_A ? 3 : 5,
          };
        }
        if (request.kind === 'stop') {
          const current = owners.get(request.chat_id);
          if (!current || current.lease !== request.lease) return { ok: false, error: 'lease_stale' };
          owners.delete(request.chat_id);
          leases.delete(request.chat_id);
          return { ok: true };
        }
        if (request.kind === 'observe_document') return { ok: true };
        if (request.kind === 'return_poll') {
          if (request.binding_id === BIND_A && delayA) {
            await new Promise(resolve => setTimeout(resolve, delayA));
          }
          const owner = [...owners.values()].find(row => row.lease === request.lease);
          if (!owner || owner.documentId !== request.document_id) {
            return { ok: false, error: 'return_source_unverified' };
          }
          if (request.binding_id === BIND_A) return { ok: true, offer: offerOf(BIND_A, 'item-a', SECRET_A) };
          if (request.binding_id === BIND_B) return { ok: true, offer: offerOf(BIND_B, 'item-b', SECRET_B) };
          return { ok: false, error: 'return_source_unverified' };
        }
        if (request.kind === 'return_chunk') {
          if (request.binding_id === BIND_A && request.grant === 'b'.repeat(64)) {
            return { ok: false, error: 'return_grant_invalid' };
          }
          if (request.binding_id === BIND_B && request.grant === 'a'.repeat(64)) {
            return { ok: false, error: 'return_grant_invalid' };
          }
          return { ok: true, data: 'QQ==', index: request.index, total: 1, final: true };
        }
        if (request.kind === 'return_prepare') {
          prepared.add(request.item_id);
          return { ok: true, prepared: true, item_id: request.item_id };
        }
        if (request.kind === 'return_commit') {
          if (!prepared.has(request.item_id)) return { ok: false, error: 'return_grant_invalid' };
          committed.add(request.item_id);
          return { ok: true, committed: true, item_id: request.item_id, send_before_ms: Date.now() + 5000 };
        }
        if (request.kind === 'return_ack') {
          acked.add(request.item_id);
          return { ok: true, recorded: true };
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
        return all;
      },
      get: async id => {
        const tab = pages.get(id);
        if (!tab) throw Error('missing_tab');
        return tab;
      },
      sendMessage: async (id, message) => {
        if (message?.kind === 'ping') return { ok: true };
        if (message?.kind === 'return_tick' || message?.kind === 'return_cancel') {
          ticks.push({ tabId: id, kind: message.kind, scope: message.scope });
        }
        return { ok: true };
      },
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
  const poll = (tabId, scope) => send({
    kind: 'return_poll', insert_guard: true, scope: scope || returnScopeOf(state, tabId, pages),
  }, sender(tabId));
  return { pages, state, watch, send, connect, poll, sender, calls, ticks, prepared, committed, acked,
    listeners: {
      update: (...args) => chrome.tabs.onUpdated.invoke(...args),
      remove: (...args) => chrome.tabs.onRemoved.invoke(...args),
      startup: () => chrome.runtime.onStartup.invoke(),
      alarm: () => chrome.alarms.onAlarm.invoke({ name: 'bridge-resume' }),
    } };
}

function returnScopeOf(state, tabId, pages) {
  const pin = pinOf(pages.get(tabId).url);
  const channel = (state.channels || {})[pin] || state.session || {};
  return {
    pin: channel.pin || pin,
    binding_id: channel.bindingId,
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

(async () => {
  {
    const rig = makeRig();
    const a = await rig.connect(1);
    const b = await rig.connect(2);
    assert.equal(a.hello.ok, true, a.hello.error);
    assert.equal(b.hello.ok, true, b.hello.error);
    const pollA = await settled(rig.poll(1, a.hello.scope));
    const pollB = await settled(rig.poll(2, b.hello.scope));
    assert.equal(pollA.ok, true, pollA.error);
    assert.equal(pollB.ok, true, pollB.error);
    assert.equal(pollA.offer.payload, SECRET_A);
    assert.equal(pollB.offer.payload, SECRET_B);
    assert.equal(JSON.stringify(pollA).includes(SECRET_B), false);
    assert.equal(JSON.stringify(pollB).includes(SECRET_A), false);
    const nativeA = rig.calls.filter(call => call.kind === 'return_poll' && call.binding_id === BIND_A);
    const nativeB = rig.calls.filter(call => call.kind === 'return_poll' && call.binding_id === BIND_B);
    assert.equal(nativeA.length, 1);
    assert.equal(nativeB.length, 1);
    assert.equal(nativeA[0].chat_id, PIN_A);
    assert.equal(nativeB[0].chat_id, PIN_B);
    console.log('independent poll A/B: PASS');
  }

  {
    const rig = makeRig({ delayA: 15 });
    const a = await rig.connect(1);
    const b = await rig.connect(2);
    const pendingA = settled(rig.poll(1, a.hello.scope));
    const pollB = await settled(rig.poll(2, b.hello.scope));
    const pollA = await pendingA;
    assert.equal(pollA.ok, true, pollA.error);
    assert.equal(pollB.ok, true, pollB.error);
    assert.equal(pollB.offer.payload, SECRET_B);
    console.log('slow A poll does not block B: PASS');
  }

  {
    const rig = makeRig();
    const a = await rig.connect(1);
    const b = await rig.connect(2);
    const stolen = await settled(rig.poll(1, b.hello.scope));
    assert.equal(stolen.ok, false);
    assert.equal(stolen.error, 'return_source_changed');
    assert.equal(JSON.stringify(stolen).includes(SECRET_A), false);
    assert.equal(JSON.stringify(stolen).includes(SECRET_B), false);
    const mixed = await settled(rig.send({
      kind: 'return_prepare', scope: a.hello.scope,
      item_id: 'item-b', binding_id: BIND_B, grant: 'b'.repeat(64), payload_sha256: sha(SECRET_B),
    }, rig.sender(1)));
    assert.equal(mixed.ok, false);
    assert.equal(JSON.stringify(mixed).includes(SECRET_B), false);
    const chunk = await settled(rig.send({
      kind: 'return_chunk', scope: a.hello.scope, item_id: 'item-a',
      binding_id: BIND_A, grant: 'b'.repeat(64), payload_sha256: sha(SECRET_A),
      attachment: 0, index: 0,
    }, rig.sender(1)));
    assert.equal(chunk.ok, false);
    const pollB = await settled(rig.poll(2, b.hello.scope));
    assert.equal(pollB.ok, true, pollB.error);
    assert.equal(pollB.offer.payload, SECRET_B);
    console.log('cross delivery refused: PASS');
  }

  {
    const rig = makeRig();
    const a = await rig.connect(1);
    const b = await rig.connect(2);
    const offerA = (await settled(rig.poll(1, a.hello.scope))).offer;
    const offerB = (await settled(rig.poll(2, b.hello.scope))).offer;
    const step = (tabId, scope, offer, kind, extra = {}) => settled(rig.send({
      kind, scope, item_id: offer.item_id, binding_id: offer.binding_id,
      grant: offer.grant, payload_sha256: offer.payload_sha256, ...extra,
    }, rig.sender(tabId)));
    assert.equal((await step(1, a.hello.scope, offerA, 'return_prepare')).prepared, true);
    assert.equal((await step(2, b.hello.scope, offerB, 'return_prepare')).prepared, true);
    assert.equal((await step(1, a.hello.scope, offerA, 'return_commit')).committed, true);
    assert.equal((await step(2, b.hello.scope, offerB, 'return_commit')).committed, true);
    assert.equal((await step(1, a.hello.scope, offerA, 'return_ack',
      { outcome: 'sent', turn_id: 'turn-a' })).recorded, true);
    const lost = await settled(rig.send({
      kind: 'return_ack', scope: b.hello.scope, item_id: offerB.item_id,
      binding_id: offerB.binding_id, grant: offerB.grant, payload_sha256: offerB.payload_sha256,
      outcome: 'uncertain', turn_id: '', reason: 'receipt_lost',
    }, rig.sender(2)));
    assert.equal(lost.ok, true);
    const againB = await settled(rig.poll(2, b.hello.scope));
    assert.equal(againB.ok, true, againB.error);
    console.log('prepare commit ack isolated: PASS');
  }

  {
    const rig = makeRig();
    await rig.connect(1);
    const b = await rig.connect(2);
    await rig.listeners.remove(1);
    await tick();
    const lateA = await settled(rig.poll(1, {
      pin: PIN_A, binding_id: BIND_A, document_id: 'doc-a', binding_epoch: 3,
    }));
    assert.equal(lateA.ok, false);
    const pollB = await settled(rig.poll(2, b.hello.scope));
    assert.equal(pollB.ok, true, pollB.error);
    assert.equal(pollB.offer.payload, SECRET_B);
    console.log('close A keeps B return: PASS');
  }

  {
    const first = makeRig();
    await first.connect(1);
    await first.connect(2);
    const local = { watchPins: [PIN_A, PIN_B] };
    const session = { channels: first.state.channels };
    const restarted = makeRig({ local, session });
    await restarted.listeners.startup();
    await tick();
    const stale = await settled(restarted.poll(1, {
      pin: PIN_A, binding_id: BIND_A, document_id: 'doc-a', binding_epoch: 3,
    }));
    assert.equal(stale.ok, false);
    const a = await settled(restarted.send({ kind: 'hello', chat_id: PIN_A }, restarted.sender(1)));
    const b = await settled(restarted.send({ kind: 'hello', chat_id: PIN_B }, restarted.sender(2)));
    assert.equal(a.ok, true, a.error);
    assert.equal(b.ok, true, b.error);
    const pollA = await settled(restarted.poll(1, a.scope));
    const pollB = await settled(restarted.poll(2, b.scope));
    assert.equal(pollA.ok, true, pollA.error);
    assert.equal(pollB.ok, true, pollB.error);
    console.log('worker restart re-hello return: PASS');
  }

  {
    const rig = makeRig();
    const a = await rig.connect(1);
    const b = await rig.connect(2);
    const staleSender = { ...rig.sender(1) };
    rig.pages.get(1).url = urlOf(PIN_C);
    rig.pages.get(1).documentId = 'doc-c';
    await rig.listeners.update(1, { url: urlOf(PIN_C) });
    await tick();
    const late = await settled(rig.send({
      kind: 'return_poll', insert_guard: true, scope: a.hello.scope,
    }, staleSender));
    assert.equal(late.ok, false);
    const pollB = await settled(rig.poll(2, b.hello.scope));
    assert.equal(pollB.ok, true, pollB.error);
    assert.equal(pollB.offer.payload, SECRET_B);
    console.log('SPA A keeps B return: PASS');
  }

  {
    const rig = makeRig({ isolated: false, tabs: new Map([
      [5, { id: 5, url: urlOf(PIN_A), documentId: 'doc', status: 'complete', active: true }],
    ]) });
    const connected = await rig.connect(5);
    const hello = connected.hello;
    assert.equal(hello.ok, true, hello.error);
    const poll = await settled(rig.poll(5, hello.scope));
    assert.equal(poll.ok, true, poll.error);
    console.log('default single-channel return: PASS');
  }

  console.log('MULTICHAT.06.1-C worker return: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
