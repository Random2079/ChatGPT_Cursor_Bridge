// MULTICHAT.06.2-A — popup connect/status/disconnect of the current isolated conversation.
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
  const tabStops = [];
  const owners = new Map();
  const leases = new Map();
  const registered = new Set([PIN_A, PIN_B]);
  const bindings = new Map([[PIN_A, 'bind-a'], [PIN_B, 'bind-b']]);
  const settings = new Map([
    [PIN_A, { auto_send: 'on', auto_return: 'disarmed' }],
    [PIN_B, { auto_send: 'disarmed', auto_return: 'on' }],
  ]);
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
          if (request.kind === 'connect_channel') return { ok: false, error: 'isolated_only' };
          return { ok: true };
        }
        if (request.kind === 'rebind') return { ok: false, error: 'isolated_rebind_forbidden' };
        if (request.kind === 'connect_channel') {
          const pin = request.chat_id;
          if (!pin) return { ok: false, error: 'pin_mismatch' };
          registered.add(pin);
          if (!bindings.has(pin)) bindings.set(pin, 'bind-' + pin.slice(0, 4));
          if (!settings.has(pin)) settings.set(pin, { auto_send: 'disarmed', auto_return: 'disarmed' });
          return { ok: true, pin, binding_id: bindings.get(pin), binding_epoch: pin === PIN_A ? 3 : pin === PIN_B ? 5 : 1 };
        }
        if (request.kind === 'hello') {
          const pin = request.chat_id;
          if (!registered.has(pin)) return { ok: false, error: 'channel_missing' };
          const current = owners.get(pin);
          if (current && current.documentId !== request.document_id) {
            return { ok: false, error: 'document_owner_busy' };
          }
          const lease = 'lease-' + pin.slice(0, 4) + '-' + request.document_id + '-' + (leases.size + 1);
          leases.set(pin, lease);
          owners.set(pin, { tabId: request.tab_id, documentId: request.document_id, lease });
          return {
            ok: true, lease, delivery: 'disabled',
            binding_id: bindings.get(pin),
            binding_epoch: pin === PIN_A ? 3 : pin === PIN_B ? 5 : 1,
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
  return {
    pages, calls, tabStops, owners, state, watch, send, connect, activate, sender, popup,
    registered, bindings, settings,
  };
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
  // Connecting B keeps A and its settings; a new pin C is registered explicitly.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    const settingsA = { ...rig.settings.get(PIN_A) };
    const bindA = rig.bindings.get(PIN_A);
    rig.pages.set(3, { id: 3, url: urlOf(PIN_C), documentId: 'doc-c', status: 'complete', active: false });
    const connectedC = await rig.connect(3);
    assert.equal(connectedC.hello.ok, true, connectedC.hello.error);
    assert.equal(rig.owners.has(PIN_A), true);
    assert.equal(rig.owners.has(PIN_C), true);
    assert.equal(rig.tabStops.includes(1), false, 'connecting C must not stop A');
    assert.equal(rig.registered.has(PIN_C), true);
    assert.equal(rig.bindings.get(PIN_A), bindA);
    assert.deepEqual(rig.settings.get(PIN_A), settingsA);
    assert.equal(rig.watch.watchPins.filter(pin => pin === PIN_A).length, 1);
    assert.equal(rig.watch.watchPins.includes(PIN_C), true);
    console.log('independent connect keeps peer: PASS');
  }

  // Reconnect of the current conversation does not duplicate the channel.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    const firstBind = rig.state.channels[PIN_A].bindingId;
    const again = await rig.connect(1);
    assert.equal(again.hello.ok, true, again.hello.error);
    assert.equal(rig.state.channels[PIN_A].bindingId, firstBind);
    assert.equal([...rig.registered].filter(pin => pin === PIN_A).length, 1);
    assert.equal(rig.watch.watchPins.filter(pin => pin === PIN_A).length, 1);
    const connectCalls = rig.calls.filter(item => item.kind === 'connect_channel' && item.chat_id === PIN_A);
    assert.equal(connectCalls.length >= 2, true);
    console.log('reconnect no duplicate: PASS');
  }

  // Popup status describes the current conversation, not the last global event.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    rig.activate(1);
    const statusA = await settled(rig.send({ kind: 'popup_status' }));
    assert.equal(statusA.ok, true, statusA.error);
    assert.equal(statusA.isolated, true);
    assert.equal(statusA.pin, PIN_A);
    assert.equal(statusA.connected, true);
    rig.activate(2);
    const statusB = await settled(rig.send({ kind: 'popup_status' }));
    assert.equal(statusB.connected, true);
    assert.equal(statusB.pin, PIN_B);
    rig.pages.get(1).url = 'https://chatgpt.com/';
    rig.activate(1);
    const unknown = await settled(rig.send({ kind: 'popup_status' }));
    assert.equal(unknown.ok, true);
    assert.equal(unknown.connected, false);
    assert.equal(unknown.error || unknown.reason, 'not_GPT_conversation');
    console.log('current conversation status: PASS');
  }

  // Disconnect current conversation leaves the peer connected and history intent of B.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    assert.equal((await rig.connect(2)).hello.ok, true);
    rig.activate(1);
    const stopped = await settled(rig.send({ kind: 'stop' }));
    assert.equal(stopped.ok, true, stopped.error);
    assert.equal(rig.owners.has(PIN_A), false);
    assert.equal(rig.owners.has(PIN_B), true);
    assert.equal(rig.state.channels[PIN_B].documentId, 'doc-b');
    assert.equal((rig.watch.watchPins || []).includes(PIN_A), false);
    assert.equal((rig.watch.watchPins || []).includes(PIN_B), true);
    assert.equal(rig.tabStops.includes(2), false, 'disconnect A must not stop tab B');
    rig.activate(2);
    const statusB = await settled(rig.send({ kind: 'popup_status' }));
    assert.equal(statusB.connected, true);
    console.log('disconnect current only: PASS');
  }

  // Unconfirmed identity refuses connect and does not register or drop a peer.
  {
    const rig = makeRig({ isolated: true });
    assert.equal((await rig.connect(1)).hello.ok, true);
    rig.pages.set(4, { id: 4, url: 'https://chatgpt.com/', documentId: 'doc-home', status: 'complete', active: false });
    rig.activate(4);
    const pending = rig.send({ kind: 'rebind' });
    const refused = await settled(pending);
    assert.equal(refused.ok, false);
    assert.equal(['not_GPT_conversation', 'source_mismatch_url_pin'].includes(refused.error), true);
    assert.equal(rig.owners.has(PIN_A), true);
    assert.equal(rig.calls.some(item => item.kind === 'connect_channel' && !item.chat_id), false);
    rig.pages.set(3, { id: 3, url: urlOf(PIN_A), documentId: 'doc-dup', status: 'complete', active: false });
    const dup = await rig.connect(3);
    assert.equal(dup.hello.ok, false);
    assert.equal(dup.reply.ok, false);
    assert.equal(rig.owners.get(PIN_A).documentId, 'doc-a');
    console.log('unconfirmed identity refused: PASS');
  }

  // Default single-channel: stop still turns observation off globally; connect B replaces A.
  {
    const rig = makeRig({ isolated: false });
    assert.equal((await rig.connect(1)).hello.ok, true);
    const second = await rig.connect(2);
    assert.equal(second.hello.ok, true, second.hello.error);
    assert.equal(rig.state.session.pin, PIN_B);
    assert.equal(rig.tabStops.includes(1), true);
    const stopped = await settled(rig.send({ kind: 'stop' }));
    assert.equal(stopped.ok, true, stopped.error);
    assert.equal(rig.watch.watch?.enabled, false);
    assert.equal(rig.calls.some(item => item.kind === 'connect_channel'), false);
    console.log('single-channel mode preserved: PASS');
  }

  console.log('MULTICHAT.06.2-A popup connect: PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
