importScripts('core.js');
const HOST='com.bridge.experimental_handoff';
const ORIGIN='https://chatgpt.com/*';
let serial=Promise.resolve();
let observation=new AbortController(),stopCleanup=Promise.resolve(),observationStopped=false;
let pendingHello;
const NATIVE_TIMEOUT_MS=8000;
const TAB_TIMEOUT_MS=2000;
const nativeFailures={
  native_timeout:'Bridge не ответил вовремя. Результат запроса не подтверждён.',
  native_channel_closed:'Связь с Bridge прервана. Результат запроса не подтверждён.',
  inbox_busy:'Входящая очередь Bridge занята.',
  inbox_unavailable:'Входящая очередь Bridge недоступна.',
};
const check=signal=>{if(signal.aborted) throw Error('observation_stopped');};
const enqueue=work=>{
  const {signal}=observation;
  const run=serial.then(async()=>{
    await stopCleanup;
    check(signal);
    return work(signal);
  });
  serial=run.catch(()=>{});
  return run;
};
async function bounded(promise,ms,reason,signal){
  let timer,onStop;
  const interrupted=new Promise((_,reject)=>{
    if(signal){
      onStop=()=>reject(Error('observation_stopped'));
      if(signal.aborted) onStop();
      else signal.addEventListener('abort',onStop,{once:true});
    }
    timer=setTimeout(()=>reject(Error(reason)),ms);
  });
  try {return await Promise.race([promise,interrupted]);}
  finally {
    clearTimeout(timer);
    if(onStop) signal.removeEventListener('abort',onStop);
  }
}
async function native(message,signal){
  if(signal) check(signal);
  const request=['rebind','hello'].includes(message.kind)
    ? {...message,deadline_ms:Date.now()+NATIVE_TIMEOUT_MS} : message;
  const response=Promise.resolve().then(()=>{
    if(signal) check(signal);
    return chrome.runtime.sendNativeMessage(HOST,request);
  }).catch(error=>{
    if(signal?.aborted) throw Error('observation_stopped');
    console.debug('Bridge Native Messaging',message.kind,error?.message);
    throw Error('native_channel_closed');
  });
  let result;
  try {result=await bounded(response,NATIVE_TIMEOUT_MS,'native_timeout',signal);}
  catch(error){
    if(message.kind==='hello' && ['native_timeout','observation_stopped'].includes(error.message)){
      response.then(late=>{
        if(late?.ok && late.lease)
          revoke({pin:message.chat_id,documentId:message.document_id,lease:late.lease});
      },()=>{});
    }
    throw error;
  }
  if(typeof result?.ok!=='boolean' || (!result.ok && typeof result.error!=='string'))
    throw Error('native_reply_invalid');
  return result;
}
const tabMessage=(tabId,message,options)=>bounded(chrome.tabs.sendMessage(tabId,message,options),
  TAB_TIMEOUT_MS,'tab_response_timeout');
const setStatus=status=>chrome.storage.session.set({status});
const hostGranted=()=>chrome.permissions.contains({origins:[ORIGIN]});
async function activeDocument(tabId,documentId){
  // MessageSender.url can retain the original page URL across pushState.
  const frame=await chrome.webNavigation.getFrame({tabId,frameId:0,
    ...(documentId?{documentId}:{})}).catch(()=>null);
  return frame?.documentId && (!documentId || frame.documentId===documentId) &&
    frame.documentLifecycle==='active' && !frame.errorOccurred?frame:null;
}
function confirmHello(selection,signal){
  const pending={...selection};
  const result=new Promise((resolve,reject)=>Object.assign(pending,{resolve,reject}));
  pendingHello=pending;
  return bounded(result,NATIVE_TIMEOUT_MS+TAB_TIMEOUT_MS,'hello_unconfirmed',signal)
    .finally(()=>{if(pendingHello===pending) pendingHello=null;});
}
const returnKinds=new Set(['return_poll','return_prepare','return_fail','return_commit','return_ack','return_trace','return_probe']);
let returnRevision=0,returnPaused=0;
const pendingReturns=new Set();
const validReturn=pending=>!observationStopped && !returnPaused && !pending.invalid && pending.revision===returnRevision;
const returnScope=session=>({pin:session.pin,binding_id:session.bindingId,document_id:session.documentId});
const sameScope=(a,b)=>a?.pin===b.pin && a.binding_id===b.binding_id && a.document_id===b.document_id;
async function sendToReturnDocument(kind, hint, expected){
  const {session}=await chrome.storage.session.get('session');
  if(kind==='return_tick' && (observationStopped || returnPaused ||
     (expected && (returnWatch!==expected || session?.lease!==expected.session.lease)))) return false;
  if(!session?.bindingId || !session.documentId){
    if(kind==='return_tick') console.debug('Bridge return worker',kind,'scope_missing');
    return;
  }
  try {
    const reply=await tabMessage(session.tabId,{kind,scope:returnScope(session),...(hint?{hint}:{})},
      {documentId:session.documentId,frameId:0});
    if(kind==='return_tick') console.debug('Bridge return worker',kind,reply?.ok?'document_ready':'document_did_not_accept');
    return reply?.ok===true;
  } catch (_) {
    if(kind==='return_tick') console.debug('Bridge return worker',kind,'document_message_failed');
  }
}
let returnWatch, watchRetry, watchDelay=500;
function closeReturnWatch(){
  clearTimeout(watchRetry);
  watchRetry=null;
  const previous=returnWatch;
  returnWatch=null;
  previous?.port.disconnect();
}
function reconnectReturnWatch(){
  if(watchRetry || observationStopped) return;
  watchRetry=setTimeout(()=>{watchRetry=null;void syncReturnWatch();},watchDelay);
  watchDelay=Math.min(watchDelay*2,8000);
}
async function syncReturnWatch(replay=false){
  if(!chrome.runtime.connectNative) return;
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  if(observationStopped || !session?.bindingId || !session?.documentId || !session?.lease ||
     selected?.tabId!==session.tabId || selected.pin!==session.pin){
    closeReturnWatch();
    return;
  }
  if(returnPaused) return;
  if(returnWatch?.session.lease===session.lease){
    if(replay && returnWatch.hint && !returnWatch.accepted) void forwardReturnHint(returnWatch);
    return;
  }
  closeReturnWatch();
  try {
    const port=chrome.runtime.connectNative(HOST);
    const watch={session,port,hint:null,accepted:false};
    returnWatch=watch;
    port.onDisconnect.addListener(()=>{
      const error=chrome.runtime.lastError?.message;
      if(returnWatch!==watch) return;
      returnWatch=null;
      console.debug('Bridge return subscription','disconnected',error||'closed');
      reconnectReturnWatch();
    });
    port.onMessage.addListener(message=>{
      if(returnWatch!==watch) return;
      if(message.kind==='return_watch_closed'){
        closeReturnWatch();
        reconnectReturnWatch();
        return;
      }
      if(message.binding_id!==session.bindingId) return;
      if(message.kind==='return_watch_open') watchDelay=500;
      if(message.kind!=='return_ready' || !/^[a-zA-Z0-9_-]{1,80}$/.test(message.item_id) ||
         !Number.isSafeInteger(message.queued_at_ms) || !Number.isSafeInteger(message.notification_at_ms) ||
         watch.hint?.item_id===message.item_id) return;
      watch.hint={trigger:'native',item_id:message.item_id,queued_at_ms:message.queued_at_ms,
        notification_at_ms:message.notification_at_ms,worker_at_ms:Date.now()};
      watch.accepted=false;
      void forwardReturnHint(watch);
    });
    port.postMessage({kind:'return_subscribe',chat_id:session.pin,document_id:session.documentId,lease:session.lease});
  } catch(error) {
    closeReturnWatch();
    console.debug('Bridge return subscription','connect_failed',error?.message);
    reconnectReturnWatch();
  }
}
async function forwardReturnHint(watch){
  const hint=watch.hint;
  const accepted=await sendToReturnDocument('return_tick',hint,watch);
  if(watch.hint===hint) watch.accepted=watch.accepted || accepted;
}
async function returnSource(sender,scope,pending){
  if(!validReturn(pending) || !sender.tab || sender.frameId!==0 ||
     sender.documentLifecycle!=='active' || !sender.documentId) return null;
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  if(!session?.bindingId || !session.lease || selected?.tabId!==sender.tab.id ||
     session.tabId!==sender.tab.id || selected.pin!==session.pin ||
     session.documentId!==sender.documentId ||
     !sameScope(scope,returnScope(session))) return null;
  const [tab,frame]=await Promise.all([chrome.tabs.get(session.tabId).catch(()=>null),
    activeDocument(session.tabId,session.documentId)]);
  if(!validReturn(pending) || !tab || tab.discarded || tab.status==='loading' ||
     BridgeHandoff.pinOf(frame?.url)!==session.pin) return null;
  return session;
}
async function relayReturn(message,sender){
  const pending={revision:returnRevision,tabId:sender.tab?.id,invalid:false};
  pendingReturns.add(pending);
  try {
    const source=await returnSource(sender,message.scope,pending);
    if(!source || !validReturn(pending)){
      console.debug('Bridge return worker',message.kind,'return_source_changed');
      return {ok:false,error:'return_source_changed'};
    }
    const request={kind:message.kind,chat_id:source.pin,document_id:source.documentId,lease:source.lease};
    if(message.kind==='return_poll') request.insert_guard=message.insert_guard;
    else if(message.kind==='return_probe') request.probe=message.probe;
    else {
      Object.assign(request,{item_id:message.item_id,binding_id:source.bindingId,
        grant:message.grant,payload_sha256:message.payload_sha256});
    }
    if(message.kind==='return_ack') Object.assign(request,{outcome:message.outcome,turn_id:message.turn_id});
    if(Number.isSafeInteger(message.insert_at_ms) && ['return_commit','return_fail'].includes(message.kind))
      request.insert_at_ms=message.insert_at_ms;
    if(message.reason!==undefined && ['return_fail','return_ack'].includes(message.kind)) request.reason=message.reason;
    if(message.diagnostics) request.diagnostics=message.diagnostics;
    const result=await native(request);
    console.debug('Bridge return native',message.kind,result?.ok?'ok':result?.error||'reply_missing');
    if(!result?.ok || ['return_fail','return_ack','return_trace','return_probe'].includes(message.kind)) return result;
    const current=await returnSource(sender,message.scope,pending);
    if(!current || !validReturn(pending) || current.lease!==source.lease ||
       (result.offer && result.offer.binding_id!==source.bindingId))
      return {ok:false,error:'return_source_changed'};
    return {...result,scope:returnScope(source)};
  } finally {
    pendingReturns.delete(pending);
  }
}
function invalidateReturnTab(tabId){
  for(const pending of pendingReturns) if(pending.tabId===tabId) pending.invalid=true;
}
async function revoke(session){
  if(!session?.lease) return {ok:true};
  return native({kind:'stop',chat_id:session.pin,document_id:session.documentId,lease:session.lease})
    .catch(error=>({ok:false,error:error.message}));
}
async function stopObservation(){
  observationStopped=true;
  closeReturnWatch();
  observation.abort();
  observation=new AbortController();
  const {signal}=observation;
  // Only local cleanup is a barrier for subsequent operations. Revoking a lease
  // is independent and qualified by the original document and token.
  const clean=stopCleanup.catch(()=>{}).then(async()=>{
    const {selected,session}=await chrome.storage.session.get(['selected','session']);
    if(selected?.tabId) tabMessage(selected.tabId,{kind:'stop'},
      session?.documentId?{documentId:session.documentId,frameId:0}:undefined).catch(()=>{});
    await chrome.storage.local.set({watch:{pin:null,enabled:false}});
    await chrome.storage.session.clear();
    await setStatus('Наблюдение выключено · проверяю отзыв связи');
    return session;
  });
  stopCleanup=clean;
  const session=await clean;
  const result=await revoke(session);
  if(!signal.aborted)
    await setStatus(result.ok?'Наблюдение выключено':'Наблюдение выключено · отзыв связи не подтверждён');
  return result.ok?{ok:true}:{ok:false,stopped:true,error:result.error||'native_refused'};
}
async function attach(tabId,pin,signal,documentId){
  const frame=await activeDocument(tabId,documentId);
  if(BridgeHandoff.pinOf(frame?.url)!==pin) throw Error('source_mismatch_url_pin');
  pendingHello?.reject(Error('binding_changed'));
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  check(signal);
  if(selected && selected.tabId!==tabId)
    tabMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
  if(session && (session.pin!==pin || selected?.tabId!==tabId)){
    await chrome.storage.session.set({session:null});
    revoke(session);
  }
  check(signal);
  const selection={tabId,pin,documentId:frame.documentId};
  await chrome.storage.session.set({selected:selection,status:'Проверка выбранного чата…'});
  check(signal);
  const target={tabId,documentIds:[frame.documentId]};
  try {
    await bounded(chrome.scripting.executeScript({target,world:'MAIN',files:['return_model.js']}),
      TAB_TIMEOUT_MS,'tab_response_timeout',signal);
  } catch(error) {
    check(signal);
    console.debug('Bridge return model reader unavailable',String(error));
  }
  check(signal);
  await bounded(chrome.scripting.executeScript({target,files:['core.js','return_dom.js','content.js']}),
    TAB_TIMEOUT_MS,'tab_response_timeout',signal);
  check(signal);
  observationStopped=false;
  return selection;
}
async function contentAlive(tabId){
  try { return (await tabMessage(tabId,{kind:'ping'}))?.ok===true; }
  catch(_) { return false; }
}
async function resumeSaved(signal){
  const {watch}=await chrome.storage.local.get('watch');
  if(!watch?.enabled || !watch.pin) return;
  // Idempotent: a live leased document for this chat is already watching. Never re-inject
  // (that resets the baseline) when a tab switch, focus change, or alarm wakes the worker.
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  if(selected && session && selected.pin===watch.pin){
    const live=await chrome.tabs.get(selected.tabId).catch(()=>null);
    if(live && BridgeHandoff.pinOf(live.url)===watch.pin){
      // hello can succeed before the composer exists. A dead script must not keep that lease.
      if(await contentAlive(selected.tabId)) return;
      check(signal);
      await chrome.storage.session.set({session:null});
      revoke(session);
    }
  }
  if(!await hostGranted()){
    check(signal);
    await setStatus('Автонаблюдение ждёт доступ к chatgpt.com — откройте попап и один раз нажмите «Наблюдать»');
    return;
  }
  const tabs=await chrome.tabs.query({url:[ORIGIN]});
  const matches=tabs.filter(tab=>tab.status==='complete' && BridgeHandoff.pinOf(tab.url)===watch.pin);
  const tab=matches.find(item=>item.active)||matches[0];
  if(!tab) return;
  check(signal);
  try {await attach(tab.id,watch.pin,signal);}
  catch(_) {if(!signal.aborted) await setStatus('Сохранённый чат открыт, но наблюдение не внедрилось');}
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id===chrome.runtime.id && returnKinds.has(message?.kind)){
    // Do not hold the capture/STOP queue while Native Messaging is in flight.
    relayReturn(message,sender).then(reply,error=>reply({ok:false,
      error:error.message==='native_channel_closed'?'return_connection_lost':error.message}));
    return true;
  }
  const switching=sender.id===chrome.runtime.id && !sender.tab &&
    sender.url===chrome.runtime.getURL('popup.html') && ['stop','rebind','select'].includes(message?.kind);
  if(switching){
    returnRevision++;
    returnPaused++;
    sendToReturnDocument('return_cancel').catch(()=>{});
  }
  const work=async signal=>{
    if(sender.id!==chrome.runtime.id) throw Error('foreign_extension');
    if(!sender.tab) {
      if(sender.url!==chrome.runtime.getURL('popup.html')) throw Error('foreign_page');
      if(message.kind!=='select' && message.kind!=='rebind') throw Error('unknown_action');
      const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
      const pinStarted=Date.now();
      if(!tab) throw Error('not_GPT_conversation');
      const frame=await activeDocument(tab.id);
      const pin=BridgeHandoff.pinOf(frame?.url);
      if(!pin) throw Error(frame?'not_GPT_conversation':'source_mismatch_url_pin');
      const pinMs=Date.now()-pinStarted;
      if(message.kind==='rebind') {
        const nativeStarted=Date.now();
        const result=await native({kind:'rebind',chat_id:pin},signal);
        const nativeMs=Date.now()-nativeStarted;
        if(!result?.ok || result.pin!==pin) throw Error(result?.error||'native_binding_unconfirmed');
        const {selected}=await chrome.storage.session.get('selected');
        const current=await activeDocument(tab.id,frame.documentId);
        if(BridgeHandoff.pinOf(current?.url)!==pin)
          throw Error('source_mismatch_url_pin');
        check(signal);
        await chrome.storage.local.set({watch:{pin,enabled:true}});
        check(signal);
        await chrome.storage.session.set({selected:null,session:null,diag:[]});
        if(selected?.tabId) tabMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
        check(signal);
        const attachStarted=Date.now();
        const selection=await attach(tab.id,pin,signal,frame.documentId);
        console.debug('Bridge rebind stages', {pinMs:Math.round(pinMs),nativeMs:Math.round(nativeMs),attachMs:Math.round(Date.now()-attachStarted),cdpMs:0});
        return {confirmation:confirmHello(selection,signal)};
      }
      check(signal);
      await chrome.storage.local.set({watch:{pin,enabled:true}});
      const selection=await attach(tab.id,pin,signal,frame.documentId);
      return {confirmation:confirmHello(selection,signal)};
    }
    const {selected,session}=await chrome.storage.session.get(['selected','session']);
    const documentId=selected?.documentId || session?.documentId;
    if(!selected || sender.tab.id!==selected.tabId || sender.frameId!==0 || !sender.documentId || sender.documentLifecycle!=='active' ||
        sender.documentId!==documentId) {
      const reason=!selected?'selection_missing':sender.tab.id!==selected.tabId?'tab_id':
        sender.frameId!==0?'frame_id':sender.documentLifecycle!=='active'?'document_lifecycle':'document_id';
      throw Error('source_mismatch:'+reason);
    }
    const frame=await activeDocument(selected.tabId,documentId);
    if(BridgeHandoff.pinOf(frame?.url)!==selected.pin) throw Error('source_mismatch:url_pin');
    const claimedPin=message.kind==='candidate'?message.event?.chat_id:message.chat_id;
    if(claimedPin!==selected.pin) throw Error('pin_mismatch');
    if(message.kind==='hello') {
      const nativeStarted=Date.now();
      const pending=pendingHello;
      let next;
      try {
        const result=await native({kind:'hello',chat_id:selected.pin,tab_id:sender.tab.id,document_id:documentId},signal);
        if(!result.ok) throw Error(result.error||'native_refused');
        if(typeof result.lease!=='string' || !result.lease) throw Error('native_reply_invalid');
        const bindingId=typeof result.binding_id==='string'?result.binding_id:'';
        next={...selected,documentId,lease:result.lease,bindingId};
        const current=await activeDocument(selected.tabId,documentId);
        if(BridgeHandoff.pinOf(current?.url)!==selected.pin) throw Error('source_mismatch:url_pin');
        check(signal);
        await chrome.storage.session.set({session:next});
      } catch(error) {
        if(next) revoke(next);
        pending?.reject(error);
        throw error;
      }
      // Native pin and this document are verified now. DOM readiness is a separate step:
      // a reply can still be streaming and must not delay chat confirmation.
      check(signal);
      await setStatus('Чат подтверждён · проверяю наблюдение');
      console.debug('Bridge hello native', {nativeMs:Math.round(Date.now()-nativeStarted)});
      pending?.resolve({ok:true});
      return {ok:true,scope:returnScope(next)};
    }
    if(!session || session.pin!==selected.pin || session.documentId!==documentId ||
       (session.bindingId && message.binding_id!==session.bindingId)) throw Error('session_missing');
    if(message.kind==='blocked') {
      const labels={
        page_not_ready:'страница ещё загружается',
        conversation_surface_ambiguous:'на экране несколько лент выбранного чата',
        conversation_surface_missing:'лента выбранного чата не на экране',
        conversation_scope_ambiguous:'несколько областей выбранного чата',
        conversation_scope_pin_mismatch:'область чата принадлежит другому pin',
        message_pin_mismatch:'сообщение из другого чата',
        composer_missing:'композер не найден',
        composer_ambiguous:'композеров несколько',
        message_id_missing:'у сообщения нет native id',
        message_id_duplicate:'повторяется id сообщения',
        message_id_ambiguous:'у сообщения несколько разных id',
        message_content_missing:'текст сообщения не найден',
        message_content_ambiguous:'у сообщения несколько блоков текста',
        assistant_state_missing:'состояние ответа не доказано',
        no_turns:'сообщения чата не найдены',
        generation_active:'генерация ещё идёт',
        not_at_latest:'последнее сообщение не у нижнего края',
        pin_mismatch:'pin снимка не совпал',
        not_selected:'выбор чата не подтверждён',
        not_gpt_conversation:'это не выбранный GPT-чат',
        baseline_or_DOM_unproven:'базовая линия или DOM не доказаны',
        identity_or_order_unproven:'порядок сообщений не доказан'
      };
      const blkDetail=message.detail?(' · '+message.detail):'';
      check(signal);
      await setStatus('Заблокировано: '+(labels[message.reason]||message.reason)+blkDetail);
      const {diag:bdiag=[]}=await chrome.storage.session.get('diag');
      bdiag.push({t:Date.now(),reason:message.reason,id:'',detail:message.detail||''});
      check(signal);
      await chrome.storage.session.set({diag:bdiag.slice(-12)});
      return {ok:true};
    }
    if(message.kind==='note') {
      const n=message.note||{};
      const labels={
        streaming:'ответ генерируется (виден стриминг)',
        state_pending:'состояние ответа ещё не «complete»',
        stabilizing:'текст ответа ещё меняется',
        stabilizing_wait:'жду стабильности текста 300 мс',
        no_streaming_seen:'ответ не прошёл стриминг на глазах расширения (старый или подгруженный из истории)',
        is_baseline_anchor:'это последнее сообщение на момент старта наблюдения — не новая команда',
        marker_missing:'нет оформленной команды Bridge',
        marker_incomplete:'команда ещё без завершающей строки',
        marker_ambiguous:'в ответе несколько командных блоков',
        marker_invalid:'командные маркеры не совпадают',
        anchor_unset:'базовая точка наблюдения не задана',
        snapshot_unproven:'снимок DOM не подтверждён',
        emitted:'команда распознана и передана в Bridge'
      };
      const line=labels[n.reason]||n.reason||'нет данных';
      check(signal);
      await setStatus('Чат подтверждён · наблюдение: '+line);
      const {diag=[]}=await chrome.storage.session.get('diag');
      diag.push({t:Date.now(),reason:n.reason,id:n.id||'',detail:n.detail||''});
      check(signal);
      await chrome.storage.session.set({diag:diag.slice(-12)});
      return {ok:true};
    }
    if(message.kind==='ready') {
      void syncReturnWatch(true);
      const granted=await hostGranted();
      check(signal);
      await setStatus(granted
        ? 'Наблюдение активно · отправка и возврат управляются в пульте Bridge'
        : 'Наблюдение этой вкладки. Чтобы оно возвращалось само, разрешите chatgpt.com');
      return {ok:true};
    }
    if(message.kind!=='candidate') throw Error('unknown_action');
    const event=message.event;
    if(event.chat_id!==selected.pin || event.complete!==true || typeof event.text!=='string' ||
        new TextEncoder().encode(event.text).length>20000) throw Error('invalid_event');
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(event.text))))
      .map(x=>x.toString(16).padStart(2,'0')).join('');
    const key='seen:'+event.chat_id+':'+event.response_id;
    const prior=await chrome.storage.session.get(key); if(prior[key]) throw Error('duplicate');
    check(signal);
    await chrome.storage.session.set({[key]:sha});
    const result=await native({kind:'candidate',lease:session.lease,document_id:sender.documentId,
      ...event,sha256:sha,detected_at_ms:Date.now()},signal);
    const reasons={
      experimental_inbox_full:'входящая очередь заполнена свежими командами',
      pending_or_uncertain:'предыдущая команда ещё выполняется или требует проверки',
      duplicate_response_id:'эта команда уже записана'
    };
    check(signal);
    await setStatus(result.ok?'Команда записана · статус отправки в пульте Bridge':
      'Отказ · '+(reasons[result.error]||nativeFailures[result.error]||result.error));
    return result;
  };
  const {signal}=observation;
  const run=switching && message.kind==='stop'?stopObservation():enqueue(work);
  // hello is itself processed by the serial queue. Only the popup reply waits
  // for it; holding the queue here would prevent hello from ever being handled.
  run.then(result=>result.confirmation||result).finally(()=>{
    if(switching){returnPaused--;void syncReturnWatch(true);}
  }).then(reply,error=>{
    if(!signal.aborted)
      setStatus(nativeFailures[error.message]||'Ошибка/неопределённость: '+error.message).catch(()=>{});
    reply({ok:false,error:error.message});
  });
  return true;
});
// A new document gets a new lease and a new baseline. Saved watch survives Chrome restart.
chrome.tabs.onUpdated.addListener((tabId,change)=>{
 if(change.status==='loading' || change.url) invalidateReturnTab(tabId);
 return enqueue(async signal=>{
  const {watch}=await chrome.storage.local.get('watch');
  const stored=await chrome.storage.session.get(['selected','session']);
  const selected=stored.selected, session=stored.session;
  const pin=watch?.enabled?watch.pin:selected?.pin;
  if(!pin) return;
  check(signal);
  if(change.status==='loading') {
    if(selected?.tabId!==tabId) return;
    await chrome.storage.session.set({session:null});
    revoke(session);
    return;
  }
  if(change.url && selected?.tabId===tabId && BridgeHandoff.pinOf(change.url)!==pin) {
    await chrome.storage.session.set({selected:null,session:null});
    revoke(session);
    return;
  }
  const returned=change.url && BridgeHandoff.pinOf(change.url)===pin && !(selected?.tabId===tabId && session);
  if(change.status!=='complete' && !returned) return;
  const tab=await chrome.tabs.get(tabId);
  if(BridgeHandoff.pinOf(tab.url)!==pin) return;
  // A living document is already watching. A lease whose script has exited is not.
  if(selected?.tabId===tabId && session){
    if(await contentAlive(tabId)) return;
    check(signal);
    await chrome.storage.session.set({session:null});
    revoke(session);
  }
  if(selected?.tabId!==tabId && (!watch?.enabled || !await hostGranted())) return;
  check(signal);
  try {await attach(tabId,pin,signal);}
  catch(_) {if(!signal.aborted) await setStatus('После перезагрузки наблюдение не восстановилось');}
 }).catch(backgroundError);
});
chrome.tabs.onRemoved.addListener(tabId=>{
 invalidateReturnTab(tabId);
 return enqueue(async signal=>{
  const {session,selected}=await chrome.storage.session.get(['session','selected']);
  if(selected?.tabId!==tabId) return;
  check(signal);
  await chrome.storage.session.set({selected:null,session:null});
  revoke(session);
 }).catch(backgroundError);
});
function backgroundError(error){
  if(error.message!=='observation_stopped') console.warn('Bridge observation',error.message);
}
const resume=()=>enqueue(resumeSaved).then(()=>syncReturnWatch()).catch(backgroundError);
chrome.storage.onChanged?.addListener?.((changes,area)=>{
  if(area==='session' && (changes.session || changes.selected)) void syncReturnWatch();
});
chrome.runtime.onStartup.addListener(resume);
// Self-restore observation without the user re-pressing «Наблюдать»: on extension
// install/update, on returning to a GPT tab, on window focus, and on a periodic alarm that
// wakes an evicted service worker. resumeSaved is idempotent, so these only re-inject when
// nothing is currently watching the saved chat. Optional-chaining keeps older Chrome and the
// test's minimal chrome mock working when an API is unavailable.
chrome.runtime.onInstalled?.addListener?.(resume);
chrome.tabs.onActivated?.addListener?.(resume);
chrome.windows?.onFocusChanged?.addListener?.(resume);
chrome.alarms?.onAlarm?.addListener?.(alarm=>{
  if(alarm?.name==='bridge-resume')
    return enqueue(resumeSaved).then(()=>syncReturnWatch())
      .then(()=>sendToReturnDocument('return_tick',{trigger:'alarm',worker_at_ms:Date.now()})).catch(()=>{});
});
if(chrome.alarms?.get) void chrome.alarms.get('bridge-resume')
  .then(alarm=>{if(!alarm) return chrome.alarms.create('bridge-resume',{periodInMinutes:1});}).catch(backgroundError);
else chrome.alarms?.create?.('bridge-resume',{periodInMinutes:1});
console.debug('Bridge return trace ready',chrome.runtime.getManifest?.().version);
resume();
