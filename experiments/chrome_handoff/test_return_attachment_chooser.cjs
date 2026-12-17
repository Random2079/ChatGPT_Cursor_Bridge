const assert=require('node:assert/strict');
const {test}=require('node:test');
const {openReturnFileChooser}=require('./extension/return_attachment_chooser.js');

function fixture({stop=false,interceptFails=false,frame='main'}={}){
  const calls=[], listeners=new Set();
  const api={
    attach:async()=>calls.push('attach'),
    detach:async()=>calls.push('detach'),
    onEvent:{addListener:fn=>listeners.add(fn),removeListener:fn=>listeners.delete(fn)},
    sendCommand:async(target,method,args)=>{
      calls.push(method==='Page.setInterceptFileChooserDialog'?String(args.enabled):method);
      if(interceptFails && method==='Page.setInterceptFileChooserDialog' && args.enabled) throw Error('unsupported');
      if(method==='Page.getFrameTree') return {frameTree:{frame:{id:'main'}}};
      if(method==='Input.dispatchMouseEvent' && args.type==='mouseReleased' && args.x===20){
        for(const fn of listeners) fn(target,'Page.fileChooserOpened',{frameId:frame,backendNodeId:7});
      }
      if(method==='DOM.resolveNode'){
        assert.equal(args.backendNodeId,7);
        return {object:{objectId:'file'}};
      }
      if(method==='Runtime.callFunctionOn') return {result:{value:true}};
      return {};
    }
  };
  const run=()=>openReturnFileChooser(api,{tabId:12},{
    token:'upload-token',
    guard:async stage=>{if(stop && stage==='mark') throw Error('return_source_changed');},
    locate:async kind=>({x:kind==='plus'?10:20,y:10}),
    timeout:30,
  });
  return {calls,listeners,run};
}

test('opens the site menu under interception and marks only the main-frame chooser node',async()=>{
  const h=fixture();
  await h.run();
  assert.deepEqual(h.calls,['attach','Page.enable','Page.getFrameTree','true',
    'Input.dispatchMouseEvent','Input.dispatchMouseEvent','Input.dispatchMouseEvent',
    'Input.dispatchMouseEvent','DOM.resolveNode','Runtime.callFunctionOn','false','detach']);
  assert.equal(h.listeners.size,0);
});

for(const [name,opts] of [
  ['STOP or rebind',{stop:true}],['a chooser from a different frame',{frame:'other'}],
  ['interception unavailable',{interceptFails:true}],
]){
  test(name+' releases debugger and never marks a file input',async()=>{
    const h=fixture(opts);
    await assert.rejects(h.run());
    assert.equal(h.calls.at(-1),'detach');
    assert.ok(!h.calls.includes('Runtime.callFunctionOn'));
    if(opts.interceptFails) assert.ok(!h.calls.includes('Input.dispatchMouseEvent'));
    assert.equal(h.listeners.size,0);
  });
}
