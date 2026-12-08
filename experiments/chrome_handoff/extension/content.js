(function bridgeContent(){
  if(globalThis.bridgeHandoffStop) globalThis.bridgeHandoffStop('controller_reinjected');
  const {pinOf,Tracker,snapshot}=globalThis.BridgeHandoff;
  const pin=pinOf(location.href); if(!pin) return;
  let observer,timer,doubt,seeded=false,closed=false,lastNoteKey='';
  let returner,returnScope;
  const tracker=new Tracker(pin);
  const activeBinding=()=>returnScope?.binding_id || '';
  const stop=reason=>{closed=true;observer?.disconnect();clearTimeout(timer);clearTimeout(doubt);returner?.stop(reason);};
  globalThis.bridgeHandoffStop=stop;
  const block=(reason,detail)=>{
    stop();
    chrome.runtime.sendMessage({kind:'blocked',chat_id:pin,binding_id:activeBinding(),
      reason:reason||'baseline_or_DOM_unproven',detail:detail||''}).catch(()=>{});
  };
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id) return;
    // Answer even after a hard stop, so a dead document is the only reason to inject again.
    if(message.kind==='ping') reply({ok:true});
    if(message.kind==='stop') {
      stop('controller_stopped');
      reply({ok:true});
      return;
    }
    const canReturn=!closed && returner && globalThis.BridgeHandoffReturn.sameScope(message.scope,returnScope);
    if(message.kind==='return_tick' && (!canReturn || !seeded)){
      console.debug('Bridge return document','return_tick',closed?'observer_closed':
        !returner?'return_scope_missing':!canReturn?'return_scope_changed':'baseline_not_seeded');
    }
    if(canReturn){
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
      if(seeded) {
        const key='snapshot_unproven:'+(shot.reason||'');
        if(key!==lastNoteKey){
          lastNoteKey=key;
          chrome.runtime.sendMessage({kind:'note',chat_id:pin,binding_id:activeBinding(),
            note:{reason:'snapshot_unproven',detail:shot.reason||'',at:Date.now()}}).catch(()=>{});
        }
      }
      // The composer mounts after document complete. Keep this document and try again.
      if(doubt) return;
      doubt=setTimeout(()=>{ doubt=null; if(!closed) scan(); },1000);
      return;
    }
    clearTimeout(doubt); doubt=null;
    if(!seeded) {
      try { tracker.seed(shot); seeded=true; }
      catch(error) {
        const reason=/^[a-z0-9_]+$/.test(error?.message||'')?error.message:'baseline_or_DOM_unproven';
        if(!globalThis.BridgeHandoff.snapshotRetryable(reason)) block(reason);
        else if(!doubt) doubt=setTimeout(()=>{ doubt=null; if(!closed) scan(); },1000);
        return;
      }
      chrome.runtime.sendMessage({kind:'ready',chat_id:pin,binding_id:activeBinding()}).catch(()=>{});
      returner?.run({trigger:'document_ready',document_at_ms:Date.now()});
    }
    const events=tracker.update(shot,Date.now());
    // Diagnostic trace only (why a row was/wasn't emitted). Never sent to native.
    const n=tracker.lastNote;
    if(n) { const key=n.reason+':'+(n.id||'')+':'+(n.detail||''); if(key!==lastNoteKey){ lastNoteKey=key;
      chrome.runtime.sendMessage({kind:'note',chat_id:pin,binding_id:activeBinding(),note:n}).catch(()=>{}); } }
    for(const event of events) {
      // No retries. Worker persists a dedupe tombstone BEFORE native delivery.
      chrome.runtime.sendMessage({kind:'candidate',binding_id:activeBinding(),event}).catch(()=>stop());
    }
  };
  (async()=>{
    try {
      const helloStarted=Date.now();
      const hello=await chrome.runtime.sendMessage({kind:'hello',chat_id:pin});
      if(closed) return;
      if(!hello?.ok) throw Error(hello?.error || 'not_selected');
      if(hello.scope?.pin===pin && hello.scope.binding_id && hello.scope.document_id && globalThis.BridgeHandoffReturn){
        let build='';
        // Hash the functions in this document's isolated world, not files on disk.
        void Promise.resolve().then(()=>{
          const parts=[globalThis.BridgeHandoff.buildSource(),globalThis.BridgeHandoffReturn.buildSource(),
            bridgeContent.toString()];
          return crypto.subtle.digest('SHA-256',new TextEncoder().encode(parts.join('\0')));
        }).then(digest=>{
          build=[...new Uint8Array(digest)].map(byte=>byte.toString(16).padStart(2,'0')).join('');
        }).catch(()=>{});
        returnScope=hello.scope;
        returner=globalThis.BridgeHandoffReturn.create(returnScope,{
          request:message=>chrome.runtime.sendMessage(message),build:()=>build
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
