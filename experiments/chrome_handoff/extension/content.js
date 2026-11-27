(() => {
  if(globalThis.bridgeHandoffStop) globalThis.bridgeHandoffStop();
  const {pinOf,Tracker,snapshot}=globalThis.BridgeHandoff;
  const pin=pinOf(location.href); if(!pin) return;
  let observer,timer,doubt,seeded=false,closed=false,lastNoteKey='';
  const tracker=new Tracker(pin);
  const stop=()=>{closed=true;observer?.disconnect();clearTimeout(timer);clearTimeout(doubt);};
  globalThis.bridgeHandoffStop=stop;
  const block=(reason,detail)=>{
    stop();
    chrome.runtime.sendMessage({kind:'blocked',reason:reason||'baseline_or_DOM_unproven',detail:detail||''}).catch(()=>{});
  };
  chrome.runtime.onMessage.addListener((message,sender,reply)=>{
    if(sender.id!==chrome.runtime.id) return;
    // Answer even after a hard stop, so a dead document is the only reason to inject again.
    if(message.kind==='ping') reply({ok:true});
    if(message.kind==='stop') stop();
  });
  const scan=()=>{
    if(closed) return;
    // Check URL before looking at any DOM, including SPA navigation to another chat.
    if(pinOf(location.href)!==pin) { stop(); return; }
    const shot=snapshot(document,location.href);
    if(!shot.ok) {
      if(!globalThis.BridgeHandoff.snapshotRetryable(shot.reason)) { block(shot.reason,shot.detail); return; }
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
      chrome.runtime.sendMessage({kind:'ready',chat_id:pin}).catch(()=>{});
    }
    const events=tracker.update(shot,Date.now());
    // Diagnostic trace only (why a row was/wasn't emitted). Never sent to native.
    const n=tracker.lastNote;
    if(n) { const key=n.reason+':'+(n.id||''); if(key!==lastNoteKey){ lastNoteKey=key;
      chrome.runtime.sendMessage({kind:'note',note:n}).catch(()=>{}); } }
    for(const event of events) {
      // No retries. Worker persists a dedupe tombstone BEFORE native delivery.
      chrome.runtime.sendMessage({kind:'candidate',event}).catch(()=>stop());
    }
  };
  (async()=>{
    try {
      const helloStarted=performance.now();
      const hello=await chrome.runtime.sendMessage({kind:'hello',chat_id:pin});
      if(!hello?.ok) throw Error(hello?.error || 'not_selected');
      console.debug('Bridge source verified', {helloMs:Math.round(performance.now()-helloStarted)});
      observer=new MutationObserver(()=>{
        // Observe streaming immediately; debounce only completion reconciliation.
        scan(); clearTimeout(timer); if(!closed) timer=setTimeout(scan,300);
      });
      observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,
        attributeFilter:['data-talvt-turn-state','data-is-streaming','aria-busy']});
      const domStarted=performance.now();
      scan();
      console.debug('Bridge initial DOM scan', {domMs:Math.round(performance.now()-domStarted),ready:seeded});
    } catch (error) {
      stop();
      const reason=/^[a-z0-9_]+$/.test(error?.message||'')?error.message:'baseline_or_DOM_unproven';
      chrome.runtime.sendMessage({kind:'blocked',reason}).catch(()=>{});
    }
  })();
})();
