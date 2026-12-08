const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const m3='6b0d6e39-05e4-83ed-991c-0522b4507552',m4='6b0dcae1-a238-83ed-b822-8c97937102e6';
const url3='https://chatgpt.com/c/'+m3,url4='https://chatgpt.com/g/g-p-example/c/'+m4;
const event=()=>({addListener(fn){this.handler=fn;}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const storage=data=>({get:async()=>({...data}),set:async fields=>Object.assign(data,fields),
  clear:async()=>{for(const key of Object.keys(data))delete data[key];}});

async function run(){
  const onMessage=event(),calls=[],injected=[],tabStops=[];
  const state={},local={};
  const tabs=new Map([[1,{id:1,url:url3,documentId:'doc-a',status:'complete'}],
    [2,{id:2,url:url4,documentId:'doc-b',status:'complete'}]]);
  let active=1,nativePin=m3,binding='first-binding',generation=0,lease,issueLease=true;
  const chrome={runtime:{id:'probe',getURL:name=>'chrome-extension://probe/'+name,onMessage,onStartup:event(),
    sendNativeMessage:async(_,q)=>{
      calls.push(q);
      if(q.kind==='rebind'){
        if(q.chat_id!==nativePin){
          nativePin=q.chat_id; binding='binding-'+(++generation); lease=undefined;
        }
        return {ok:true,pin:nativePin};
      }
      if(q.kind==='hello') return {ok:q.chat_id===nativePin,binding_id:binding,
        ...(issueLease?{lease:lease='lease-'+calls.length}:{})};
      if(q.kind==='stop'){if(q.lease===lease)lease=undefined;return {ok:true};}
      if(q.kind==='return_poll') return {ok:true,offer:q.chat_id===m3?{binding_id:'first-binding'}:null};
      return {ok:true};
    }},
    storage:{session:storage(state),local:storage(local)},permissions:{contains:async()=>true},
    tabs:{onUpdated:event(),onRemoved:event(),query:async()=>[tabs.get(active)],get:async id=>tabs.get(id),
      sendMessage:async(id,m)=>{if(m.kind==='stop')tabStops.push(id);return {ok:true};}},
    webNavigation:{getFrame:async({tabId,frameId,documentId})=>{
      const tab=tabs.get(tabId);
      return tab && frameId===0 && (!documentId || documentId===tab.documentId) &&
        {url:tab.documentUrl||tab.url,documentId:tab.documentId,documentLifecycle:'active'};
    }},
    scripting:{executeScript:async injection=>{
      injected.push(injection);
      return [{documentId:tabs.get(injection.target.tabId).documentId,frameId:0}];
    }}};
  const context=vm.createContext({chrome,importScripts(){},console,URL,AbortController,
    setTimeout:(fn,ms)=>setTimeout(fn,Math.min(ms,250)),clearTimeout});
  vm.runInContext(read('core.js'),context);
  vm.runInContext(read('worker.js'),context);
  const popup={id:'probe',url:chrome.runtime.getURL('popup.html')};
  const sender=(id,oldUrl,doc=tabs.get(id).documentId)=>({id:'probe',tab:{id},url:oldUrl,
    documentId:doc,frameId:0,documentLifecycle:'active'});
  const send=(kind,from=popup,fields={})=>new Promise(resolve=>onMessage.handler({kind,...fields},from,resolve));
  async function connect(id,pin,oldUrl){
    active=id;
    let replied=false;
    const pending=send('rebind').then(result=>{replied=true;return result;});
    await tick();
    assert.equal(replied,false,'popup replied before the selected document could send hello');
    const from=sender(id,oldUrl);
    assert.equal((await send('hello',{...from,documentId:'old-doc'},{chat_id:pin})).ok,false);
    const hello=await send('hello',from,{chat_id:pin});
    assert.equal(hello.ok,true,hello.error);
    assert.equal((await pending).ok,true);
    return {from,scope:hello.scope,lease:state.session.lease};
  }
  const first=await connect(1,m3,url3);
  // The actual document advances before either sender.url or the tab URL snapshot.
  tabs.get(1).documentUrl=url4;
  const second=await connect(1,m4,url3);
  assert.equal((await send('note',first.from,{chat_id:m3,note:{reason:'streaming'}})).ok,false);
  const before=calls.length;
  assert.equal((await send('return_poll',first.from,{scope:first.scope,insert_guard:true})).ok,false);
  assert.equal(calls.length,before);
  assert.equal((await send('return_poll',second.from,{scope:second.scope,insert_guard:true})).offer,null);
  assert.equal(calls.at(-1).chat_id,m4);
  delete tabs.get(1).documentUrl;
  tabs.get(1).url=url3;
  const third=await connect(1,m3,url4);
  assert.notEqual(third.scope.binding_id,first.scope.binding_id);
  assert.equal((await send('note',first.from,{chat_id:m3,binding_id:first.scope.binding_id,
    note:{reason:'streaming'}})).error,'session_missing');
  assert.equal((await send('return_poll',third.from,{scope:third.scope,insert_guard:true})).ok,false);
  const same=await connect(1,m3,url3);
  assert.equal(same.scope.binding_id,third.scope.binding_id);
  assert.notEqual(same.lease,third.lease);
  const other=await connect(2,m4,url4);
  assert.ok(tabStops.includes(1));
  assert.equal((await send('hello',third.from,{chat_id:m3})).ok,false);
  assert.equal((await send('stop')).ok,true);
  assert.equal(local.watch.enabled,false);
  assert.equal(lease,undefined);
  assert.equal((await send('return_poll',other.from,{scope:other.scope,insert_guard:true})).ok,false);
  issueLease=false;
  const failed=send('rebind');
  await tick();
  assert.equal((await send('hello',sender(2,url4),{chat_id:m4})).error,'native_reply_invalid');
  assert.equal((await failed).error,'native_reply_invalid');
  assert.equal(state.session,null);
  issueLease=true;
  const reconnected=await connect(2,m4,url4);
  assert.equal(local.watch.enabled,true);
  assert.ok(reconnected.lease);
  assert.equal((await send('return_poll',reconnected.from,{scope:reconnected.scope,insert_guard:true})).ok,true);
  console.log('Document rebind, confirmed lease, STOP and return isolation: PASS');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
