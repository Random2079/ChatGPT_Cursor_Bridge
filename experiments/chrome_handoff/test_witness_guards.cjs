// M9.13.7: witness diagnostics must survive the existing capture-trace filters,
// and a stale content script must not witness for a new binding.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const chat='0000c021-0000-4000-8000-00000000c021';
const url='https://chatgpt.com/c/'+chat;
const event=()=>({addListener(fn){this.handler=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const storage=data=>({get:async()=>({...data}),set:async fields=>Object.assign(data,fields),
  clear:async()=>{for(const key of Object.keys(data))delete data[key];}});

// 1. The trace reason list accepts the recovery diagnostic.
async function traceFilter(){
  const pending={};
  const created=vm.createContext({Date,Promise,Number,Set,Map,JSON,
    setTimeout:(fn)=>setTimeout(fn,0),clearTimeout,console:{debug(){}}});
  vm.runInContext(read('capture_trace.js'),created);
  const trace=created.createCaptureTrace(
    {get:async()=>({captureTracePending:[]}),set:async fields=>Object.assign(pending,fields)},
    async()=>{});
  trace.record({stage:'source',reason:'witness_recovered',response_id:'3',at_ms:Date.now()});
  await tick();await tick();
  const rows=pending.captureTracePending||[];
  assert.equal(rows.length,1,'one trace row recorded');
  assert.equal(rows[0].reason,'witness_recovered',
    'witness_recovered must pass the trace filter, not degrade to unexpected_error');
}

// 2. A delayed note from the previous content script cannot witness for a new binding.
async function staleScript(){
  const onMessage=event(),nativeCalls=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url,documentId:'doc-a',status:'complete'}]]);
  let binding='binding-1',epoch=3,lease='lease-1';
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
    Date:{now:()=>1797950000000},Promise,Number,Set,Map,JSON,
    crypto:{subtle:{digest:async()=>new Uint8Array(32).buffer}}});
  vm.runInContext(read('core.js'),context);
  vm.runInContext(read('capture_trace.js'),context);
  vm.runInContext(read('worker.js'),context);
  const from={id:'probe',tab:{id:1},url,documentId:'doc-a',frameId:0,documentLifecycle:'active'};
  const send=(kind,fields={})=>new Promise(resolve=>onMessage.handler({kind,...fields},from,resolve));
  state.selected={tabId:1,pin:chat,documentId:'doc-a'};

  assert.equal((await send('hello',{chat_id:chat})).ok,true);
  // The binding is replaced for the same document (real rebind).
  binding='binding-2';epoch=4;lease='lease-2';
  assert.equal((await send('hello',{chat_id:chat})).ok,true);
  // A late note from the old script still carries the old binding id.
  const late=await send('note',{chat_id:chat,binding_id:'binding-1',
    note:{reason:'streaming',id:'turn-old'}});
  assert.equal(late.ok,false,'a note from the previous binding must be rejected');
  const after=await send('hello',{chat_id:chat});
  assert.equal(JSON.stringify(after.witness||[]),'[]',
    'a stale script must not create a witness for the new binding');
}

// 3. A note that arrives after STOP cannot resurrect a witness.
async function postStop(){
  const onMessage=event(),nativeCalls=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url,documentId:'doc-a',status:'complete'}]]);
  const chrome={
    runtime:{id:'probe',getURL:name=>'chrome-extension://probe/'+name,onMessage,onStartup:event(),
      onInstalled:event(),
      sendNativeMessage:async(_,q)=>{
        nativeCalls.push(q);
        if(q.kind==='hello') return {ok:true,binding_id:'binding-1',binding_epoch:3,lease:'lease-1'};
        if(q.kind==='capture_trace') return {ok:true};
        return {ok:true};
      }},
    storage:{session:storage(state),local:storage(local)},
    permissions:{contains:async()=>true},
    tabs:{onUpdated:event(),onRemoved:event(),onActivated:event(),query:async()=>[tabs.get(1)],
      get:async id=>tabs.get(id),sendMessage:async()=>({ok:true})},
    windows:{onFocusChanged:event()},
    alarms:{onAlarm:event(),get:async()=>null,create:async()=>{}},
    webNavigation:{getFrame:async()=>({url,documentId:'doc-a',documentLifecycle:'active'})},
    scripting:{executeScript:async()=>[{documentId:'doc-a',frameId:0}]}
  };
  const context=vm.createContext({chrome,importScripts(){},console:{debug(){},warn(){},error(){}},
    URL,AbortController,TextEncoder,setTimeout:(fn,ms)=>setTimeout(fn,Math.min(ms,60)),clearTimeout,
    Date:{now:()=>1797950000000},Promise,Number,Set,Map,JSON,
    crypto:{subtle:{digest:async()=>new Uint8Array(32).buffer}}});
  vm.runInContext(read('core.js'),context);
  vm.runInContext(read('capture_trace.js'),context);
  vm.runInContext(read('worker.js'),context);
  const from={id:'probe',tab:{id:1},url,documentId:'doc-a',frameId:0,documentLifecycle:'active'};
  const popup={id:'probe',url:chrome.runtime.getURL('popup.html')};
  const send=(kind,fields={},sender=from)=>new Promise(resolve=>onMessage.handler({kind,...fields},sender,resolve));
  state.selected={tabId:1,pin:chat,documentId:'doc-a'};
  await send('hello',{chat_id:chat});
  assert.equal((await send('stop',{},popup)).ok,true);
  await tick();
  // The document keeps running briefly and posts one more note.
  await send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-post-stop'}});
  assert.equal(state.streamWitness??null,null,'STOP must keep the witness cleared');
}

async function run(){
  await traceFilter();
  await staleScript();
  await postStop();
  console.log('Witness trace filter, stale-script and post-STOP guards: PASS');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
