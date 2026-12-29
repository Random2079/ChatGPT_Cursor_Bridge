// M9.13.6: witness scoping, TTL, size cap, cleanup and duplicate delivery.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const chat='0000c021-0000-4000-8000-00000000c021';
const otherChat='0000c022-0000-4000-8000-00000000c022';
const url='https://chatgpt.com/c/'+chat;
const event=()=>({addListener(fn){this.handler=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const witnessIds=r=>JSON.stringify((r||[]).map(item=>item.id));
const storage=data=>({get:async()=>({...data}),set:async fields=>Object.assign(data,fields),
  clear:async()=>{for(const key of Object.keys(data))delete data[key];}});

async function harness(){
  const onMessage=event(),nativeCalls=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url,documentId:'doc-a',status:'complete'}]]);
  let binding='binding-1',epoch=3,lease='lease-1',clock=1797950000000;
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
  const popup={id:'probe',url:chrome.runtime.getURL('popup.html')};
  const send=(kind,fields={},sender=from)=>new Promise(resolve=>onMessage.handler({kind,...fields},sender,resolve));

  state.selected={tabId:1,pin:chat,documentId:'doc-a'};
  const hello=async()=>{
    lease='lease-'+(Number(lease.split('-')[1])+1);
    return send('hello',{chat_id:chat});
  };
  await hello();
  return {
    send,hello,nativeCalls,state,local,popup,
    setClock:value=>{clock=value;},
    getClock:now,
    rebind:async()=>{binding='binding-2';epoch=epoch+1;},
    candidate:id=>send('candidate',{binding_id:binding,binding_epoch:epoch,event:{
      chat_id:chat,response_id:id,text:'@bridge\nbridge: list_agents\n@endbridge',complete:true,
      anchor_id:'baseline',transition:'streaming_to_complete',completed_at_ms:now()}})
  };
}

async function run(){
  // Scope: a note for another chat is rejected and never becomes a witness.
  {
    const h=await harness();
    assert.equal((await h.send('note',{chat_id:otherChat,binding_id:'binding-1',
      note:{reason:'streaming',id:'foreign'}})).ok,false);
    const again=await h.hello();
    assert.equal(witnessIds(again.witness),'[]','foreign chat must not be witnessed');
  }

  // Rebind invalidates the witness.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-r'}});
    assert.equal(witnessIds((await h.hello()).witness),JSON.stringify(['turn-r']));
    await h.rebind();
    const after=await h.hello();
    assert.equal(witnessIds(after.witness),'[]','a real rebind must drop the witness');
    assert.equal((await h.candidate('turn-r')).ok,true,'no witness does not block a normal candidate');
  }

  // TTL: an old witness is not restored.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-old'}});
    h.setClock(h.getClock()+11*60*1000);
    const later=await h.hello();
    assert.equal(witnessIds(later.witness),'[]','expired witness must not be restored');
  }

  // Size cap keeps the newest 32 ids.
  {
    const h=await harness();
    for(let i=0;i<40;i++)
      await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-'+i}});
    const witness=(await h.hello()).witness||[];
    assert.equal(witness.length,32,'witness is capped');
    assert.equal(witness.at(-1).id,'turn-39','newest id survives');
    assert.equal(witness.some(item=>item.id==='turn-0'),false,'oldest id is dropped');
  }

  // STOP clears the witness.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-s'}});
    assert.equal(witnessIds((await h.hello()).witness),JSON.stringify(['turn-s']));
    assert.equal((await h.send('stop',{},h.popup)).ok,true);
    await tick();
    assert.equal(h.state.streamWitness??null,null,'STOP clears the witness');
    assert.equal(h.local.watch.enabled,false);
  }

  // Delivery removes the witness; a repeated candidate is rejected without a second native call.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-d'}});
    await h.hello();
    const before=h.nativeCalls.filter(c=>c.kind==='candidate').length;
    assert.equal((await h.candidate('turn-d')).ok,true);
    assert.equal(h.nativeCalls.filter(c=>c.kind==='candidate').length,before+1);
    const again=await h.candidate('turn-d');
    assert.equal(again.ok,false);
    assert.equal(again.error,'duplicate');
    assert.equal(h.nativeCalls.filter(c=>c.kind==='candidate').length,before+1,'no duplicate native call');
    assert.equal(witnessIds((await h.hello()).witness),'[]','delivered id leaves the witness');
  }

  // Two concurrent candidates for one id: only one native delivery.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'streaming',id:'turn-c'}});
    await h.hello();
    const before=h.nativeCalls.filter(c=>c.kind==='candidate').length;
    const results=await Promise.all([h.candidate('turn-c'),h.candidate('turn-c')]);
    assert.equal(results.filter(r=>r.ok).length,1,'exactly one candidate accepted');
    assert.equal(h.nativeCalls.filter(c=>c.kind==='candidate').length,before+1,'one native call');
  }

  // A non-streaming note is never a witness.
  {
    const h=await harness();
    await h.send('note',{chat_id:chat,binding_id:'binding-1',note:{reason:'no_streaming_seen',id:'turn-n'}});
    assert.equal(witnessIds((await h.hello()).witness),'[]','only streaming is a witness');
  }

  console.log('Witness scope, TTL, cap, cleanup and dedupe: PASS');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
