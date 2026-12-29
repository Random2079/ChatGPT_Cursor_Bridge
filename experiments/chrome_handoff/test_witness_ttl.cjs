// M9.13.7: a witness id handed to a running Tracker must not outlive the TTL,
// even when the row completes after 10 minutes without another hello.
const assert=require('node:assert/strict');
const path=require('node:path'),fs=require('node:fs');
const {Tracker}=require('./extension/core.js');

const pin='0000c003-0000-4000-8000-00000000c003';
const command='@bridge\nbridge: list_agents\n@endbridge';
const row=(id,state='complete',text=command)=>({id,role:'assistant',state,text});
const old=row('old','complete','Обычный ответ без команды');
const snap=(rows,busy=false)=>({ok:true,pin,rows,busy,atLatest:true});
const TTL=10*60*1000;
const t0=1797950000000;

// The witnessed row is absent at seed and appears complete well after the TTL.
{
  const t=new Tracker(pin);
  t.seed(snap([old]),[{id:'late',at:t0}],t0);
  assert.equal(t.update(snap([old]),t0+1000).length,0);
  const events=t.update(snap([old,row('late','complete',command)]),t0+TTL+60000);
  assert.equal(events.length,0,'an expired witness must not emit without a fresh hello');
  assert.equal(t.lastNote.reason,'no_streaming_seen',t.lastNote.reason);
}

// The same row completes just inside the TTL and still emits exactly once.
{
  const t=new Tracker(pin);
  t.seed(snap([old]),[{id:'late',at:t0}],t0);
  t.update(snap([old,row('late','complete',command)]),t0+TTL-60000);
  const events=t.update(snap([old,row('late','complete',command)]),t0+TTL-59000);
  assert.equal(events.length,1,'a fresh witness must still emit');
  assert.equal(events[0].response_id,'late');
}

// Witnessed anchor row that stays complete past the TTL is history again.
{
  const t=new Tracker(pin);
  t.seed(snap([old,row('anchorish','complete',command)]),[{id:'anchorish',at:t0}],t0);
  const events=t.update(snap([old,row('anchorish','complete',command)]),t0+TTL+60000);
  assert.equal(events.length,0,'expired anchor witness must not emit');
}

// Plain id list stays backwards compatible and never expires (worker already filtered).
{
  const t=new Tracker(pin);
  t.seed(snap([old]),['late']);
  t.update(snap([old,row('late','complete',command)]),t0);
  const events=t.update(snap([old,row('late','complete',command)]),t0+300);
  assert.equal(events.length,1,'a bare id list keeps the previous behaviour');
}

console.log('Witness TTL inside a running Tracker: PASS');
