// M9.13.6: worker keeps a scoped streaming witness across observer re-injection.
// Reproduces M9.13.3: note(streaming) -> source_rejected(session_missing) -> hello ->
// ready -> baseline_seeded must still produce exactly one candidate and one native call.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const chat='0000c021-0000-4000-8000-00000000c021';
const url='https://chatgpt.com/c/'+chat;
const event=()=>({addListener(fn){this.handler=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const witnessIds=r=>JSON.stringify((r||[]).map(item=>item.id));
const storage=data=>({get:async()=>({...data}),set:async fields=>Object.assign(data,fields),
  clear:async()=>{for(const key of Object.keys(data))delete data[key];}});

async function run(){
  const onMessage=event(),nativeCalls=[],trace=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url,documentId:'doc-a',status:'complete'}]]);
  let binding='binding-1',epoch=3,lease='lease-1',nativeOk=true,clock=1797950000000;
  const now=()=>clock;
  const chrome={
    runtime:{id:'probe',getURL:name=>'chrome-extension://probe/'+name,onMessage,onStartup:event(),
      onInstalled:event(),
      sendNativeMessage:async(_,q)=>{
        nativeCalls.push(q);
        if(q.kind==='hello') return {ok:true,binding_id:binding,binding_epoch:epoch,lease};
        if(q.kind==='stop'){return {ok:true};}
        if(q.kind==='candidate'){
          if(!nativeOk) return {ok:false,error:'native_timeout'};
          return {ok:true,event_id:nativeCalls.length};
        }
        if(q.kind==='capture_trace'){trace.push(...(q.events||[]));return {ok:true};}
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


  // First attach: verified source.
  state.selected={tabId:1,pin:chat,documentId:'doc-a'};
  const hello1=await send('hello',{chat_id:chat});
  assert.equal(hello1.ok,true,hello1.error);
  await send('ready',{chat_id:chat,binding_id:binding,anchor_id:'baseline'});
  await tick();

  // Content observes streaming, but the worker is mid-recovery and rejects that note.
  state.session=null;
  assert.equal((await send('note',{chat_id:chat,binding_id:binding,
    note:{reason:'streaming',id:'turn-1',at:now()}})).ok,false);
  // Re-injection: same document, same binding, new lease.
  lease='lease-2';
  const hello2=await send('hello',{chat_id:chat});
  assert.equal(hello2.ok,true,hello2.error);
  assert.equal(witnessIds(hello2.witness),JSON.stringify(['turn-1']),
    'worker must hand the witness back at hello');

  const before=nativeCalls.filter(c=>c.kind==='candidate').length;
  const first=await send('candidate',{binding_id:binding,binding_epoch:epoch,event:{
    chat_id:chat,response_id:'turn-1',text:'@bridge\nbridge: list_agents\n@endbridge',
    complete:true,anchor_id:'baseline',transition:'streaming_to_complete',completed_at_ms:now()}});
  assert.equal(first.ok,true,first.error);
  assert.equal(nativeCalls.filter(c=>c.kind==='candidate').length,before+1,'exactly one native delivery');

  const again=await send('candidate',{binding_id:binding,binding_epoch:epoch,event:{
    chat_id:chat,response_id:'turn-1',text:'@bridge\nbridge: list_agents\n@endbridge',
    complete:true,anchor_id:'baseline',transition:'streaming_to_complete',completed_at_ms:now()}});
  assert.equal(again.ok,false);
  assert.equal(again.error,'duplicate');
  assert.equal(nativeCalls.filter(c=>c.kind==='candidate').length,before+1,'no duplicate native delivery');

  // A new hello must not re-offer an already delivered id.
  const hello3=await send('hello',{chat_id:chat});
  assert.equal(witnessIds(hello3.witness),'[]');
  // #787/#788: rejected candidates must not regain eligibility on the same document.
  const candidate=id=>send('candidate',{binding_id:binding,binding_epoch:epoch,event:{
    chat_id:chat,response_id:id,text:'@bridge\nbridge: list_agents\n@endbridge',
    complete:true,anchor_id:'baseline',transition:'streaming_to_complete',completed_at_ms:now()}});
  const stream=id=>send('note',{chat_id:chat,binding_id:binding,
    note:{reason:'streaming',id,at:now()}});
  state.session=null;
  for(const id of ['old-a','old-b']){
    await stream(id);
    assert.equal((await candidate(id)).error,'session_missing');
    await stream(id); // delayed observer note
  }
  await stream('still-live');
  const recovered=await send('hello',{chat_id:chat});
  assert.equal(witnessIds(recovered.witness),'["still-live"]');
  for(const id of ['old-a','old-b']) assert.equal((await candidate(id)).error,'duplicate');
  assert.equal((await candidate('still-live')).ok,true);
  assert.equal(nativeCalls.filter(c=>c.kind==='candidate').length,before+2);
  console.log('Worker witness across re-injection: PASS');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
