// Same chooser route as chatgpt_file_attach.py, on the pinned tab via chrome.debugger.
async function openReturnFileChooser(api,target,{token,guard,locate,timeout=5000}){
  if(!api?.onEvent) throw Error('attachment_debugger_unavailable');
  const command=async(method,args={})=>{
    let deadline;
    try {
      return await Promise.race([api.sendCommand(target,method,args),new Promise((_,reject)=>{
        deadline=setTimeout(()=>reject(Error('attachment_debugger_timeout')),timeout);
      })]);
    } finally {clearTimeout(deadline);}
  };
  let attached=false, interceptRequested=false, listen, timer;
  try {
    await guard('attach');
    await api.attach(target,'1.3');
    attached=true;
    await command('Page.enable');
    const {frameTree}=await command('Page.getFrameTree');
    const frameId=frameTree?.frame?.id;
    if(!frameId) throw Error('attachment_frame_missing');
    interceptRequested=true;
    await command('Page.setInterceptFileChooserDialog',{enabled:true});
    const click=async kind=>{
      await guard(kind);
      const point=await locate(kind);
      if(!Number.isFinite(point?.x) || !Number.isFinite(point?.y))
        throw Error(point?.error||'attachment_control_missing');
      const {x,y}=point;
      for(const type of ['mousePressed','mouseReleased']){
        await command('Input.dispatchMouseEvent',{type,x,y,button:'left',clickCount:1,
          buttons:type==='mousePressed'?1:0});
      }
    };
    await click('plus');
    // The menu is rendered in a portal. Wait for the document to identify its upload action.
    const deadline=Date.now()+timeout;
    let upload;
    do {
      await guard('menu');
      upload=await locate('upload');
      if(upload?.error!=='attachment_menu_pending') break;
      await new Promise(resolve=>setTimeout(resolve,50));
    } while(Date.now()<deadline);
    if(!Number.isFinite(upload?.x)) throw Error(upload?.error||'attachment_control_missing');
    let resolveChooser;
    const chooser=new Promise(resolve=>{resolveChooser=resolve;});
    listen=(source,method,event)=>{
      if(source.tabId===target.tabId && method==='Page.fileChooserOpened')
        resolveChooser(event.frameId===frameId && Number.isSafeInteger(event.backendNodeId) &&
          event.backendNodeId>0 ? event.backendNodeId : null);
    };
    api.onEvent.addListener(listen);
    timer=setTimeout(()=>resolveChooser(null),timeout);
    await click('upload');
    const backendNodeId=await chooser;
    if(!backendNodeId) throw Error('attachment_chooser_unverified');
    await guard('mark');
    const {object}=await command('DOM.resolveNode',{backendNodeId});
    if(!object?.objectId) throw Error('attachment_chooser_unverified');
    const marked=await command('Runtime.callFunctionOn',{objectId:object.objectId,returnByValue:true,
      functionDeclaration:`function(token){
        if(!this.isConnected || !this.matches('input[type="file"]') || this.disabled ||
           this.files?.length || this.hasAttribute('data-bridge-return-file')) return false;
        this.setAttribute('data-bridge-return-file',token);
        return true;
      }`,arguments:[{value:token}]});
    if(marked.result?.value!==true) throw Error('attachment_input_unverified');
  } finally {
    clearTimeout(timer);
    if(listen) api.onEvent.removeListener(listen);
    if(attached){
      try {
        if(interceptRequested) await command('Page.setInterceptFileChooserDialog',{enabled:false});
      } finally {
        await api.detach(target);
      }
    }
  }
}
if(typeof module!=='undefined') module.exports={openReturnFileChooser};
