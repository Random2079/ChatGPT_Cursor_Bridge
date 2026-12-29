const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const script=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const pin='0000c021-0000-4000-8000-00000000c021';
const event=()=>({addListener(fn){this.invoke=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const deferred=()=>{let resolve;const promise=new Promise(done=>resolve=done);return {promise,resolve};};
const timers={setTimeout:(fn,ms)=>setTimeout(fn,Math.min(ms,30)),clearTimeout};

function worker(native){
  const calls=[],injected=[],state={selected:{pin,tabId:5},session:{pin,tabId:5,documentId:'doc',lease:'lease'}};
  const watch={watch:{pin,enabled:true}};
  const storage=data=>({get:async()=>({...data}),set:async value=>Object.assign(data,value),
    clear:async()=>{for(const key of Object.keys(data))delete data[key];}});
  const onMessage=event();
  const url='https://chatgpt.com/c/'+pin;
  const chrome={runtime:{id:'bridge',getURL:name=>'chrome-extension://bridge/'+name,onMessage,onStartup:event(),
      sendNativeMessage:(_,request)=>{calls.push(request.kind);return native(request);}},
    storage:{session:storage(state),local:storage(watch)},permissions:{contains:async()=>true},
    webNavigation:{getFrame:async()=>({url,documentId:'doc',documentLifecycle:'active'})},
    tabs:{onUpdated:event(),onRemoved:event(),query:async()=>[{id:5,url}],
      get:async()=>({url}),sendMessage:async()=>({ok:true})},
    scripting:{executeScript:async request=>injected.push(request)}};
  vm.runInNewContext(script('worker.js'),{chrome,BridgeHandoff:{pinOf:()=>pin},importScripts(){},console,
    AbortController,...timers});
  const popup={id:'bridge',url:chrome.runtime.getURL('popup.html')};
  const sender={id:'bridge',tab:{id:5},url,documentId:'doc',frameId:0,documentLifecycle:'active'};
  const send=(message,from=popup)=>new Promise(resolve=>onMessage.invoke(message,from,resolve));
  return {send,calls,injected,watch,state,sender};
}

async function settled(promise){
  let timer;
  try {return await Promise.race([promise,new Promise((_,reject)=>timer=setTimeout(
    ()=>reject(Error('no reply from worker')),250))]);}
  finally {clearTimeout(timer);}
}

(async()=>{
  const pending=deferred();
  const w=worker(request=>request.kind==='rebind'?pending.promise:Promise.resolve({ok:true}));
  const rebind=w.send({kind:'rebind'});
  await tick();
  assert.deepEqual(w.calls.filter(kind=>kind!=='channel_registry'),['rebind']);
  assert.equal((await settled(w.send({kind:'stop'}))).ok,true);
  assert.equal((await settled(rebind)).error,'observation_stopped');
  pending.resolve({ok:true,pin});
  await tick();
  assert.deepEqual(w.calls.filter(kind=>kind!=='channel_registry'),['rebind','stop']);
  assert.equal(w.watch.watch.enabled,false);
  assert.equal(w.state.session??null,null);
  assert.equal(w.injected.length,0);

  const helloReply=deferred(),revoked=[];
  const h=worker(request=>{
    if(request.kind==='hello') return helloReply.promise;
    if(request.kind==='stop') revoked.push(request.lease);
    return Promise.resolve({ok:true});
  });
  const hello=h.send({kind:'hello',chat_id:pin},h.sender);
  await tick();
  assert.equal((await settled(h.send({kind:'stop'}))).ok,true);
  assert.equal((await settled(hello)).error,'observation_stopped');
  helloReply.resolve({ok:true,lease:'late-lease'});
  await tick();
  assert.deepEqual(revoked,['lease','late-lease']);
  assert.equal(h.state.session??null,null);

  const slow=worker(()=>new Promise(()=>{}));
  assert.equal((await settled(slow.send({kind:'rebind'}))).error,'native_timeout');
  const stop=await settled(slow.send({kind:'stop'}));
  assert.equal(stop.stopped,true);
  assert.equal(stop.error,'native_timeout');
  assert.equal(slow.watch.watch.enabled,false);
  const closed=worker(()=>Promise.reject(Error('message port closed')));
  assert.equal((await settled(closed.send({kind:'rebind'}))).error,'native_channel_closed');
  const busy=worker(()=>Promise.resolve({ok:false,error:'inbox_busy'}));
  assert.equal((await settled(busy.send({kind:'rebind'}))).error,'inbox_busy');

  const elements={select:{},stop:{},status:{textContent:''},diag:{innerHTML:''}};
  let sendMessage=async()=>{throw Error('message port closed');};
  vm.runInNewContext(script('popup.js'),{console,...timers,
    document:{getElementById:id=>elements[id]},
    chrome:{permissions:{request:async()=>true},runtime:{sendMessage:message=>sendMessage(message)},
      storage:{onChanged:event(),session:{get:async()=>({})}}}});
  await tick();
  await elements.select.onclick();
  assert.match(elements.status.textContent,/Связь.*прервана/);
  sendMessage=()=>new Promise(()=>{});
  await settled(elements.stop.onclick());
  assert.match(elements.status.textContent,/не ответило/);
  console.log('Native Messaging deadlines, STOP and popup statuses: PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});
