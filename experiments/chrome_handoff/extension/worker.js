importScripts('core.js');
const HOST='com.bridge.experimental_handoff';
const ORIGIN='https://chatgpt.com/*';
let serial=Promise.resolve();
const enqueue=work=>{const run=serial.then(work,work);serial=run;return run;};
const native=message=>chrome.runtime.sendNativeMessage(HOST,message);
const setStatus=status=>chrome.storage.session.set({status});
const hostGranted=()=>chrome.permissions.contains({origins:[ORIGIN]});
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
  await chrome.scripting.executeScript({target:{tabId},files:['core.js','content.js']});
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
      const pinStarted=performance.now();
      const pin=BridgeHandoff.pinOf(tab?.url); if(!pin) throw Error('not_GPT_conversation');
      const pinMs=performance.now()-pinStarted;
      if(message.kind==='rebind') {
        const nativeStarted=performance.now();
        const result=await native({kind:'rebind',chat_id:pin});
        const nativeMs=performance.now()-nativeStarted;
        if(!result?.ok || result.pin!==pin) throw Error(result?.error||'native_binding_unconfirmed');
        const {selected}=await chrome.storage.session.get('selected');
        await chrome.storage.local.set({watch:{pin,enabled:true}});
        await chrome.storage.session.set({selected:null,session:null,diag:[]});
        if(selected?.tabId)
          await chrome.tabs.sendMessage(selected.tabId,{kind:'stop'}).catch(()=>{});
        if(BridgeHandoff.pinOf((await chrome.tabs.get(tab.id)).url)!==pin)
          throw Error('source_mismatch_url_pin');
        const attachStarted=performance.now();
        await attach(tab.id,pin);
        console.debug('Bridge rebind stages', {pinMs:Math.round(pinMs),nativeMs:Math.round(nativeMs),attachMs:Math.round(performance.now()-attachStarted),cdpMs:0});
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
      const nativeStarted=performance.now();
      const result=await native({kind:'hello',chat_id:selected.pin,tab_id:sender.tab.id,document_id:sender.documentId});
      if(!result.ok) throw Error(result.error||'native_refused');
      await chrome.storage.session.set({session:{...selected,documentId:sender.documentId,lease:result.lease}});
      // Native pin and this document are verified now. DOM readiness is a separate step:
      // a reply can still be streaming and must not delay chat confirmation.
      await setStatus('Чат подтверждён · проверяю наблюдение');
      console.debug('Bridge hello native', {nativeMs:Math.round(performance.now()-nativeStarted)});
      return {ok:true};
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
        marker_missing:'нет маркера: первая строка не «@cursor»',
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
    await setStatus(result.ok?'Получено Bridge · офлайн-архив, Send выключен':'Отказ: '+result.error);
    return result;
  };
  enqueue(work).then(reply,error=>{setStatus('Ошибка/неопределённость: '+error.message);reply({ok:false,error:error.message});});
  return true;
});
// A new document gets a new lease and a new baseline. Saved watch survives Chrome restart.
chrome.tabs.onUpdated.addListener((tabId,change)=>enqueue(async()=>{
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
}));
chrome.tabs.onRemoved.addListener(tabId=>enqueue(async()=>{
  const {session,selected}=await chrome.storage.session.get(['session','selected']);
  if(selected?.tabId!==tabId) return;
  await chrome.storage.session.set({selected:null,session:null});
  await revoke(session);
}));
chrome.runtime.onStartup.addListener(()=>enqueue(resumeSaved));
// Self-restore observation without the user re-pressing «Наблюдать»: on extension
// install/update, on returning to a GPT tab, on window focus, and on a periodic alarm that
// wakes an evicted service worker. resumeSaved is idempotent, so these only re-inject when
// nothing is currently watching the saved chat. Optional-chaining keeps older Chrome and the
// test's minimal chrome mock working when an API is unavailable.
chrome.runtime.onInstalled?.addListener?.(()=>enqueue(resumeSaved));
chrome.tabs.onActivated?.addListener?.(()=>enqueue(resumeSaved));
chrome.windows?.onFocusChanged?.addListener?.(()=>enqueue(resumeSaved));
chrome.alarms?.onAlarm?.addListener?.(alarm=>{ if(alarm?.name==='bridge-resume') enqueue(resumeSaved); });
chrome.alarms?.create?.('bridge-resume',{periodInMinutes:1});
enqueue(resumeSaved);
