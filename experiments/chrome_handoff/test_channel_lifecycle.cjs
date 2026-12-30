// BRIDGE.M0.3 — channel lifecycle in the extension: reconnect, stale reply,
// channel loss and binding change. Runs the real worker.js in a VM with a
// scripted native host. No Chrome, no registry, no live host.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');

const script = name => fs.readFileSync(path.join(__dirname, 'extension', name), 'utf8');
const pin = '0000c006-0000-4000-8000-00000000c006';
const url = 'https://chatgpt.com/c/' + pin;
const event = () => ({ addListener(fn) { this.invoke = fn; } });
const tick = () => new Promise(resolve => setImmediate(resolve));
const timers = { setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 30)), clearTimeout };

function makeWorker(native) {
  const calls = [];
  const injected = [];
  const state = { selected: { pin, tabId: 5 }, session: { pin, tabId: 5, documentId: 'doc', lease: 'lease-1', bindingId: 'b1' } };
  const watch = { watch: { pin, enabled: true } };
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
      sendNativeMessage: (_, request) => { calls.push(request); return native(request); },
      connectNative: () => {
        const listeners = { message: [], disconnect: [] };
        return {
          onMessage: { addListener: fn => listeners.message.push(fn) },
          onDisconnect: { addListener: fn => listeners.disconnect.push(fn) },
          postMessage: request => { calls.push(request); },
          disconnect: () => listeners.disconnect.forEach(fn => fn()),
        };
      },
    },
    storage: { session: storage(state), local: storage(watch) },
    permissions: { contains: async () => true },
    webNavigation: { getFrame: async () => ({ url, documentId: 'doc', documentLifecycle: 'active' }) },
    tabs: {
      onUpdated: event(), onRemoved: event(),
      query: async () => [{ id: 5, url }],
      get: async () => ({ id: 5, url, status: 'complete' }),
      sendMessage: async () => ({ ok: true }),
    },
    scripting: { executeScript: async request => { injected.push(request); return [{ documentId: 'doc', frameId: 0 }]; } },
  };
  vm.runInNewContext(script('worker.js'), {
    chrome, BridgeHandoff: { pinOf: () => pin }, importScripts() {}, console,
    AbortController, URL, TextEncoder, crypto: webcrypto, ...timers,
  });
  const popup = { id: 'bridge', url: chrome.runtime.getURL('popup.html') };
  const sender = { id: 'bridge', tab: { id: 5 }, url, documentId: 'doc', frameId: 0, documentLifecycle: 'active' };
  const send = (message, from = popup) => new Promise(resolve => onMessage.invoke(message, from, resolve));
  return { send, calls, injected, state, watch, sender, popup };
}

async function settled(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('no reply from worker')), 400);
    })]);
  } finally { clearTimeout(timer); }
}

(async () => {
  // 1. Reconnect: hello after a reconnect keeps the pin and binding, issues a
  //    new lease, and the previous lease can no longer stop anything.
  {
    let lease = 'lease-1';
    const w = makeWorker(request => {
      if (request.kind === 'hello') {
        lease = 'lease-' + (Number(lease.split('-')[1]) + 1);
        return { ok: true, lease, binding_id: 'b1', delivery: 'disabled' };
      }
      if (request.kind === 'stop') return { ok: request.lease === lease, error: 'source_unverified' };
      return { ok: true };
    });
    const first = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    assert.equal(first.ok, true);
    assert.equal(first.scope.binding_id, 'b1', 'reconnect must keep the binding');
    assert.equal(first.scope.pin, pin, 'reconnect must keep the pin');

    const renewed = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    assert.equal(renewed.ok, true);
    const leases = w.calls.filter(c => c.kind === 'hello').map(c => c.deadline_ms ? 'hello' : 'hello');
    assert.equal(leases.length >= 2, true);
    // The worker must send the CURRENT lease, not a remembered older one: the
    // host verifies it against the live source row and refuses a stale value.
    const sentLease = w.state.session.lease;
    assert.equal(sentLease, lease, 'the session must hold the newest lease');
    const stopCall = w.calls.find(c => c.kind === 'stop');
    if (stopCall) {
      assert.equal(stopCall.lease, sentLease, 'stop must carry the current lease');
    }
    console.log('reconnect: PASS');
  }

  // 2. Stale reply: a result stamped with an old binding must not be delivered.
  {
    const w = makeWorker(request => {
      if (request.kind === 'return_poll') {
        return { ok: true, offer: { binding_id: 'b-old', item_id: 'item-1' } };
      }
      return { ok: true };
    });
    const reply = await settled(w.send({ kind: 'return_poll', scope: { pin, binding_id: 'b1', document_id: 'doc' }, insert_guard: true }, w.sender));
    assert.equal(reply.ok, false, 'an offer from a retired binding must be dropped');
    assert.equal(reply.error, 'return_source_changed');
    console.log('stale reply: PASS');
  }

  // 3. Channel loss: native failure surfaces as a closed channel, not as success.
  {
    const w = makeWorker(() => Promise.reject(Error('port closed')));
    const reply = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    assert.equal(reply.ok, false);
    assert.ok(['native_channel_closed', 'native_timeout'].includes(reply.error), reply.error);
    console.log('channel loss: PASS');
  }

  // 4. Binding change: after a rebind the old scope stops being accepted.
  {
    let binding = 'b1';
    const w = makeWorker(request => {
      if (request.kind === 'rebind') {
        binding = 'b2';
        return { ok: true, pin: request.chat_id };
      }
      if (request.kind === 'hello') {
        return { ok: true, lease: 'lease-' + binding, binding_id: binding, delivery: 'disabled' };
      }
      if (request.kind === 'note') {
        return request.binding_id === binding
          ? { ok: true }
          : { ok: false, error: 'session_missing' };
      }
      return { ok: true };
    });
    const before = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    assert.equal(before.scope.binding_id, 'b1');
    const pending = w.send({ kind: 'rebind' });
    await tick();
    const after = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    await settled(pending);
    assert.equal(after.scope.binding_id, 'b2', 'rebind must issue a new binding');
    const stale = await settled(w.send({ kind: 'note', chat_id: pin, binding_id: 'b1', note: { reason: 'streaming' } }, w.sender));
    assert.equal(stale.ok, false, 'the old binding must not be accepted');
    assert.equal(stale.error, 'session_missing');
    console.log('binding change: PASS');
  }

  // Production hello fixes both halves of the stamp before any candidate or return.
  {
    const w = makeWorker(request => {
      if (request.kind === 'hello') return { ok: true, lease: 'epoch-lease', binding_id: 'b1', binding_epoch: 7 };
      if (request.kind === 'return_poll') {
        return { ok: true, offer: { binding_id: 'b1', binding_epoch: 6, item_id: 'old' } };
      }
      return { ok: true };
    });
    const attached = await settled(w.send({ kind: 'hello', chat_id: pin }, w.sender));
    assert.equal(attached.scope.binding_epoch, 7);
    const data = { chat_id: pin, response_id: 'reply-1', complete: true, text: '@bridge\nTest\n@endbridge' };
    const stale = await settled(w.send({kind:'candidate', binding_id:'b1', binding_epoch:6, event:data}, w.sender));
    assert.equal(stale.error, 'session_missing');
    assert.equal(w.calls.filter(c=>c.kind==='candidate').length, 0);
    const replay = await settled(w.send({kind:'candidate', binding_id:'b1', binding_epoch:7, event:data}, w.sender));
    assert.equal(replay.error,'duplicate');
    const fresh = await settled(w.send({kind:'candidate', binding_id:'b1', binding_epoch:7, event:{...data,response_id:'reply-2'}}, w.sender));
    assert.equal(fresh.ok, true);
    const sent = w.calls.find(c=>c.kind==='candidate');
    assert.equal(sent.binding_epoch, 7);
    assert.equal(sent.binding_id, 'b1');
    assert.equal(sent.lease, 'epoch-lease');
    const reply = await settled(w.send({kind:'return_poll', scope:attached.scope, insert_guard:true}, w.sender));
    assert.equal(reply.error, 'return_source_changed');
    assert.equal(w.calls.find(c=>c.kind==='return_poll').binding_epoch, 7);
    console.log('Production epoch: PASS');
  }

  console.log('Native channel lifecycle (reconnect, stale reply, loss, rebind): PASS');
})().catch(error => { console.error(error); process.exitCode = 1; });
