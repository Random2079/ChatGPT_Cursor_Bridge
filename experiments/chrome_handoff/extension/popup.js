const statusLine=document.getElementById('status');
let actionId=0,actionPending=false;
const failures={
  native_timeout:'Bridge не ответил вовремя. Состояние привязки не подтверждено.',
  popup_timeout:'Расширение не ответило вовремя. Состояние не подтверждено.',
  native_channel_closed:'Связь с Bridge прервана. Состояние не подтверждено.',
  popup_channel_closed:'Связь с расширением прервана. Состояние не подтверждено.',
  native_reply_invalid:'Bridge вернул непонятный ответ.',
  native_io_error:'Bridge не смог прочитать или сохранить данные.',
  native_config_unavailable:'Настройки native-host недоступны.',
  inbox_busy:'База Bridge занята. Повторите подключение чуть позже.',
  inbox_unavailable:'Входящая очередь Bridge недоступна.',
  observation_stopped:'Подключение отменено остановкой.',
  not_GPT_conversation:'Откройте нужный чат ChatGPT и повторите подключение.',
  binding_changed:'Привязка изменилась. Проверьте выбранный чат и подключите его снова.',
  hello_unconfirmed:'Активный документ не подтвердил подключение.',
};

async function request(kind){
  let timer;
  try {
    return await Promise.race([
      Promise.resolve(chrome.runtime.sendMessage({kind})).catch(()=>({ok:false,error:'popup_channel_closed'})),
      // Rebind includes both the native write and the document's native hello.
      new Promise(resolve=>timer=setTimeout(()=>resolve({ok:false,error:'popup_timeout'}),kind==='rebind'?24000:12000)),
    ]);
  } catch (_) {
    return {ok:false,error:'popup_channel_closed'};
  } finally {clearTimeout(timer);}
}
async function run(kind){
  const id=++actionId;
  actionPending=true;
  statusLine.textContent=kind==='stop'?'Останавливаю наблюдение…':'Подключаю чат…';
  if(kind==='rebind'){
    try {await chrome.permissions.request({origins:['https://chatgpt.com/*']});} catch (_) {}
    if(id!==actionId) return;
  }
  const result=await request(kind);
  if(id!==actionId) return;
  actionPending=false;
  statusLine.textContent=result?.ok
    ? (kind==='stop'?'Наблюдение выключено':'Чат подтверждён · проверяю наблюдение')
    : result?.stopped?'Наблюдение выключено. Отзыв связи с Bridge не подтверждён.'
    : failures[result?.error]||'Не удалось подтвердить действие'+(result?.error?' · '+result.error:'');
}
document.getElementById('select').onclick=()=>run('rebind');
document.getElementById('stop').onclick=()=>run('stop');
const labels={streaming:'генерация (стриминг виден)',state_pending:'ответ ещё не complete',
  baseline_seeded:'базовая точка установлена',capture_inbox_written:'записано в inbox',
  capture_worker_rejected:'отказ расширения до native-host',capture_native_rejected:'отказ native-host',
  capture_native_error:'ответ native-host не подтверждён',
  stabilizing:'текст меняется',stabilizing_wait:'жду стабильности 300мс',
  no_streaming_seen:'без стриминга (старый/из истории)',is_baseline_anchor:'базовое сообщение, не команда',
  marker_missing:'нет оформленной команды Bridge',marker_incomplete:'команда ещё без завершающей строки',
  marker_ambiguous:'в ответе несколько командных блоков',marker_invalid:'командные маркеры не совпадают',anchor_unset:'базовая точка не задана',
  snapshot_unproven:'DOM не подтверждён',emitted:'распознано → передано в Bridge',
  conversation_surface_ambiguous:'несколько лент выбранного чата',
  conversation_surface_missing:'лента выбранного чата не на экране'};
function renderDiag(diag){
  const list=document.getElementById('diag');list.innerHTML='';
  for(const d of (diag||[]).slice().reverse()){
    const li=document.createElement('li');
    const time=new Date(d.t).toLocaleTimeString();
    li.textContent=time+' · '+(labels[d.reason]||d.reason)+
      (d.id?' · ID '+d.id:'')+(d.detail?(' · '+d.detail):'');
    list.appendChild(li);
  }
}
chrome.storage.onChanged.addListener((changes,area)=>{
  if(!actionPending && area==='session' && Object.prototype.hasOwnProperty.call(changes,'status'))
    statusLine.textContent=changes.status.newValue||'Не подключено';
  if(area==='session' && Object.prototype.hasOwnProperty.call(changes,'diag'))
    renderDiag(changes.diag.newValue);
});
chrome.storage.session.get(['status','diag']).then(({status,diag})=>{
  if(!actionId) statusLine.textContent=status||'Не подключено';
  renderDiag(diag);
}).catch(()=>{if(!actionId) statusLine.textContent='Не удалось прочитать состояние расширения.';});
