const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {createHash,webcrypto}=require('node:crypto');
const {test}=require('node:test');

const dir=process.argv[2]||path.join(__dirname,'extension');
const script=name=>fs.readFileSync(path.join(dir,name),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(crypto=webcrypto){
  const listeners=[],hello=[];
  const context=vm.createContext({
    crypto,TextEncoder,Uint8Array,console:{debug(){}},location:{href:'https://chatgpt.com/c/test'},
    document:{body:{}},clearTimeout(){},MutationObserver:class {observe(){} disconnect(){}},
    BridgeHandoff:{pinOf:()=> 'pin',Tracker:class {},snapshot:()=>({ok:false,reason:'fixture'}),
      snapshotRetryable:()=>false,buildSource:()=> 'core'},
    BridgeHandoffReturn:{buildSource:()=> 'return',create:()=>({stop(){}})},
    chrome:{runtime:{id:'test',onMessage:{addListener:fn=>listeners.push(fn)},sendMessage:async msg=>{
      if(msg.kind==='hello') hello.push(msg);
      return {ok:false,error:'not_selected'};
    }}},
  });
  const inject=()=>vm.runInContext(script('content.js'),context);
  const ping=async()=>{
    const answers=await Promise.all(listeners.map(fn=>new Promise(resolve=>{
      if(fn({kind:'ping'},{id:'test'},resolve)!==true) resolve(null);
    })));
    return answers.filter(Boolean);
  };
  return {inject,ping,hello,context};
}

test('ping still gives a fingerprint after hello was refused',async()=>{
  const h=fixture();h.inject();await tick();
  const [reply]=await h.ping();
  assert.match(reply?.build||'',/^[a-f0-9]{64}$/);
  assert.equal(h.hello[0].build,reply.build);
});

test('reinjection has exactly one ping responder and hashes the new controller',async()=>{
  const h=fixture();h.inject();await tick();
  h.context.BridgeHandoffReturn={...h.context.BridgeHandoffReturn,buildSource:()=> 'new-return'};
  h.inject();
  const replies=await h.ping();
  const code=script('content.js').trim().slice(1,-4).replace(/\r\n/g,'\n');
  const expected=createHash('sha256').update(['core','new-return',code].join('\0')).digest('hex');
  assert.equal(replies.length,1);
  assert.equal(replies[0].build,expected);
});

test('hash failure is explicit and still permits hello',async()=>{
  const h=fixture({subtle:{digest:async()=>{throw Error('fixture');}}});h.inject();
  const [reply]=await h.ping();
  assert.equal(reply.build,'');
  assert.equal(reply.build_error,'digest_failed');
  assert.equal(h.hello[0].build_error,'digest_failed');
});
