(() => {
  if(globalThis.bridgeHandoffStop) globalThis.bridgeHandoffStop();
  const {pinOf,Tracker,snapshot}=globalThis.BridgeHandoff;
  const pin=pinOf(location.href); if(!pin) return;
  let observer,timer,doubt,closed=false,lastNoteKey='';
  const tracker=new Tracker(pin);
  const stop=()=>{closed=true;observer?.disconnect();clearTimeout(timer);clearTimeout(doubt);};
  globalThis.bridgeHandoffStop=stop;
  chrome.runtime.onMessage.addListener((message,sender)=>{
    if(sender.id===chrome.runtime.id && message.kind==='stop') stop();
  });
  const scan=()=>{
    if(closed) return;
    // Check URL before looking at any DOM, including SPA navigation to another chat.
    if(pinOf(location.href)!==pin) { stop(); return; }
    const shot=snapshot(document,location.href);
    if(!shot.ok) {
      // One broken frame is not a lost conversation. A stable failure keeps its own reason.
      if(doubt) return;
      doubt=setTimeout(()=>{
        doubt=null; if(closed) return;
        const again=snapshot(document,location.href);
        if(again.ok) { scan(); return; }
        stop();
        chrome.runtime.sendMessage({kind:'blocked',reason:again.reason||'baseline_or_DOM_unproven'}).catch(()=>{});
      },1000);
      return;
    }
    clearTimeout(doubt); doubt=null;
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
      const hello=await chrome.runtime.sendMessage({kind:'hello',chat_id:pin});
      if(!hello?.ok) throw Error('not_selected');
      tracker.seed(snapshot(document,location.href));
      observer=new MutationObserver(()=>{
        // Observe streaming immediately; debounce only completion reconciliation.
        scan(); clearTimeout(timer); if(!closed) timer=setTimeout(scan,300);
      });
      observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,
        attributeFilter:['data-talvt-turn-state','data-is-streaming','aria-busy']});
      await chrome.runtime.sendMessage({kind:'ready',chat_id:pin});
    } catch (error) {
      stop();
      const reason=/^[a-z0-9_]+$/.test(error?.message||'')?error.message:'baseline_or_DOM_unproven';
      chrome.runtime.sendMessage({kind:'blocked',reason}).catch(()=>{});
    }
  })();
})();
