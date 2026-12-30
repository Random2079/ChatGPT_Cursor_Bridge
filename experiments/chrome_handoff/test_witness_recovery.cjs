// M9.13.6: a response observed as in_progress must survive observer re-injection.
// Scenario A: the row is absent at seed and appears complete later.
// Scenario B: the row is already complete and is the last row at seed.
const assert=require('node:assert/strict');
const path=require('node:path'),fs=require('node:fs');
const {Tracker}=require('./extension/core.js');

const pin='0000c003-0000-4000-8000-00000000c003';
const command='@bridge\nbridge: list_agents\n@endbridge';
const row=(id,state='complete',text=command)=>({id,role:'assistant',state,text});
const old=row('old','complete','Обычный ответ без команды');
const snap=(rows,busy=false)=>({ok:true,pin,rows,busy,atLatest:true});

// A. Witnessed row is absent at seed, then appears complete.
{
  const t=new Tracker(pin);
  t.seed(snap([old]),['late']);
  assert.equal(t.update(snap([old]),100).length,0);
  assert.equal(t.update(snap([old,row('late','in_progress',command)],true),200).length,0);
  assert.equal(t.update(snap([old,row('late','complete',command)]),300).length,0);
  const events=t.update(snap([old,row('late','complete',command)]),600);
  assert.equal(events.length,1,'witnessed late row must emit exactly once');
  assert.equal(events[0].response_id,'late');
  assert.equal(t.update(snap([old,row('late','complete',command)]),900).length,0,'no second emit');
}

// B. Witnessed row is already complete and is the last row at seed.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('anchorish','complete',command)]),['anchorish']);
  assert.equal(t.update(snap([old,row('anchorish','complete',command)]),100).length,0);
  const events=t.update(snap([old,row('anchorish','complete',command)]),400);
  assert.equal(events.length,1,'witnessed anchor row must emit exactly once');
  assert.equal(events[0].response_id,'anchorish');
  assert.equal(t.update(snap([old,row('anchorish','complete',command)]),700).length,0);
}

// B2. Witnessed anchor row still needs a real command block.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('plain','complete','Просто ответ')]),['plain']);
  t.update(snap([old,row('plain','complete','Просто ответ')]),100);
  const events=t.update(snap([old,row('plain','complete','Просто ответ')]),400);
  assert.equal(events.length,0,'no command means no event even when witnessed');
  assert.ok(['marker_missing','is_baseline_anchor'].includes(t.lastNote.reason),t.lastNote.reason);
}

// History without witness must stay closed, including a complete last row.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('history','complete',command)]));
  assert.equal(t.update(snap([old,row('history','complete',command)]),100).length,0);
  assert.equal(t.update(snap([old,row('history','complete',command)]),600).length,0);
  assert.equal(t.update(snap([old,row('history','complete',command)]),1200).length,0);
}

// A non-witnessed row that appears complete later is still rejected as history.
{
  const t=new Tracker(pin);
  t.seed(snap([old]));
  t.update(snap([old,row('ghost','complete',command)]),100);
  const events=t.update(snap([old,row('ghost','complete',command)]),600);
  assert.equal(events.length,0,'unwitnessed late complete row must not emit');
  assert.equal(t.lastNote.reason,'no_streaming_seen');
}

// Witness for another chat/alias does not leak into this tracker.
{
  const t=new Tracker(pin);
  t.seed(snap([old]),[]);
  assert.equal(t.witnessed.size,0);
  t.update(snap([old,row('ghost','complete',command)]),100);
  assert.equal(t.update(snap([old,row('ghost','complete',command)]),600).length,0);
}

// seed remains backwards compatible with a single argument.
{
  const t=new Tracker(pin);
  t.seed(snap([old]));
  assert.equal(t.anchor,'old');
  assert.equal(t.witnessed.size,0);
  assert.equal(t.seen.has('old'),true);
}

// An earlier turn cannot become live through hydration, even with a carried proof.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('past'),row('tail')]),[{id:'past',at:10}],20);
  t.update(snap([old,row('past'),row('tail')]),100);
  assert.deepEqual(t.update(snap([old,row('past'),row('tail')]),500),[]);
  t.update(snap([old,row('ghost','in_progress'),row('tail')]),600);
  t.update(snap([old,row('ghost'),row('tail')]),700);
  assert.deepEqual(t.update(snap([old,row('ghost'),row('tail')]),1100),[]);
}
// Cold restart / new document: neither a baseline stream nor a missing ID
// authorizes replay. A subsequent live reply remains eligible.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('baseline','in_progress')]),[]);
  t.update({ok:false,reason:'message_id_missing'},100);
  const history=[old,row('baseline'),row('hydrated')];
  t.update(snap(history),200);
  assert.deepEqual(t.update(snap(history),600),[]);
  t.update(snap([...history,row('fresh','in_progress')]),700);
  t.update(snap([...history,row('fresh')]),800);
  assert.deepEqual(t.update(snap([...history,row('fresh')]),1200).map(e=>e.response_id),['fresh']);
}
console.log('Witness recovery in Tracker: PASS');
