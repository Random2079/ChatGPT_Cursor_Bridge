// M9.13.8: a witness id must keep its ORIGINAL observation time.
// Re-injection must not refresh it, and a later complete must be rejected.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const chat='0000c021-0000-4000-8000-00000000c021';
const url='https://chatgpt.com/c/'+chat;
const event=()=>({addListener(fn){this.handler=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const storage=data=>({get:async()=>({...data}),set:async fields=>Object.assign(data,fields),
  clear:async()=>{for(const key of Object.keys(data))delete data[key];}});
const T0=1797950000000;
const MIN=60*1000;
const witnessIds=r=>JSON.stringify((r||[]).map(item=>item.id));

async function harness(start){
  const onMessage=event(),nativeCalls=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url,documentId:'doc-a',status:'complete'}]]);
  let binding='binding-1',epoch=3,lease='lease-1',clock=start;
  const now=()=>clock;
  const chrome={
    runtime:{id:'probe',getURL:name=>'chrome-extension://probe/'+name,onMessage,onStartup:event(),
      onInstalled:event(),
      sendNativeMessage:async(_,q)=>{
        nativeCalls.push(q);
        if(q.kind==='hello') return {ok:true,binding_id:binding,binding_epoch:epoch,lease};
        if(q.kind==='candidate') return {ok:true,event_id:nativeCalls.length};
        if(q.kind==='capture_trace') return {ok:true};
        return {ok:true};
      }},
    storage:{session:storage(state),local:storage(local)},
    permissions:{contains:async()=>true},
    tabs:{onUpdated:event(),onRemoved:event(),onActivated:event(),query:async()=>[tabs.get(1)],
      get:async id=>tabs.get(id),sendMessage:async()=>({ok:true})},
    windows:{onFocusChanged:event()},
    alarms:{onAlarm:event(),get:async()=>null,create:async()=>{}},
    webNavigation:{getFrame:async({tabId,frameId,documentId})=>{
      const tab=tabs.get(tabId);
      return tab&&frameId===0&&(!documentId||documentId===tab.documentId)&&
        {url:tab.url,documentId:tab.documentId,documentLifecycle:'active'};
    }},
    scripting:{executeScript:async()=>[{documentId:tabs.get(1).documentId,frameId:0}]}
  };
  const context=vm.createContext({chrome,importScripts(){},console:{debug(){},warn(){},error(){}},
    URL,AbortController,TextEncoder,setTimeout:(fn,ms)=>setTimeout(fn,Math.min(ms,60)),clearTimeout,
    Date:{now},Promise,Number,Set,Map,JSON,
    crypto:{subtle:{digest:async()=>new Uint8Array(32).buffer}}});
  vm.runInContext(read('core.js'),context);
  vm.runInContext(read('capture_trace.js'),context);
  vm.runInContext(read('worker.js'),context);
  const from={id:'probe',tab:{id:1},url,documentId:'doc-a',frameId:0,documentLifecycle:'active'};
  const send=(kind,fields={})=>new Promise(resolve=>onMessage.handler({kind,...fields},from,resolve));

  state.selected={tabId:1,pin:chat,documentId:'doc-a'};
  return {send,state,local,nativeCalls,
    setClock:v=>{clock=v;},getClock:now,
    rotateLease:()=>{lease='lease-'+(Number(lease.split('-')[1])+1);}};
}

async function run(){
  // A. streaming at T0, recovery at T0+9m, complete at T0+11m without new streaming.
  {
    const h=await harness(T0);
    await h.send('hello',{chat_id:chat});
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-a'}});
    h.setClock(T0+9*MIN);
    h.rotateLease();
    const recovered=await h.send('hello',{chat_id:chat});
    assert.equal(witnessIds(recovered.witness),JSON.stringify(['turn-a']),
      'inside the window the id is still offered');
    assert.equal(recovered.witness[0].at,T0,'the id carries its original observation time');
    assert.equal(recovered.witness_at,undefined,
      'a shared witness_at cannot describe per-id ages');
    // No new streaming. The row only completes two minutes past the original TTL.
    h.setClock(T0+11*MIN);
    const stored=h.state.streamWitness;
    const at=stored?.ids?.find(item=>item.id==='turn-a')?.at;
    assert.equal(at,T0,'the original observation time must be preserved, not refreshed');
    assert.equal(JSON.stringify(await (async()=>{
      h.rotateLease();
      return (await h.send('hello',{chat_id:chat})).witness||[];
    })()),'[]','an expired witness must not be offered again');
  }

  // B. Repeated recoveries must not extend the original lifetime.
  {
    const h=await harness(T0);
    await h.send('hello',{chat_id:chat});
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-b'}});
    for(let step=1;step<=3;step++){
      h.setClock(T0+step*3*MIN);
      h.rotateLease();
      const hello=await h.send('hello',{chat_id:chat});
      assert.equal(witnessIds(hello.witness),JSON.stringify(['turn-b']),
        'still inside the original window at +'+(step*3)+'m');
      const at=h.state.streamWitness?.ids?.find(item=>item.id==='turn-b')?.at;
      assert.equal(at,T0,'recovery must not refresh the timestamp');
    }
    h.setClock(T0+11*MIN);
    h.rotateLease();
    const expired=await h.send('hello',{chat_id:chat});
    assert.equal(witnessIds(expired.witness),'[]',
      'three recoveries must not extend the lifetime past ten minutes');
  }

  // C. A second real streaming for the same id refreshes it legitimately.
  {
    const h=await harness(T0);
    await h.send('hello',{chat_id:chat});
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-c'}});
    h.setClock(T0+9*MIN);
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-c'}});
    const at=h.state.streamWitness?.ids?.find(item=>item.id==='turn-c')?.at;
    assert.equal(at,T0+9*MIN,'a fresh streaming observation updates the time');
  }

  // D. Different ids keep their own timestamps.
  {
    const h=await harness(T0);
    await h.send('hello',{chat_id:chat});
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'early'}});
    h.setClock(T0+4*MIN);
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'late'}});
    const ids=h.state.streamWitness?.ids||[];
    assert.equal(ids.find(i=>i.id==='early')?.at,T0);
    assert.equal(ids.find(i=>i.id==='late')?.at,T0+4*MIN);
    h.setClock(T0+11*MIN);
    h.rotateLease();
    const hello=await h.send('hello',{chat_id:chat});
    assert.equal(witnessIds(hello.witness),JSON.stringify(['late']),
      'only the still-fresh id survives');
  }

  // E. The content side must hand each id its own time, not the hello time.
  {
    const core=require('./extension/core.js');
    const pin='0000c003-0000-4000-8000-00000000c003';
    const command='@bridge\nbridge: list_agents\n@endbridge';
    const row=(id,state='complete',text=command)=>({id,role:'assistant',state,text});
    const snap=rows=>({ok:true,pin,rows,busy:false,atLatest:true});
    const t=new core.Tracker(pin);
    t.seed(snap([row('old','complete','обычный')]),
      [{id:'early',at:T0},{id:'late',at:T0+9*MIN}],T0+9*MIN);
    // Both ids are still inside the window at seed time: each keeps its own age.
    assert.equal(t.witnessedAt('early',T0+9*MIN),T0);
    assert.equal(t.witnessedAt('late',T0+9*MIN),T0+9*MIN);
    assert.equal(t.witnessedAt('early',T0+11*MIN),null,'the early id expires on its own clock');
    assert.equal(t.witnessedAt('late',T0+11*MIN),T0+9*MIN,'the late id is still alive');
    t.update(snap([row('old','complete','обычный'),row('early'),row('late')]),T0+9*MIN);
    const events=t.update(snap([row('old','complete','обычный'),row('early'),row('late')]),T0+9*MIN+400);
    assert.equal(events.length,2,'both are fresh at this moment, each emitted once');
    assert.deepEqual(events.map(e=>e.response_id),['early','late']);
  }

  console.log('Witness per-id TTL, no refresh on recovery: PASS');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
