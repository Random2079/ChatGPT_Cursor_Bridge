importScripts('core.js','return_attachment_chooser.js','capture_trace.js');
const HOST='com.bridge.experimental_handoff';
const ORIGIN='https://chatgpt.com/*';
let serial=Promise.resolve();
let observation=new AbortController(),stopCleanup=Promise.resolve(),observationStopped=false;
let pendingHello;
let registryModeCache, isolatedLeasesDropped=false;
const pendingHellos=new Map();
const NATIVE_TIMEOUT_MS=8000;
const TAB_TIMEOUT_MS=2000;
const nativeFailures={
  native_timeout:'Bridge не ответил вовремя. Результат запроса не подтверждён.',
  native_channel_closed:'Связь с Bridge прервана. Результат запроса не подтверждён.',
  inbox_busy:'Входящая очередь Bridge занята.',
  inbox_unavailable:'Входящая очередь Bridge недоступна.',
};
const check=signal=>{if(signal.aborted) throw Error('observation_stopped');};
// Streaming witness: response ids this observer actually saw in_progress, before the
// content script was re-injected. Scoped to tab+document+chat+binding+epoch and time
// bounded. Only ids are kept, never message text.
const WITNESS_TTL_MS=10*60*1000;
const WITNESS_MAX=32;
const witnessScope=session=>session && session.bindingId && session.documentId &&
  session.pin && Number.isSafeInteger(session.tabId)
  ? [session.tabId,session.documentId,session.pin,session.bindingId,
     Number.isSafeInteger(session.bindingEpoch)?session.bindingEpoch:'-'].join('|') : '';
const witnessKey='streamWitness';
const candidateKey=(pin,id)=>'seen:'+pin+':'+id;
function liveWitness(record,scope,now=Date.now()){
  if(!record || record.scope!==scope || !Array.isArray(record.ids)) return [];
  const fresh=record.ids.filter(item=>item && typeof item.id==='string' &&
    Number.isSafeInteger(item.at) && now-item.at<=WITNESS_TTL_MS);
  return fresh.slice(-WITNESS_MAX).map(item=>({id:item.id,at:item.at}));
}
async function readWitness(session){
  const scope=witnessScope(session);
  if(!scope) return [];
  const stored=await chrome.storage.session.get([witnessKey,'streamWitnesses']);
  const mapped=stored?.streamWitnesses?.[scope];
  const live=liveWitness(mapped?{scope,ids:mapped.ids||[]}:stored?.[witnessKey],scope);
  if(!live.length) return [];
  const attempted=await chrome.storage.session.get(live.map(item=>candidateKey(session.pin,item.id)));
  return live.filter(item=>!attempted[candidateKey(session.pin,item.id)]);
}
const verifiedKey='verifiedSource';
async function saveVerifiedSource(session){
  const scope=witnessScope(session);
  if(!scope) return;
  const record={scope,tabId:session.tabId,documentId:session.documentId,pin:session.pin,
    bindingId:session.bindingId,bindingEpoch:Number.isSafeInteger(session.bindingEpoch)?session.bindingEpoch:null,
    at:Date.now()};
  const stored=await chrome.storage.session.get('verifiedSources');
  const map=stored?.verifiedSources && typeof stored.verifiedSources==='object'?stored.verifiedSources:{};
  map[scope]=record;
  await chrome.storage.session.set({[verifiedKey]:record,verifiedSources:map});
}
async function readVerifiedSource(tabId,documentId,pin){
  const stored=await chrome.storage.session.get([verifiedKey,'verifiedSources']);
  const mapped=Object.values(stored?.verifiedSources||{}).find(record=>
    record && record.tabId===tabId && record.documentId===documentId && record.pin===pin);
  const record=mapped || stored?.[verifiedKey];
  if(!record || record.tabId!==tabId || record.documentId!==documentId || record.pin!==pin) return null;
  if(!Number.isSafeInteger(record.at) || Date.now()-record.at>WITNESS_TTL_MS) return null;
  return {tabId:record.tabId,documentId:record.documentId,pin:record.pin,
    bindingId:record.bindingId,bindingEpoch:record.bindingEpoch};
}
async function rememberWitness(session,responseId,now=Date.now()){
  const scope=witnessScope(session);
  if(!scope || typeof responseId!=='string' || !responseId) return [];
  const stored=await chrome.storage.session.get([witnessKey,'streamWitnesses']);
  const mapped=stored?.streamWitnesses?.[scope];
  const legacy=stored?.[witnessKey];
  const current=mapped?{scope,ids:mapped.ids||[]}:(legacy?.scope===scope?legacy:null);
  // Keep the original observation time of every id that is still alive. Only a new
  // streaming observation of this id may move its timestamp forward.
  const kept=liveWitness(current,scope,now).filter(item=>item.id!==responseId);
  const next=[...kept,{id:responseId,at:now}].slice(-WITNESS_MAX);
  const map=stored?.streamWitnesses && typeof stored.streamWitnesses==='object'?{...stored.streamWitnesses}:{};
  map[scope]={scope,ids:next};
  await chrome.storage.session.set({[witnessKey]:{scope,ids:next},streamWitnesses:map});
  return next.map(item=>item.id);
}
async function forgetWitness(responseId,session){
  const stored=await chrome.storage.session.get([witnessKey,'streamWitnesses']);
  const scope=witnessScope(session);
  const map=stored?.streamWitnesses && typeof stored.streamWitnesses==='object'?{...stored.streamWitnesses}:{};
  if(scope && map[scope] && Array.isArray(map[scope].ids)){
    map[scope]={scope,ids:map[scope].ids.filter(item=>item && item.id!==responseId)};
  }
  const record=stored?.[witnessKey];
  const patch={streamWitnesses:map};
  if(record && Array.isArray(record.ids) && (!scope || record.scope===scope)){
    const ids=record.ids.filter(item=>item && item.id!==responseId);
    if(ids.length!==record.ids.length) patch[witnessKey]={scope:record.scope,ids};
  }
  await chrome.storage.session.set(patch);
}
async function clearWitness(session){
  try {
    if(session){
      const scope=witnessScope(session);
      const stored=await chrome.storage.session.get([witnessKey,verifiedKey,'verifiedSources','streamWitnesses']);
      const verified=stored?.verifiedSources && typeof stored.verifiedSources==='object'?{...stored.verifiedSources}:{};
      const witnesses=stored?.streamWitnesses && typeof stored.streamWitnesses==='object'?{...stored.streamWitnesses}:{};
      if(scope){ delete verified[scope]; delete witnesses[scope]; }
      const patch={verifiedSources:verified,streamWitnesses:witnesses};
      if(scope && stored?.[witnessKey]?.scope===scope) patch[witnessKey]=null;
      if(scope && stored?.[verifiedKey]?.scope===scope) patch[verifiedKey]=null;
      await chrome.storage.session.set(patch);
      return;
    }
    await chrome.storage.session.set({[witnessKey]:null,[verifiedKey]:null,verifiedSources:{},streamWitnesses:{}});
  } catch (_) { /* diagnostics only */ }
}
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
    if(message.kind==='candidate'){
      const scope={document_id:message.document_id,response_id:message.response_id};
      if(message.visual_path) persistCapture({stage:'visual',reason:'visual_ready',...scope});
      persistCapture({stage:'transfer',reason:'candidate_forwarded',...scope});
    }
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
          revoke({pin:message.chat_id,documentId:message.document_id,lease:late.lease,
            bindingId:late.binding_id,bindingEpoch:late.binding_epoch});
      },()=>{});
    }
    throw error;
  }
  if(typeof result?.ok!=='boolean' || (!result.ok && typeof result.error!=='string'))
    throw Error('native_reply_invalid');
  return result;
}
const captureTrace=typeof createCaptureTrace==='function' && chrome.storage.local
  ? createCaptureTrace(chrome.storage.local,events=>native({kind:'capture_trace',events})) : null;
const persistCapture=event=>captureTrace?.record(event);
const traceDocumentChange=session=>{
  if(session) persistCapture({stage:'source',reason:'document_changed',
    document_id:session.documentId,binding_id:session.bindingId});
};
const tabMessage=(tabId,message,options)=>bounded(chrome.tabs.sendMessage(tabId,message,options),
  TAB_TIMEOUT_MS,'tab_response_timeout');
const setStatus=status=>chrome.storage.session.set({status});
const diagnosticId=value=>typeof value==='string' && /^[A-Za-z0-9_-]{1,80}$/.test(value)?value:'';
async function captureDiagnostic(signal,reason,id,detail=''){
  if(signal.aborted) return;
  const entry={t:Date.now(),reason,id:diagnosticId(id),detail};
  console.debug('Bridge capture',entry);
  try {
    const {diag=[]}=await bounded(chrome.storage.session.get('diag'),TAB_TIMEOUT_MS,'capture_log_timeout',signal);
    check(signal);
    await bounded(chrome.storage.session.set({diag:[...diag,entry].slice(-12)}),
      TAB_TIMEOUT_MS,'capture_log_timeout',signal);
  } catch (_) { /* Diagnostics do not determine the reply. */ }
}
const hostGranted=()=>chrome.permissions.contains({origins:[ORIGIN]});
async function registryMode(signal){
  if(registryModeCache) return registryModeCache;
  try {
    const result=await native({kind:'channel_registry'},signal);
    registryModeCache=result?.ok && result.mode==='isolated'?'isolated':'single';
  } catch (_) {
    registryModeCache='single';
  }
  return registryModeCache;
}
const isIsolated=async signal=>(await registryMode(signal))==='isolated';
async function isolatedActive(signal){
  const pins=await watchPins();
  const channels=await readChannels();
  if(!pins.length && !Object.keys(channels).length) return false;
  return isIsolated(signal);
}
async function readChannels(){
  const stored=await chrome.storage.session.get('channels');
  return stored?.channels && typeof stored.channels==='object'?stored.channels:{};
}
async function writeChannels(channels){
  await chrome.storage.session.set({channels});
}
function channelForTab(channels,tabId){
  return Object.values(channels||{}).find(row=>row && row.tabId===tabId) || null;
}
function channelForPin(channels,pin){
  return pin && channels?.[pin] ? channels[pin] : null;
}
async function watchPins(){
  const stored=await chrome.storage.local.get('watchPins');
  return Array.isArray(stored?.watchPins)?stored.watchPins.filter(pin=>typeof pin==='string' && pin):[];
}
async function rememberWatchPin(pin){
  const pins=await watchPins();
  if(!pins.includes(pin)) pins.push(pin);
  await chrome.storage.local.set({watchPins:pins});
}
async function forgetWatchPin(pin){
  const pins=(await watchPins()).filter(item=>item!==pin);
  await chrome.storage.local.set({watchPins:pins});
}
async function uniqueTabForPin(pin){
  const tabs=await chrome.tabs.query({url:[ORIGIN]});
  const matches=tabs.filter(tab=>tab.status==='complete' && BridgeHandoff.pinOf(tab.url)===pin);
  return matches.length===1?matches[0]:null;
}
async function dropIsolatedLeases(){
  const channels=await readChannels();
  const next={};
  for(const [pin,row] of Object.entries(channels)){
    if(!row) continue;
    next[pin]={tabId:row.tabId,pin:row.pin,documentId:row.documentId};
  }
  await writeChannels(next);
  isolatedLeasesDropped=true;
}
async function observationScope(sender){
  if(!await isolatedActive()){
    const stored=await chrome.storage.session.get(['selected','session']);
    return {selected:stored.selected,session:stored.session,isolated:false};
  }
  const channels=await readChannels();
  const selected=sender?.tab?channelForTab(channels,sender.tab.id):null;
  const session=selected?.lease?selected:null;
  return {selected,session,isolated:true,channels};
}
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
  if(registryModeCache==='isolated'){
    pendingHellos.set(selection.tabId,pending);
    return bounded(result,NATIVE_TIMEOUT_MS+TAB_TIMEOUT_MS,'hello_unconfirmed',signal)
      .finally(()=>{if(pendingHellos.get(selection.tabId)===pending) pendingHellos.delete(selection.tabId);});
  }
  pendingHello=pending;
  return bounded(result,NATIVE_TIMEOUT_MS+TAB_TIMEOUT_MS,'hello_unconfirmed',signal)
    .finally(()=>{if(pendingHello===pending) pendingHello=null;});
}
function pendingHelloFor(tabId){
  return registryModeCache==='isolated'?pendingHellos.get(tabId):pendingHello;
}
const returnKinds=new Set(['return_poll','return_prepare','return_fail','return_commit','return_ack','return_trace','return_probe','return_chunk']);
let returnRevision=0,returnPaused=0;
const pendingReturns=new Set();
const validReturn=pending=>!observationStopped && !returnPaused && !pending.invalid && pending.revision===returnRevision;
const bindingStamp=session=>Number.isSafeInteger(session.bindingEpoch)
  ? {binding_id:session.bindingId,binding_epoch:session.bindingEpoch} : {};
const returnScope=session=>({pin:session.pin,binding_id:session.bindingId,
  document_id:session.documentId,...bindingStamp(session)});
const sameScope=(a,b)=>a?.pin===b.pin && a.binding_id===b.binding_id &&
  a.document_id===b.document_id && a.binding_epoch===b.binding_epoch;
async function isolatedReturnMode(){
  return registryModeCache==='isolated' || await isolatedActive().catch(()=>false);
}
async function sendToReturnDocument(kind, hint, expected){
  const isolated=await isolatedReturnMode();
  if(isolated && !expected?.session){
    const channels=await readChannels();
    let any=false;
    for(const session of Object.values(channels)){
      if(!session?.lease || !session.documentId) continue;
      any=await sendToReturnDocument(kind,hint,{session,port:returnWatches.get(session.pin)?.port}) || any;
    }
    return any;
  }
  const session=isolated?expected.session:(await chrome.storage.session.get('session')).session;
  const watch=isolated?returnWatches.get(session?.pin):returnWatch;
  if(kind==='return_tick' && (observationStopped || (!isolated && returnPaused) ||
     (expected && (watch!==expected || session?.lease!==expected.session.lease)))) return false;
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
const returnWatches=new Map();
function closeReturnWatch(pin){
  if(typeof pin==='string' && pin){
    const previous=returnWatches.get(pin);
    returnWatches.delete(pin);
    previous?.port.disconnect();
    return;
  }
  clearTimeout(watchRetry);
  watchRetry=null;
  const previous=returnWatch;
  returnWatch=null;
  previous?.port.disconnect();
  for(const watch of returnWatches.values()) watch.port.disconnect();
  returnWatches.clear();
}
function reconnectReturnWatch(){
  if(watchRetry || observationStopped) return;
  watchRetry=setTimeout(()=>{watchRetry=null;void syncReturnWatch();},watchDelay);
  watchDelay=Math.min(watchDelay*2,8000);
}
function openReturnWatch(session,isolated){
  const port=chrome.runtime.connectNative(HOST);
  const watch={session,port,hint:null,accepted:false};
  if(isolated) returnWatches.set(session.pin,watch);
  else returnWatch=watch;
  port.onDisconnect.addListener(()=>{
    const error=chrome.runtime.lastError?.message;
    if(isolated){
      if(returnWatches.get(session.pin)!==watch) return;
      returnWatches.delete(session.pin);
    } else {
      if(returnWatch!==watch) return;
      returnWatch=null;
    }
    console.debug('Bridge return subscription','disconnected',error||'closed');
    reconnectReturnWatch();
  });
  port.onMessage.addListener(message=>{
    if(isolated){ if(returnWatches.get(session.pin)!==watch) return; }
    else if(returnWatch!==watch) return;
    if(message.kind==='return_watch_closed'){
      closeReturnWatch(isolated?session.pin:undefined);
      reconnectReturnWatch();
      return;
    }
    if(message.binding_id!==session.bindingId || message.binding_epoch!==session.bindingEpoch) return;
    if(message.kind==='return_watch_open') watchDelay=500;
    if(message.kind!=='return_ready' || !/^[a-zA-Z0-9_-]{1,80}$/.test(message.item_id) ||
       !Number.isSafeInteger(message.queued_at_ms) || !Number.isSafeInteger(message.notification_at_ms) ||
       watch.hint?.item_id===message.item_id) return;
    watch.hint={trigger:'native',item_id:message.item_id,queued_at_ms:message.queued_at_ms,
      notification_at_ms:message.notification_at_ms,worker_at_ms:Date.now()};
    watch.accepted=false;
    void forwardReturnHint(watch);
  });
  port.postMessage({kind:'return_subscribe',chat_id:session.pin,document_id:session.documentId,lease:session.lease,
    ...bindingStamp(session)});
  return watch;
}
async function syncIsolatedReturnWatches(replay=false){
  const channels=await readChannels();
  const live=new Map();
  for(const session of Object.values(channels)){
    if(session?.pin && session.bindingId && session.documentId && session.lease)
      live.set(session.pin,session);
  }
  for(const pin of [...returnWatches.keys()]){
    const watch=returnWatches.get(pin);
    const session=live.get(pin);
    if(!session || watch?.session.lease!==session.lease) closeReturnWatch(pin);
  }
  if(!live.size) return;
  for(const session of live.values()){
    const existing=returnWatches.get(session.pin);
    if(existing?.session.lease===session.lease){
      if(replay && existing.hint && !existing.accepted) void forwardReturnHint(existing);
      continue;
    }
    try { openReturnWatch(session,true); }
    catch(error) {
      closeReturnWatch(session.pin);
      console.debug('Bridge return subscription','connect_failed',error?.message);
      reconnectReturnWatch();
    }
  }
}
async function syncReturnWatch(replay=false){
  if(!chrome.runtime.connectNative) return;
  if(await isolatedReturnMode()){
    if(observationStopped){ closeReturnWatch(); return; }
    return syncIsolatedReturnWatches(replay);
  }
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
  try { openReturnWatch(session,false); }
  catch(error) {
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
  let selected,session;
  if(await isolatedReturnMode()){
    const channels=await readChannels();
    selected=channelForTab(channels,sender.tab.id);
    session=selected?.lease?selected:null;
  } else {
    ({selected,session}=await chrome.storage.session.get(['selected','session']));
  }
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
    if(message.binding_id && message.binding_id!==source.bindingId)
      return {ok:false,error:'return_source_changed'};
    const request={kind:message.kind,chat_id:source.pin,document_id:source.documentId,lease:source.lease,
      ...bindingStamp(source)};
    if(message.kind==='return_poll') request.insert_guard=message.insert_guard;
    else if(message.kind==='return_probe') request.probe=message.probe;
    else {
      Object.assign(request,{item_id:message.item_id,binding_id:source.bindingId,
        grant:message.grant,payload_sha256:message.payload_sha256});
    }
    if(message.kind==='return_ack') Object.assign(request,{outcome:message.outcome,turn_id:message.turn_id});
    if(message.kind==='return_chunk') Object.assign(request,{attachment:message.attachment,index:message.index});
    if(Number.isSafeInteger(message.insert_at_ms) && ['return_commit','return_fail'].includes(message.kind))
      request.insert_at_ms=message.insert_at_ms;
    if(message.reason!==undefined && ['return_fail','return_ack'].includes(message.kind)) request.reason=message.reason;
    if(message.diagnostics) request.diagnostics=message.diagnostics;
    const result=await native(request);
    const commitTrace=message.kind==='return_commit' && result?.committed &&
      result.commit_trace_ms && typeof result.commit_trace_ms==='object' && !Array.isArray(result.commit_trace_ms)
      ?result.commit_trace_ms:null;
    if(commitTrace) commitTrace.worker_native_received=Date.now();
    console.debug('Bridge return native',message.kind,result?.ok?'ok':result?.error||'reply_missing');
    if(!result?.ok || ['return_fail','return_ack','return_trace','return_probe'].includes(message.kind)) return result;
    const current=await returnSource(sender,message.scope,pending);
    if(!current || !validReturn(pending) || current.lease!==source.lease ||
       (result.offer && (result.offer.binding_id!==source.bindingId ||
         result.offer.binding_epoch!==source.bindingEpoch)))
      return {ok:false,error:'return_source_changed'};
    if(commitTrace) commitTrace.worker_reply_ready=Date.now();
    return {...result,scope:returnScope(source)};
  } finally {
    pendingReturns.delete(pending);
  }
}
const attachmentChoosers=new Set();
async function prepareReturnAttachment(message,sender){
  if(!/^[a-f0-9-]{36}$/.test(message.token||'')) return {ok:false,error:'attachment_token_invalid'};
  const pending={revision:returnRevision,tabId:sender.tab?.id,invalid:false};
  const tabId=pending.tabId;
  if(attachmentChoosers.has(tabId)) return {ok:false,error:'attachment_chooser_busy'};
  attachmentChoosers.add(tabId);
  pendingReturns.add(pending);
  try {
    const source=await returnSource(sender,message.scope,pending);
    if(!source) throw Error('return_source_changed');
    if(message.binding_id && message.binding_id!==source.bindingId) throw Error('return_source_changed');
    const guard=async()=>{
      const current=await returnSource(sender,message.scope,pending);
      if(!current || current.lease!==source.lease) throw Error('return_source_changed');
    };
    const locate=kind=>tabMessage(tabId,{kind:'return_attachment_control',scope:message.scope,
      token:message.token,control:kind},{documentId:source.documentId,frameId:0});
    const authorize=async()=>{
      // Reuse a read-only chunk request as a grant check before opening the chooser
      // and again before handing the input to the content script. No file paths cross the relay.
      const reply=await native({kind:'return_chunk',chat_id:source.pin,document_id:source.documentId,
        lease:source.lease,binding_id:source.bindingId,grant:message.grant,item_id:message.item_id,
        payload_sha256:message.payload_sha256,attachment:0,index:0,...bindingStamp(source)});
      if(!reply.ok) throw Error(reply.error);
      await guard();
    };
    await authorize();
    await openReturnFileChooser(chrome.debugger,{tabId},{token:message.token,locate,guard});
    await authorize();
    return {ok:true};
  } finally {
    pendingReturns.delete(pending);
    attachmentChoosers.delete(tabId);
  }
}
function invalidateReturnTab(tabId){
  for(const pending of pendingReturns) if(pending.tabId===tabId) pending.invalid=true;
}
async function revoke(session){
  if(!session?.lease) return {ok:true};
  return native({kind:'stop',chat_id:session.pin,document_id:session.documentId,lease:session.lease,
    ...bindingStamp(session)})
    .catch(error=>({ok:false,error:error.message}));
}
async function stopIsolatedChannel(pin){
  const channels=await readChannels();
  const session=channelForPin(channels,pin);
  if(session?.tabId) tabMessage(session.tabId,{kind:'stop'},
    session.documentId?{documentId:session.documentId,frameId:0}:undefined).catch(()=>{});
  if(session) {
    delete channels[pin];
    await writeChannels(channels);
    closeReturnWatch(pin);
    await clearWitness(session);
    traceDocumentChange(session);
    return revoke(session);
  }
  return {ok:true};
}
async function popupStatus(){
  const isolated=await isIsolated();
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab) return {ok:true,isolated,connected:false,reason:'not_GPT_conversation',
    status:'Откройте нужный чат ChatGPT и повторите подключение.'};
  const frame=await activeDocument(tab.id);
  const pin=BridgeHandoff.pinOf(frame?.url);
  if(!pin) return {ok:true,isolated,connected:false,
    reason:frame?'not_GPT_conversation':'source_mismatch_url_pin',
    status:'Откройте нужный чат ChatGPT и повторите подключение.'};
  if(isolated){
    const tabs=await chrome.tabs.query({url:[ORIGIN]});
    const samePin=tabs.filter(item=>item.status==='complete' && BridgeHandoff.pinOf(item.url)===pin);
    if(samePin.length!==1 || samePin[0].id!==tab.id)
      return {ok:true,isolated:true,pin,connected:false,reason:'document_owner_busy',
        status:'Идентичность беседы не подтверждена: две вкладки одного чата.'};
    const channels=await readChannels();
    const live=channelForPin(channels,pin);
    const watching=(await watchPins()).includes(pin);
    const connected=Boolean(watching && live?.lease && live.tabId===tab.id &&
      live.documentId===frame.documentId);
    return {ok:true,isolated:true,pin,connected,
      status:connected?'Этот чат подключён':'Этот чат не подключён'};
  }
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  const connected=Boolean(selected?.tabId===tab.id && session?.pin===pin && session?.lease);
  return {ok:true,isolated:false,pin,connected,
    status:connected?'Этот чат подключён':'Этот чат не подключён'};
}
async function disconnectCurrentConversation(signal){
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab) throw Error('not_GPT_conversation');
  const frame=await activeDocument(tab.id);
  const pin=BridgeHandoff.pinOf(frame?.url);
  if(!pin) throw Error(frame?'not_GPT_conversation':'source_mismatch_url_pin');
  const tabs=await chrome.tabs.query({url:[ORIGIN]});
  const samePin=tabs.filter(item=>item.status==='complete' && BridgeHandoff.pinOf(item.url)===pin);
  if(samePin.length!==1 || samePin[0].id!==tab.id) throw Error('document_owner_busy');
  check(signal);
  await forgetWatchPin(pin);
  const result=await stopIsolatedChannel(pin);
  if(!signal.aborted)
    await setStatus(result?.ok?'Этот чат отключён':
      'Этот чат отключён · отзыв связи не подтверждён');
  return result?.ok===false
    ? {ok:false,stopped:true,error:result.error||'native_refused'}
    : {ok:true,disconnected:true};
}
async function stopObservation(){
  observationStopped=true;
  closeReturnWatch();
  observation.abort();
  observation=new AbortController();
  const {signal}=observation;
  const isolated=await isolatedActive().catch(()=>false);
  // Only local cleanup is a barrier for subsequent operations. Revoking a lease
  // is independent and qualified by the original document and token.
  const clean=stopCleanup.catch(()=>{}).then(async()=>{
    if(isolated){
      const channels=await readChannels();
      for(const session of Object.values(channels)){
        if(session?.tabId) tabMessage(session.tabId,{kind:'stop'},
          session.documentId?{documentId:session.documentId,frameId:0}:undefined).catch(()=>{});
      }
      await clearWitness();
      await chrome.storage.local.set({watch:{pin:null,enabled:false},watchPins:[]});
      await chrome.storage.session.clear();
      await setStatus('Наблюдение выключено · проверяю отзыв связи');
      return Object.values(channels);
    }
    const {selected,session}=await chrome.storage.session.get(['selected','session']);
    if(selected?.tabId) tabMessage(selected.tabId,{kind:'stop'},
      session?.documentId?{documentId:session.documentId,frameId:0}:undefined).catch(()=>{});
    await clearWitness();
    await chrome.storage.local.set({watch:{pin:null,enabled:false}});
    await chrome.storage.session.clear();
    await setStatus('Наблюдение выключено · проверяю отзыв связи');
    return session;
  });
  stopCleanup=clean;
  const session=await clean;
  const results=isolated
    ? await Promise.all((session||[]).map(item=>revoke(item)))
    : [await revoke(session)];
  const failed=results.find(item=>!item.ok);
  if(!signal.aborted)
    await setStatus(!failed?'Наблюдение выключено':'Наблюдение выключено · отзыв связи не подтверждён');
  return !failed?{ok:true}:{ok:false,stopped:true,error:failed.error||'native_refused'};
}
async function attachIsolated(tabId,pin,signal,documentId){
  const frame=await activeDocument(tabId,documentId);
  if(BridgeHandoff.pinOf(frame?.url)!==pin) throw Error('source_mismatch_url_pin');
  pendingHellos.get(tabId)?.reject(Error('binding_changed'));
  const channels=await readChannels();
  const owned=channelForPin(channels,pin);
  if(owned && owned.tabId!==tabId && owned.lease) throw Error('document_owner_busy');
  const occupant=channelForTab(channels,tabId);
  check(signal);
  if(occupant && occupant.pin!==pin){
    await native({kind:'observe_document',chat_id:pin,document_id:occupant.documentId,tab_id:tabId},signal)
      .catch(()=>{});
    await stopIsolatedChannel(occupant.pin);
  } else if(owned && (owned.tabId!==tabId || owned.documentId!==frame.documentId)){
    await stopIsolatedChannel(pin);
  }
  check(signal);
  const selection={tabId,pin,documentId:frame.documentId};
  const next=await readChannels();
  next[pin]=selection;
  await writeChannels(next);
  await setStatus('Проверка выбранного чата…');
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
async function attach(tabId,pin,signal,documentId){
  if(await isolatedActive(signal) || registryModeCache==='isolated')
    return attachIsolated(tabId,pin,signal,documentId);
  const frame=await activeDocument(tabId,documentId);
  if(BridgeHandoff.pinOf(frame?.url)!==pin) throw Error('source_mismatch_url_pin');
  pendingHello?.reject(Error('binding_changed'));
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  check(signal);
  if(selected && selected.tabId!==tabId)
    tabMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
  if(session && (session.pin!==pin || selected?.tabId!==tabId)){
    await chrome.storage.session.set({session:null});
    await clearWitness();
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
async function resumeIsolated(signal){
  if(!isolatedLeasesDropped) await dropIsolatedLeases();
  const pins=await watchPins();
  if(!pins.length) return;
  if(!await hostGranted()){
    check(signal);
    await setStatus('Автонаблюдение ждёт доступ к chatgpt.com — откройте попап и один раз нажмите «Наблюдать»');
    return;
  }
  const channels=await readChannels();
  for(const pin of pins){
    check(signal);
    const live=channelForPin(channels,pin);
    if(live?.lease && live.tabId){
      const tab=await chrome.tabs.get(live.tabId).catch(()=>null);
      if(tab && BridgeHandoff.pinOf(tab.url)===pin && await contentAlive(live.tabId)){
        try {
          const refreshed=await native({kind:'hello',chat_id:pin,tab_id:live.tabId,
            document_id:live.documentId,...(live.bindingId?{binding_id:live.bindingId}:{}),
            ...(Number.isSafeInteger(live.bindingEpoch)?{binding_epoch:live.bindingEpoch}:{})},signal);
          if(refreshed?.ok && refreshed.lease){
            const next=await readChannels();
            next[pin]={...live,lease:refreshed.lease,bindingId:refreshed.binding_id||live.bindingId,
              ...(refreshed.binding_epoch!==undefined?{bindingEpoch:refreshed.binding_epoch}:{})};
            await writeChannels(next);
          }
        } catch (_) { /* TTL refresh failure is retried on the next alarm. */ }
        continue;
      }
    }
    const tab=await uniqueTabForPin(pin);
    if(!tab) continue;
    try {await attach(tab.id,pin,signal);}
    catch(_) {if(!signal.aborted) await setStatus('Сохранённый чат открыт, но наблюдение не внедрилось');}
  }
}
async function resumeSaved(signal){
  if((await watchPins()).length && await isIsolated(signal)) return resumeIsolated(signal);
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
  if(sender.id===chrome.runtime.id && !sender.tab &&
     sender.url===chrome.runtime.getURL('popup.html') && message?.kind==='popup_status'){
    popupStatus().then(reply,error=>reply({ok:false,error:error.message}));
    return true;
  }
  if(sender.id===chrome.runtime.id && message?.kind==='capture_notes'){
    if(!captureTrace || !sender.tab || sender.frameId!==0 || !sender.documentId ||
      sender.documentLifecycle!=='active' || !Array.isArray(message.notes)) return;
    // Read the verified session without putting diagnostics in the observation/STOP queue.
    observationScope(sender).then(async ({selected,session})=>{
      if(selected?.tabId!==sender.tab.id || session?.documentId!==sender.documentId ||
        session.pin!==message.chat_id || (session.bindingId||'')!==(message.binding_id||'')) return {ok:false};
      const frame=await activeDocument(selected.tabId,session.documentId);
      if(BridgeHandoff.pinOf(frame?.url)!==session.pin) return {ok:false};
      const scope={document_id:sender.documentId,binding_id:session.bindingId};
      const records=[];
      for(const note of message.notes.slice(0,32)){
        if(!note || typeof note!=='object') continue;
        const row={...scope,response_id:note.id,at_ms:note.at};
        if(note.id) records.push(persistCapture({stage:'decision',reason:'detected',...row}));
        records.push(persistCapture({stage:'decision',reason:note.reason,cause:note.detail,...row}));
      }
      await Promise.all(records);
      return {ok:true};
    }).then(reply,()=>reply({ok:false}));
    return true;
  }
  if(sender.id===chrome.runtime.id && message?.kind==='return_attachment_chooser'){
    prepareReturnAttachment(message,sender).then(reply,error=>reply({ok:false,
      error:/^(attachment_|return_|native_)[a-z0-9_]{1,70}$/.test(error.message)?
        error.message:'attachment_debugger_failed'}));
    return true;
  }
  if(sender.id===chrome.runtime.id && returnKinds.has(message?.kind)){
    // Do not hold the capture/STOP queue while Native Messaging is in flight.
    relayReturn(message,sender).then(reply,error=>reply({ok:false,
      error:error.message==='native_channel_closed'?'return_connection_lost':error.message}));
    return true;
  }
  const switching=sender.id===chrome.runtime.id && !sender.tab &&
    sender.url===chrome.runtime.getURL('popup.html') && ['stop','rebind','select'].includes(message?.kind);
  let pausedReturn=false;
  if(switching){
    if(registryModeCache==='isolated'){
      chrome.tabs.query({active:true,currentWindow:true}).then(([tab])=>{
        if(!tab) return;
        invalidateReturnTab(tab.id);
        tabMessage(tab.id,{kind:'return_cancel'}).catch(()=>{});
      }).catch(()=>{});
    } else {
      returnRevision++;
      returnPaused++;
      pausedReturn=true;
      sendToReturnDocument('return_cancel').catch(()=>{});
    }
  }
  let candidateStage='capture_worker_rejected', verifiedBinding='';
  const audit=(stage,reason,{response_id,cause,inbox_id}={})=>persistCapture({
    stage,reason,response_id,cause,inbox_id,document_id:sender.documentId,binding_id:verifiedBinding});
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
      if(await isIsolated(signal)){
        const tabs=await chrome.tabs.query({url:[ORIGIN]});
        const samePin=tabs.filter(item=>item.status==='complete' && BridgeHandoff.pinOf(item.url)===pin);
        if(samePin.length!==1 || samePin[0].id!==tab.id) throw Error('document_owner_busy');
        const registered=await native({kind:'connect_channel',chat_id:pin},signal);
        if(!registered?.ok || (registered.pin && registered.pin!==pin))
          throw Error(registered?.error||'native_binding_unconfirmed');
        await rememberWatchPin(pin);
        const selection=await attach(tab.id,pin,signal,frame.documentId);
        return {confirmation:confirmHello(selection,signal)};
      }
      if(message.kind==='rebind') {
        const nativeStarted=Date.now();
        const result=await native({kind:'rebind',chat_id:pin},signal);
        const nativeMs=Date.now()-nativeStarted;
        if(!result?.ok || result.pin!==pin) throw Error(result?.error||'native_binding_unconfirmed');
        const {selected,session}=await chrome.storage.session.get(['selected','session']);
        const current=await activeDocument(tab.id,frame.documentId);
        if(BridgeHandoff.pinOf(current?.url)!==pin)
          throw Error('source_mismatch_url_pin');
        check(signal);
        await chrome.storage.local.set({watch:{pin,enabled:true}});
        check(signal);
        await chrome.storage.session.set({selected:null,session:null,diag:[]});
        traceDocumentChange(session);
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
    const {selected,session,isolated}=await observationScope(sender);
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
      const pending=pendingHelloFor(sender.tab.id);
      let next;
      try {
        const version=chrome.runtime.getManifest?.().version;
        const build=typeof message.build==='string' && /^[a-f0-9]{64}$/.test(message.build)?message.build:'';
        const build_error=['runtime_incomplete','digest_failed'].includes(message.build_error)?
          message.build_error:'build_not_reported';
        const extension_build=version?{version,build,chooser_loaded:typeof openReturnFileChooser==='function' &&
          chrome.runtime.getManifest().permissions?.includes('debugger')===true,...(build?{}:{build_error})}:null;
        const result=await native({kind:'hello',chat_id:selected.pin,tab_id:sender.tab.id,
          document_id:documentId,...(extension_build?{extension_build}:{})},signal);
        if(!result.ok) throw Error(result.error||'native_refused');
        if(typeof result.lease!=='string' || !result.lease) throw Error('native_reply_invalid');
        const bindingId=typeof result.binding_id==='string'?result.binding_id:'';
        const bindingEpoch=result.binding_epoch;
        if(bindingEpoch!==undefined && (!Number.isSafeInteger(bindingEpoch) || bindingEpoch<1 || !bindingId))
          throw Error('native_reply_invalid');
        next={...selected,documentId,lease:result.lease,bindingId,
          ...(bindingEpoch!==undefined?{bindingEpoch}:{})};
        const current=await activeDocument(selected.tabId,documentId);
        if(BridgeHandoff.pinOf(current?.url)!==selected.pin) throw Error('source_mismatch:url_pin');
        check(signal);
        if(isolated){
          const channels=await readChannels();
          channels[selected.pin]=next;
          await writeChannels(channels);
        } else {
          await chrome.storage.session.set({session:next});
        }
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
      verifiedBinding=next.bindingId;
      await saveVerifiedSource(next);
      audit('source','source_verified');
      void syncReturnWatch(true);
      return {ok:true,scope:returnScope(next),witness:await readWitness(next)};
    }
    if(message.kind==='note' && message.note?.reason==='streaming' &&
       typeof message.note?.id==='string' && message.note.id){
      // Persist the witness before any session check. M9.13.3 lost this proof exactly
      // because the note arrived after the worker dropped the session (session_missing).
      // Only the last verified source for this same document is trusted, and the sender
      // must still carry that binding: a stale content script after a real rebind must
      // not witness for the new binding.
      const verified=await readVerifiedSource(sender.tab.id,documentId,selected.pin);
      const sameBinding=verified && typeof message.binding_id==='string' &&
        message.binding_id===verified.bindingId &&
        (message.binding_epoch===undefined || message.binding_epoch===verified.bindingEpoch);
      if(sameBinding) await rememberWitness(verified,message.note.id);
    }
    if(!session || session.pin!==selected.pin || session.documentId!==documentId ||
       (session.bindingId && message.binding_id!==session.bindingId)) throw Error('session_missing');
    verifiedBinding=session.bindingId;
    if(message.kind==='blocked') {
      audit('decision',message.reason);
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
      audit('decision',n.reason,{response_id:n.id,cause:n.detail});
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
      audit('source','baseline_seeded',{response_id:message.anchor_id});
      if(Array.isArray(message.recovered_ids) && message.recovered_ids.length)
        audit('source','witness_recovered',{response_id:String(message.recovered_ids.length)});
      void syncReturnWatch(true);
      const granted=await hostGranted();
      check(signal);
      await setStatus(granted
        ? 'Наблюдение активно · отправка и возврат управляются в пульте Bridge'
        : 'Наблюдение этой вкладки. Чтобы оно возвращалось само, разрешите chatgpt.com');
      await captureDiagnostic(signal,'baseline_seeded',message.anchor_id);
      return {ok:true};
    }
    if(message.kind!=='candidate') throw Error('unknown_action');
    if(message.binding_epoch!==session.bindingEpoch) throw Error('session_missing');
    const event=message.event;
    if(event.chat_id!==selected.pin || event.complete!==true || typeof event.text!=='string' ||
        new TextEncoder().encode(event.text).length>20000) throw Error('invalid_event');
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(event.text))))
      .map(x=>x.toString(16).padStart(2,'0')).join('');
    check(signal);
    await forgetWitness(event.response_id,session);
    candidateStage='capture_native_error';
    const result=await native({kind:'candidate',lease:session.lease,document_id:sender.documentId,
      ...event,sha256:sha,detected_at_ms:Date.now(),...bindingStamp(session),
      ...(isolated?{tab_id:sender.tab.id}:{})},signal);
    audit(result.ok?'inbox':'native',result.ok?'capture_inbox_written':'capture_native_rejected',
      {response_id:event.response_id,cause:result.error,inbox_id:result.event_id});
    const reasons={
      experimental_inbox_full:'входящая очередь заполнена свежими командами',
      pending_or_uncertain:'предыдущая команда ещё выполняется или требует проверки',
      duplicate_response_id:'эта команда уже записана'
    };
    const blocked=Array.isArray(result.blockers)?result.blockers:[];
    const first=blocked[0];
    const blockedNote=first
      ?' №'+first.id+(first.target?' для '+first.target:'')+
        ' — неподтверждённый результат выполнения. Откройте историю и проверьте запись. Автоматический повтор не выполняется.'+
        (blocked.length>1?' Блокируют записей: '+blocked.length+'.':'')
      :'';
    check(signal);
    await setStatus(result.ok?'Команда записана · статус отправки в пульте Bridge':
      'Отказ · '+(reasons[result.error]||nativeFailures[result.error]||result.error)+blockedNote);
    return result;
  };
  const {signal}=observation;
  const capture=sender.id===chrome.runtime.id && message.kind==='candidate';
  const run=switching && message.kind==='stop'
    ? (async()=>{
        if(await isIsolated()) return enqueue(disconnectCurrentConversation);
        return stopObservation();
      })()
    : enqueue(capture?async signal=>{
    let result;
    audit('candidate','candidate_received',{response_id:message.event?.response_id});
    try {
      // Consume once in the serial queue, even if work rejects a lost lease.
      // A late streaming note cannot revive a completed candidate on hello.
      const event=message.event;
      if(typeof event?.chat_id!=='string' || !event.chat_id ||
         typeof event.response_id!=='string' || !/^[A-Za-z0-9_-]{1,80}$/.test(event.response_id))
        throw Error('invalid_event');
      const key=candidateKey(event.chat_id,event.response_id);
      if((await chrome.storage.session.get(key))[key]) throw Error('duplicate');
      await chrome.storage.session.set({[key]:true});
      result=await work(signal);
    }
    catch(error) {
      const code=error?.message;
      await captureDiagnostic(signal,candidateStage,message.event?.response_id,
        typeof code==='string' && /^[a-z0-9_:]{1,80}$/.test(code)?code:'unexpected_error');
      throw error;
    }
    const code=result.error;
    await captureDiagnostic(signal,result.ok?'capture_inbox_written':'capture_native_rejected',
      message.event?.response_id,result.ok?(Number.isSafeInteger(result.event_id)?'inbox #'+result.event_id:''):
      typeof code==='string' && /^[a-z0-9_:]{1,80}$/.test(code)?code:'unexpected_error');
    return result;
  }:work);
  // hello is itself processed by the serial queue. Only the popup reply waits
  // for it; holding the queue here would prevent hello from ever being handled.
  run.then(result=>result.confirmation||result).finally(()=>{
    if(pausedReturn){returnPaused--;void syncReturnWatch(true);}
  }).then(reply,error=>{
    if(capture) audit(candidateStage==='capture_visual_error'?'visual':
      candidateStage==='capture_native_error'?'native':'candidate',candidateStage,
      {response_id:message.event?.response_id,cause:error?.message});
    else if(sender.id===chrome.runtime.id && ['hello','note','blocked','ready','rebind','select'].includes(message.kind))
      audit('source','source_rejected',{response_id:message.note?.id,cause:error?.message});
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
  if(await isolatedActive(signal)){
    const channels=await readChannels();
    const selected=channelForTab(channels,tabId);
    const pins=await watchPins();
    check(signal);
    if(change.status==='loading'){
      if(!selected) return;
      await stopIsolatedChannel(selected.pin);
      return;
    }
    const tab=await chrome.tabs.get(tabId).catch(()=>null);
    const nextPin=BridgeHandoff.pinOf(change.url||tab?.url);
    if(selected && nextPin && nextPin!==selected.pin){
      await native({kind:'observe_document',chat_id:nextPin,tab_id:tabId,
        document_id:tab?.documentId||selected.documentId},signal).catch(()=>{});
      await stopIsolatedChannel(selected.pin);
      if(pins.includes(nextPin) && await uniqueTabForPin(nextPin)){
        try {await attach(tabId,nextPin,signal);}
        catch(_) {if(!signal.aborted) await setStatus('После перехода наблюдение соседней беседы не подтверждено');}
      }
      return;
    }
    const pin=selected?.pin || (pins.includes(nextPin)?nextPin:null);
    if(!pin) return;
    const returned=change.url && nextPin===pin && !(selected && selected.lease);
    if(change.status!=='complete' && !returned) return;
    if(!tab || BridgeHandoff.pinOf(tab.url)!==pin) return;
    if(selected?.lease){
      if(await contentAlive(tabId)) return;
      await stopIsolatedChannel(pin);
    }
    if(!pins.includes(pin) || !await hostGranted()) return;
    if(!(await uniqueTabForPin(pin))) return;
    check(signal);
    try {await attach(tabId,pin,signal);}
    catch(_) {if(!signal.aborted) await setStatus('После перезагрузки наблюдение не восстановилось');}
    return;
  }
  const {watch}=await chrome.storage.local.get('watch');
  const stored=await chrome.storage.session.get(['selected','session']);
  const selected=stored.selected, session=stored.session;
  const pin=watch?.enabled?watch.pin:selected?.pin;
  if(!pin) return;
  check(signal);
  if(change.status==='loading') {
    if(selected?.tabId!==tabId) return;
    await chrome.storage.session.set({session:null});
    await clearWitness();
    traceDocumentChange(session);
    revoke(session);
    return;
  }
  if(change.url && selected?.tabId===tabId && BridgeHandoff.pinOf(change.url)!==pin) {
    await chrome.storage.session.set({selected:null,session:null});
    await clearWitness();
    traceDocumentChange(session);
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
  if(await isolatedActive(signal)){
    const channels=await readChannels();
    const selected=channelForTab(channels,tabId);
    if(!selected) return;
    check(signal);
    await stopIsolatedChannel(selected.pin);
    return;
  }
  const {session,selected}=await chrome.storage.session.get(['session','selected']);
  if(selected?.tabId!==tabId) return;
  check(signal);
  await chrome.storage.session.set({selected:null,session:null});
  await clearWitness();
  traceDocumentChange(session);
  revoke(session);
 }).catch(backgroundError);
});
function backgroundError(error){
  if(error.message!=='observation_stopped') console.warn('Bridge observation',error.message);
}
const resume=()=>enqueue(resumeSaved).then(()=>syncReturnWatch()).catch(backgroundError);
chrome.storage.onChanged?.addListener?.((changes,area)=>{
  if(area==='session' && (changes.session || changes.selected || changes.channels)) void syncReturnWatch();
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
  if(alarm?.name==='bridge-resume'){
    void captureTrace?.flush();
    return enqueue(resumeSaved).then(()=>syncReturnWatch())
      .then(()=>sendToReturnDocument('return_tick',{trigger:'alarm',worker_at_ms:Date.now()})).catch(()=>{});
  }
});
if(chrome.alarms?.get) void chrome.alarms.get('bridge-resume')
  .then(alarm=>{if(!alarm) return chrome.alarms.create('bridge-resume',{periodInMinutes:1});}).catch(backgroundError);
else chrome.alarms?.create?.('bridge-resume',{periodInMinutes:1});
console.debug('Bridge return trace ready',chrome.runtime.getManifest?.().version);
resume();
if(captureTrace) void captureTrace.flush();
