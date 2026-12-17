const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = () => fs.readFileSync(require('node:path').join(__dirname, 'extension/capture_trace.js'), 'utf8');

test('diagnostic backup survives worker restart, then flushes only sanitized metadata', async () => {
  const saved = {};
  const storage = {
    async get(key) { return {[key]: structuredClone(saved[key])}; },
    async set(values) { Object.assign(saved, structuredClone(values)); },
  };
  const now = 1760000000000;
  const context = () => {
    const global = {Date, setTimeout: () => 1};
    vm.runInNewContext(source(), global);
    return global.createCaptureTrace;
  };
  const doc = 'abcdef01-4321-4321-8321-123456789abc';
  const old = context()(storage, async () => { throw Error('native_channel_closed'); }, () => now);
  const event = {stage: 'decision', reason: 'snapshot_unproven', cause: 'assistant_state_missing',
    document_id: doc, response_id: 'fallback-turn-0', text: 'secret', lease: 'secret'};
  await Promise.all([old.record(event), old.record(event)]);
  assert.equal(await old.flush(), false);
  assert.equal(JSON.stringify(saved).includes('secret'), false);
  const batches = [];
  const fresh = context()(storage, async batch => { batches.push(batch); return {ok: true}; }, () => now);
  await fresh.flush();
  assert.equal(batches[0].length, 1);
  assert.equal(batches[0][0].response_id, 'fallback-turn-0');
  assert.equal(batches[0][0].cause, 'assistant_state_missing');
  await fresh.flush();
  assert.equal(batches.length, 1);
});

test('tracker traces a fast unseen reply and a long visual candidate without changing capture decisions', () => {
  const {Tracker} = require('./extension/core.js');
  const pin = '12345678-4321-4321-8321-123456789abc';
  const row = (id, state, text) => ({id, role: 'assistant', state, text});
  const old = row('old', 'complete', 'baseline');
  const snapshot = (...turns) => ({ok: true, pin, rows: [old, ...turns]});
  const tracker = new Tracker(pin), notes = [];
  tracker.seed(snapshot());
  const body = '@bridge\ntarget: codex\nvisual: preview\n' + 'Long task. '.repeat(500) + '\n@endbridge';
  const fast = row('fast', 'complete', body);
  assert.equal(tracker.update(snapshot(fast), 1000, notes).length, 0);
  const live = (state, text) => row('live', state, text);
  assert.equal(tracker.update(snapshot(fast, live('in_progress', body.slice(0, 100))), 1100, notes).length, 0);
  assert.equal(tracker.update(snapshot(fast, live('complete', body)), 1200, notes).length, 0);
  assert.equal(tracker.update(snapshot(fast, live('complete', body)), 1550, notes)[0].text, body);
  assert.deepEqual(notes.map(note=>note.reason), ['no_streaming_seen','streaming','stabilizing','emitted']);
});

test('worker attributes an unaccepted answer to its verified document and drains after reload', async t => {
  const pin = '12345678-4321-4321-8321-123456789abc';
  const documentId = 'abcdef01-4321-4321-8321-123456789abc';
  const bindingId = 'a'.repeat(32);
  const session = {selected: {pin, tabId: 1, documentId},
    session: {pin, tabId: 1, documentId, bindingId, lease: 'private'}};
  const local = {}, delivered = [];
  let handler, connected = false;
  const storage = values => ({
    async get(keys) {
      if (typeof keys === 'string') return {[keys]: values[keys]};
      return Object.fromEntries(keys.map(key => [key, values[key]]));
    },
    async set(update) { Object.assign(values, structuredClone(update)); },
  });
  const listener = {addListener() {}};
  const url = 'https://chatgpt.com/c/' + pin;
  const chrome = {
    runtime: {id: 'bridge', onMessage: {addListener(fn) { handler = fn; }}, onStartup: listener,
      getURL: endpoint => 'chrome-extension://bridge/' + endpoint,
      async sendNativeMessage(_host, batch) {
        assert.equal(batch.kind, 'capture_trace');
        if (!connected) throw Error('native channel disconnected');
        delivered.push(...structuredClone(batch.events));
        return {ok: true};
      }},
    tabs: {onUpdated: listener, onRemoved: listener},
    storage: {session: storage(session), local: storage(local)},
    webNavigation: {async getFrame() { return {url, documentId, documentLifecycle: 'active'}; }},
  };
  const start = (directory = path.join(__dirname, 'extension')) => {
    const context = vm.createContext({chrome, URL, AbortController, setTimeout, clearTimeout,
      crypto: require('node:crypto').webcrypto, TextEncoder, console: {debug() {}, warn() {}}});
    const run = name => vm.runInContext(fs.readFileSync(path.join(directory, name), 'utf8'), context);
    context.importScripts = (...files) => files.forEach(run);
    run('worker.js');
    return context;
  };
  const send = (message, doc) => new Promise(resolve => handler(message,
    {id: 'bridge', tab: {id: 1}, frameId: 0, documentId: doc, documentLifecycle: 'active'}, resolve));
  const message = {kind: 'capture_notes', chat_id: pin, binding_id: bindingId,
    notes: [{reason: 'no_streaming_seen', id: 'fallback-turn-0', detail: 'private content'}]};
  const old = start();
  assert.equal((await send(message, 'old-document')).ok, false);
  assert.equal((await send(message, documentId)).ok, true);
  assert.equal(await vm.runInContext('captureTrace.flush()', old), false);
  assert.equal(JSON.stringify(local).includes('private'), false);
  connected = true;
  const rebooted = start();
  assert.equal(await vm.runInContext('captureTrace.flush()', rebooted), true);
  assert.deepEqual(delivered.map(row => row.reason), ['detected', 'no_streaming_seen']);
  assert.equal(delivered[1].document_id, documentId);
  assert.equal(delivered[1].binding_id, bindingId);
  if (process.env.BRIDGE_DIAGNOSTIC_TEST_PACKAGE) {
    await t.test('assembled visual command refusal reaches trace and never reaches inbox', async () => {
      chrome.scripting = {async executeScript() { return [{result: {ok: false, reason: 'marker_missing'}}]; }};
      const pack = start(process.env.BRIDGE_DIAGNOSTIC_TEST_PACKAGE);
      const event = {chat_id: pin, response_id: 'a'.repeat(32), complete: true,
        text: '@bridge\ntarget: codex\nvisual: preview\nTask\n@endbridge'};
      const reply = await send({kind: 'candidate', binding_id: bindingId, event}, documentId);
      assert.equal(reply.error, 'visual_marker_missing');
      assert.equal(await vm.runInContext('captureTrace.flush()', pack), true);
      const rows = delivered.filter(row => row.response_id === event.response_id);
      assert.ok(rows.some(row => row.reason === 'visual_requested'));
      assert.ok(rows.some(row => row.reason === 'capture_visual_error' && row.cause === 'visual_marker_missing'));
      assert.ok(!rows.some(row => row.reason === 'candidate_forwarded'));
    });
  }
});
