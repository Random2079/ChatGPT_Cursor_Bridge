importScripts('core.js');
const HOST='com.bridge.experimental_handoff';
const ORIGIN='https://chatgpt.com/*';
let serial=Promise.resolve();
const enqueue=work=>{const run=serial.then(work,work);serial=run;return run;};
const native=message=>chrome.runtime.sendNativeMessage(HOST,message);
const setStatus=status=>chrome.storage.session.set({status});
const hostGranted=()=>chrome.permissions.contains({origins:[ORIGIN]});
const returnKinds=new Set(['return_poll','return_prepare','return_fail','return_commit','return_ack','return_trace']);
let returnRevision=0,returnPaused=0;
const pendingReturns=new Set();
const validReturn=pending=>!returnPaused && !pending.invalid && pending.revision===returnRevision;
const returnScope=session=>({pin:session.pin,binding_id:session.bindingId,document_id:session.documentId});
const sameScope=(a,b)=>a?.pin===b.pin && a.binding_id===b.binding_id && a.document_id===b.document_id;
async function sendToReturnDocument(kind){
  const {session}=await chrome.storage.session.get('session');
  if(!session?.bindingId || !session.documentId){
    if(kind==='return_tick') console.debug('Bridge return worker',kind,'scope_missing');
    return;
  }
  try {
    const reply=await chrome.tabs.sendMessage(session.tabId,{kind,scope:returnScope(session)},
      {documentId:session.documentId,frameId:0});
    if(kind==='return_tick') console.debug('Bridge return worker',kind,reply?.ok?'document_ready':'document_did_not_accept');
  } catch (_) {
    if(kind==='return_tick') console.debug('Bridge return worker',kind,'document_message_failed');
  }
}
async function returnSource(sender,scope,pending){
  if(!validReturn(pending) || !sender.tab || sender.frameId!==0 ||
     sender.documentLifecycle!=='active' || !sender.documentId) return null;
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  if(!session?.bindingId || !session.lease || selected?.tabId!==sender.tab.id ||
     session.tabId!==sender.tab.id || selected.pin!==session.pin ||
     session.documentId!==sender.documentId || BridgeHandoff.pinOf(sender.url)!==session.pin ||
     !sameScope(scope,returnScope(session))) return null;
  const tab=await chrome.tabs.get(session.tabId).catch(()=>null);
  if(!validReturn(pending) || !tab || tab.discarded || tab.status==='loading' ||
     BridgeHandoff.pinOf(tab.url)!==session.pin) return null;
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
    else {
      Object.assign(request,{item_id:message.item_id,binding_id:source.bindingId,
        grant:message.grant,payload_sha256:message.payload_sha256});
    }
    if(message.kind==='return_ack') Object.assign(request,{outcome:message.outcome,turn_id:message.turn_id});
    if(Number.isSafeInteger(message.insert_at_ms) && ['return_commit','return_fail'].includes(message.kind))
      request.insert_at_ms=message.insert_at_ms;
    if(message.reason!==undefined && ['return_fail','return_ack'].includes(message.kind)) request.reason=message.reason;
    if(message.kind!=='return_poll' && message.diagnostics) request.diagnostics=message.diagnostics;
    const result=await native(request).catch(error=>{
      console.debug('Bridge return native',message.kind,'native_message_failed');
      throw error;
    });
    console.debug('Bridge return native',message.kind,result?.ok?'ok':result?.error||'reply_missing');
    if(!result?.ok || ['return_fail','return_ack','return_trace'].includes(message.kind)) return result;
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
  if(!session?.lease) return;
  try {await native({kind:'stop',chat_id:session.pin,document_id:session.documentId,lease:session.lease});}
  catch(_) {await setStatus('Источник отключён; отзыв native lease не подтверждён');}
}
async function attach(tabId,pin){
  const {selected,session}=await chrome.storage.session.get(['selected','session']);
  if(selected && selected.tabId!==tabId)
    await chrome.tabs.sendMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
  if(session && (session.pin!==pin || selected?.tabId!==tabId)){
    await chrome.storage.session.set({session:null});
    await revoke(session);
  }
  await chrome.storage.session.set({selected:{tabId,pin},status:'Проверка выбранного чата…'});
  await chrome.scripting.executeScript({target:{tabId},files:['core.js','return_dom.js','content.js']});
}
async function contentAlive(tabId){
  try { return (await chrome.tabs.sendMessage(tabId,{kind:'ping'}))?.ok===true; }
  catch(_) { return false; }
}
async function resumeSaved(){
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
      await chrome.storage.session.set({session:null});
      await revoke(session);
    }
  }
  if(!await hostGranted()){
    await setStatus('Автонаблюдение ждёт доступ к chatgpt.com — откройте попап и один раз нажмите «Наблюдать»');
    return;
  }
  const tabs=await chrome.tabs.query({url:[ORIGIN]});
  const matches=tabs.filter(tab=>tab.status==='complete' && BridgeHandoff.pinOf(tab.url)===watch.pin);
  const tab=matches.find(item=>item.active)||matches[0];
  if(!tab) return;
  try {await attach(tab.id,watch.pin);}
  catch(_) {await setStatus('Сохранённый чат открыт, но наблюдение не внедрилось');}
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id===chrome.runtime.id && returnKinds.has(message?.kind)){
    // Do not hold the capture/STOP queue while Native Messaging is in flight.
    relayReturn(message,sender).then(reply,()=>reply({ok:false,error:'return_connection_lost'}));
    return true;
  }
  const switching=sender.id===chrome.runtime.id && !sender.tab &&
    sender.url===chrome.runtime.getURL('popup.html') && ['stop','rebind','select'].includes(message?.kind);
  if(switching){
    returnRevision++;
    returnPaused++;
    sendToReturnDocument('return_cancel').catch(()=>{});
  }
  const work=async()=>{
    if(sender.id!==chrome.runtime.id) throw Error('foreign_extension');
    if(!sender.tab) {
      if(sender.url!==chrome.runtime.getURL('popup.html')) throw Error('foreign_page');
      if(message.kind==='stop') {
        const {selected,session}=await chrome.storage.session.get(['selected','session']);
        if(selected?.tabId) await chrome.tabs.sendMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
        await chrome.storage.local.set({watch:{pin:null,enabled:false}});
        await chrome.storage.session.clear();
        await revoke(session);
        await setStatus('Наблюдение выключено');
        return {ok:true};
      }
      if(message.kind!=='select' && message.kind!=='rebind') throw Error('unknown_action');
      const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
      const pinStarted=Date.now();
      const pin=BridgeHandoff.pinOf(tab?.url); if(!pin) throw Error('not_GPT_conversation');
      const pinMs=Date.now()-pinStarted;
      if(message.kind==='rebind') {
        const nativeStarted=Date.now();
        const result=await native({kind:'rebind',chat_id:pin});
        const nativeMs=Date.now()-nativeStarted;
        if(!result?.ok || result.pin!==pin) throw Error(result?.error||'native_binding_unconfirmed');
        const {selected}=await chrome.storage.session.get('selected');
        await chrome.storage.local.set({watch:{pin,enabled:true}});
        await chrome.storage.session.set({selected:null,session:null,diag:[]});
        if(selected?.tabId)
          await chrome.tabs.sendMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
        if(BridgeHandoff.pinOf((await chrome.tabs.get(tab.id)).url)!==pin)
          throw Error('source_mismatch_url_pin');
        const attachStarted=Date.now();
        await attach(tab.id,pin);
        console.debug('Bridge rebind stages', {pinMs:Math.round(pinMs),nativeMs:Math.round(nativeMs),attachMs:Math.round(Date.now()-attachStarted),cdpMs:0});
        return {ok:true};
      }
      await chrome.storage.local.set({watch:{pin,enabled:true}});
      await attach(tab.id,pin);
      return {ok:true};
    }
    const {selected}=await chrome.storage.session.get('selected');
    if(!selected || sender.tab.id!==selected.tabId || sender.frameId!==0 || !sender.documentId || sender.documentLifecycle!=='active' ||
        BridgeHandoff.pinOf(sender.url)!==selected.pin) {
      const reason=!selected?'selection_missing':sender.tab.id!==selected.tabId?'tab_id':
        sender.frameId!==0?'frame_id':!sender.documentId?'document_id':
        sender.documentLifecycle!=='active'?'document_lifecycle':'url_pin';
      throw Error('source_mismatch:'+reason);
    }
    if(message.kind==='hello') {
      if(message.chat_id!==selected.pin) throw Error('pin_mismatch');
      const nativeStarted=Date.now();
      const result=await native({kind:'hello',chat_id:selected.pin,tab_id:sender.tab.id,document_id:sender.documentId});
      if(!result.ok) throw Error(result.error||'native_refused');
      const bindingId=typeof result.binding_id==='string'?result.binding_id:'';
      await chrome.storage.session.set({session:{...selected,documentId:sender.documentId,lease:result.lease,bindingId}});
      // Native pin and this document are verified now. DOM readiness is a separate step:
      // a reply can still be streaming and must not delay chat confirmation.
      await setStatus('Чат подтверждён · проверяю наблюдение');
      console.debug('Bridge hello native', {nativeMs:Math.round(Date.now()-nativeStarted)});
      return {ok:true,scope:{pin:selected.pin,binding_id:bindingId,document_id:sender.documentId}};
    }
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
      await setStatus('Заблокировано: '+(labels[message.reason]||message.reason)+blkDetail);
      const {diag:bdiag=[]}=await chrome.storage.session.get('diag');
      bdiag.push({t:Date.now(),reason:message.reason,id:'',detail:message.detail||''});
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
        anchor_unset:'базовая точка наблюдения не задана',
        snapshot_unproven:'снимок DOM не подтверждён',
        emitted:'команда распознана и передана в Bridge'
      };
      const line=labels[n.reason]||n.reason||'нет данных';
      const detail=n.prefix?(' · начало ответа: "'+n.prefix+'"'):'';
      await setStatus('Чат подтверждён · наблюдение: '+line+detail);
      const {diag=[]}=await chrome.storage.session.get('diag');
      diag.push({t:Date.now(),reason:n.reason,id:n.id||'',detail:n.prefix||n.detail||''});
      await chrome.storage.session.set({diag:diag.slice(-12)});
      return {ok:true};
    }
    if(message.kind==='ready') {
      const granted=await hostGranted();
      await setStatus(granted
        ? 'Наблюдение · только локальная запись, отправка выключена'
        : 'Наблюдение этой вкладки. Чтобы оно возвращалось само, разрешите chatgpt.com');
      return {ok:true};
    }
    const {session}=await chrome.storage.session.get('session');
    if(message.kind!=='candidate' || !session || session.documentId!==sender.documentId) throw Error('session_missing');
    const event=message.event;
    if(event.chat_id!==selected.pin || event.complete!==true || typeof event.text!=='string' ||
        new TextEncoder().encode(event.text).length>20000) throw Error('invalid_event');
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(event.text))))
      .map(x=>x.toString(16).padStart(2,'0')).join('');
    const key='seen:'+event.chat_id+':'+event.response_id;
    const prior=await chrome.storage.session.get(key); if(prior[key]) throw Error('duplicate');
    await chrome.storage.session.set({[key]:sha});
    const result=await native({kind:'candidate',lease:session.lease,document_id:sender.documentId,
      ...event,sha256:sha,detected_at_ms:Date.now()});
    const reasons={
      experimental_inbox_full:'входящая очередь заполнена свежими командами',
      pending_or_uncertain:'предыдущая команда ещё выполняется или требует проверки',
      duplicate_response_id:'эта команда уже записана'
    };
    await setStatus(result.ok?'Команда записана · статус отправки в пульте Bridge':
      'Отказ · '+(reasons[result.error]||result.error));
    return result;
  };
  enqueue(work).finally(()=>{if(switching) returnPaused--;}).then(reply,error=>{
    setStatus('Ошибка/неопределённость: '+error.message);reply({ok:false,error:error.message});
  });
  return true;
});
// A new document gets a new lease and a new baseline. Saved watch survives Chrome restart.
chrome.tabs.onUpdated.addListener((tabId,change)=>{
 if(change.status==='loading' || change.url) invalidateReturnTab(tabId);
 return enqueue(async()=>{
  const {watch}=await chrome.storage.local.get('watch');
  const stored=await chrome.storage.session.get(['selected','session']);
  const selected=stored.selected, session=stored.session;
  const pin=watch?.enabled?watch.pin:selected?.pin;
  if(!pin) return;
  if(change.status==='loading') {
    if(selected?.tabId!==tabId) return;
    await chrome.storage.session.set({session:null});
    await revoke(session);
    return;
  }
  if(change.url && selected?.tabId===tabId && BridgeHandoff.pinOf(change.url)!==pin) {
    await chrome.storage.session.set({selected:null,session:null});
    await revoke(session);
    return;
  }
  const returned=change.url && BridgeHandoff.pinOf(change.url)===pin && !(selected?.tabId===tabId && session);
  if(change.status!=='complete' && !returned) return;
  const tab=await chrome.tabs.get(tabId);
  if(BridgeHandoff.pinOf(tab.url)!==pin) return;
  // A living document is already watching. A lease whose script has exited is not.
  if(selected?.tabId===tabId && session){
    if(await contentAlive(tabId)) return;
    await chrome.storage.session.set({session:null});
    await revoke(session);
  }
  if(selected?.tabId!==tabId && (!watch?.enabled || !await hostGranted())) return;
  try {await attach(tabId,pin);}
  catch(_) {await setStatus('После перезагрузки наблюдение не восстановилось');}
 });
});
chrome.tabs.onRemoved.addListener(tabId=>{
 invalidateReturnTab(tabId);
 return enqueue(async()=>{
  const {session,selected}=await chrome.storage.session.get(['session','selected']);
  if(selected?.tabId!==tabId) return;
  await chrome.storage.session.set({selected:null,session:null});
  await revoke(session);
 });
});
chrome.runtime.onStartup.addListener(()=>enqueue(resumeSaved));
// Self-restore observation without the user re-pressing «Наблюдать»: on extension
// install/update, on returning to a GPT tab, on window focus, and on a periodic alarm that
// wakes an evicted service worker. resumeSaved is idempotent, so these only re-inject when
// nothing is currently watching the saved chat. Optional-chaining keeps older Chrome and the
// test's minimal chrome mock working when an API is unavailable.
chrome.runtime.onInstalled?.addListener?.(()=>enqueue(resumeSaved));
chrome.tabs.onActivated?.addListener?.(()=>enqueue(resumeSaved));
chrome.windows?.onFocusChanged?.addListener?.(()=>enqueue(resumeSaved));
chrome.alarms?.onAlarm?.addListener?.(alarm=>{
  if(alarm?.name==='bridge-resume')
    return enqueue(resumeSaved).then(()=>sendToReturnDocument('return_tick')).catch(()=>{});
});
chrome.alarms?.create?.('bridge-resume',{periodInMinutes:1});
console.debug('Bridge return trace ready',chrome.runtime.getManifest?.().version);
enqueue(resumeSaved);
