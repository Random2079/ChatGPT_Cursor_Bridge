(function bridgeContent(){
  if(globalThis.bridgeHandoffStop) globalThis.bridgeHandoffStop('controller_reinjected');
  const core=globalThis.BridgeHandoff, returnApi=globalThis.BridgeHandoffReturn;
  const {pinOf,Tracker,snapshot}=core;
  const pin=pinOf(location.href); if(!pin) return;
  let observer,timer,doubt,seeded=false,closed=false,lastNoteKey='';
  let returner,returnScope,witness=[];
  const tracker=new Tracker(pin);
  const recentDecisions=new Set();
  const activeBinding=()=>returnScope?.binding_id || '';
  const stop=reason=>{closed=true;observer?.disconnect();clearTimeout(timer);clearTimeout(doubt);returner?.stop(reason);};
  globalThis.bridgeHandoffStop=stop;
  const current=()=>globalThis.bridgeHandoffStop===stop;
  // Hash the functions loaded in this isolated world even if binding or DOM readiness fails.
  const fingerprint=Promise.resolve().then(async()=>{
    if(typeof core.buildSource!=='function' || typeof returnApi?.buildSource!=='function')
      return {build:'',build_error:'runtime_incomplete'};
    const text=[core.buildSource(),returnApi.buildSource(),bridgeContent.toString()]
      .join('\0').replace(/\r\n/g,'\n');
    const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text));
    const build=[...new Uint8Array(digest)].map(byte=>byte.toString(16).padStart(2,'0')).join('');
    return {build};
  }).catch(()=>({build:'',build_error:'digest_failed'}));
  const block=(reason,detail)=>{
    stop();
    chrome.runtime.sendMessage({kind:'blocked',chat_id:pin,binding_id:activeBinding(),
      reason:reason||'baseline_or_DOM_unproven',detail:detail||''}).catch(()=>{});
  };
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id || !current()) return;
    // Answer even after a hard stop, so a dead document is the only reason to inject again.
    if(message.kind==='ping'){
      void fingerprint.then(info=>reply(current()?{ok:true,...info}:{ok:false,error:'document_replaced'}));
      return true;
    }
    if(message.kind==='stop') {
      stop('controller_stopped');
      reply({ok:true});
      return;    }
    const canReturn=!closed && returner && returnApi.sameScope(message.scope,returnScope);
    if(message.kind==='return_tick' && (!canReturn || !seeded)){
      console.debug('Bridge return document','return_tick',closed?'observer_closed':
        !returner?'return_scope_missing':!canReturn?'return_scope_changed':'baseline_not_seeded');
    }
    if(canReturn){
      if(message.kind==='return_attachment_control' && seeded)
        reply(returner.attachmentControl(message.token,message.control));
      if(message.kind==='return_cancel') returner.cancel();
      if(message.kind==='return_tick' && seeded){
        returner.run({...message.hint,trigger:message.hint?.trigger||'alarm',document_at_ms:Date.now()});
        reply({ok:true});
      }
    }
  });
  const scan=()=>{
    if(closed) return;
    // Check URL before looking at any DOM, including SPA navigation to another chat.
    if(pinOf(location.href)!==pin) { stop('document_changed'); return; }
    const shot=snapshot(document,location.href,{protectCommands:true,capture:true,includeDom:true});
    if(!shot.ok) {
      if(!globalThis.BridgeHandoff.snapshotRetryable(shot.reason)) { block(shot.reason,shot.detail); return; }
      // Keep the last diagnostic visible while a transient DOM gap is retried; otherwise
      // the popup freezes on "streaming" and looks like capture died.
      const key='snapshot_unproven:'+(shot.reason||'');
      if(key!==lastNoteKey){
        lastNoteKey=key;
        chrome.runtime.sendMessage({kind:'note',chat_id:pin,binding_id:activeBinding(),
          note:{reason:'snapshot_unproven',detail:shot.reason||'',at:Date.now()}}).catch(()=>{});
      }
      // The composer mounts after document complete. Keep this document and try again.
      if(doubt) return;
      doubt=setTimeout(()=>{ doubt=null; if(!closed) scan(); },1000);
      return;
    }
    clearTimeout(doubt); doubt=null;
    if(!seeded) {
      try {
        tracker.seed(shot,Array.isArray(witness)?witness:[],Date.now());
        seeded=true;
      }
      catch(error) {
        const reason=/^[a-z0-9_]+$/.test(error?.message||'')?error.message:'baseline_or_DOM_unproven';
        if(!globalThis.BridgeHandoff.snapshotRetryable(reason)) block(reason);
        else if(!doubt) doubt=setTimeout(()=>{ doubt=null; if(!closed) scan(); },1000);
        return;
      }
      const recovered=[...tracker.witnessed.keys()];
      chrome.runtime.sendMessage({kind:'ready',chat_id:pin,binding_id:activeBinding(),
        anchor_id:tracker.anchor,recovered_ids:recovered}).catch(()=>{});
      returner?.run({trigger:'document_ready',document_at_ms:Date.now()});
      return;
    }
    const decisions=[];
    const events=tracker.update(shot,Date.now(),decisions);
    // Keep the popup's existing latest decision and status.
    const n=tracker.lastNote;
    if(n) { const key=n.reason+':'+(n.id||'')+':'+(n.detail||''); if(key!==lastNoteKey){ lastNoteKey=key;
      chrome.runtime.sendMessage({kind:'note',chat_id:pin,binding_id:activeBinding(),note:n}).catch(()=>{}); } }
    for(const event of events) {
      // No retries. Worker persists a dedupe tombstone BEFORE native delivery.
      chrome.runtime.sendMessage({kind:'candidate',binding_id:activeBinding(),
        ...(returnScope?.binding_epoch!==undefined?{binding_epoch:returnScope.binding_epoch}:{}),event})
        .catch(()=>stop());
    }
    // Trace supplementary decisions after the normal capture messages have been posted.
    void Promise.resolve().then(async()=>{
      const novel=decisions.filter(note=>{
        const key=JSON.stringify([note.reason,note.id,note.detail]);
        if(recentDecisions.has(key)) return false;
        recentDecisions.add(key);
        if(recentDecisions.size>256) recentDecisions.delete(recentDecisions.values().next().value);
        return true;
      });
      for(let i=0;i<novel.length;i+=32)
        await chrome.runtime.sendMessage({kind:'capture_notes',chat_id:pin,binding_id:activeBinding(),
          notes:novel.slice(i,i+32).map(({reason,id,detail,at})=>({reason,id,detail,at}))});
    }).catch(()=>{});
  };
  (async()=>{
    try {
      const helloStarted=Date.now();
      const info=await fingerprint;
      if(closed || !current()) return;
      const hello=await chrome.runtime.sendMessage({kind:'hello',chat_id:pin,...info});
      if(closed) return;
      if(!hello?.ok) throw Error(hello?.error || 'not_selected');
      // The worker returns only ids it observed streaming under this exact
      // tab/document/chat/binding/epoch, each with its own original time.
      witness=Array.isArray(hello.witness)?hello.witness.filter(item=>
        item && typeof item.id==='string' && Number.isFinite(item.at)):[];
      if(hello.scope?.pin===pin && hello.scope.binding_id && hello.scope.document_id && returnApi){
        returnScope=hello.scope;
        returner=returnApi.create(returnScope,{
          request:message=>chrome.runtime.sendMessage(message),build:()=>info.build
        });
      }
      console.debug('Bridge source verified', {helloMs:Math.round(Date.now()-helloStarted)});
      observer=new MutationObserver(()=>{
        returner?.retryIfReady();
        // Observe streaming immediately; debounce only completion reconciliation.
        scan(); clearTimeout(timer); if(!closed) timer=setTimeout(scan,300);
      });
      observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,
        attributeFilter:['data-talvt-turn-state','data-is-streaming','aria-busy']});
      const domStarted=Date.now();
      scan();
      console.debug('Bridge initial DOM scan', {domMs:Math.round(Date.now()-domStarted),ready:seeded});
    } catch (error) {
      stop();
      const reason=/^[a-z0-9_]+$/.test(error?.message||'')?error.message:'baseline_or_DOM_unproven';
      chrome.runtime.sendMessage({kind:'blocked',chat_id:pin,reason}).catch(()=>{});
    }
  })();
})();
