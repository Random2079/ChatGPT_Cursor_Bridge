document.getElementById('select').onclick=async()=>{
  const started=Date.now();
  try { await chrome.permissions.request({origins:['https://chatgpt.com/*']}); } catch(_) {}
  const permissionMs=Date.now()-started;
  const result=await chrome.runtime.sendMessage({kind:'rebind'});
  console.debug('Bridge chat check', {permissionMs:Math.round(permissionMs),bindMs:Math.round(Date.now()-started-permissionMs)});
  document.getElementById('status').textContent=result.ok?'Привязка сохранена. Проверяю наблюдение…':result.error;
};
document.getElementById('stop').onclick=async()=>{
  const result=await chrome.runtime.sendMessage({kind:'stop'});
  document.getElementById('status').textContent=result.ok?'Наблюдение выключено':result.error;
};
const labels={streaming:'генерация (стриминг виден)',state_pending:'ответ ещё не complete',
  stabilizing:'текст меняется',stabilizing_wait:'жду стабильности 300мс',
  no_streaming_seen:'без стриминга (старый/из истории)',is_baseline_anchor:'базовое сообщение, не команда',
  marker_missing:'нет оформленной команды Bridge',marker_incomplete:'команда ещё без завершающей строки',anchor_unset:'базовая точка не задана',
  snapshot_unproven:'DOM не подтверждён',emitted:'распознано → передано в Bridge',
  conversation_surface_ambiguous:'несколько лент выбранного чата',
  conversation_surface_missing:'лента выбранного чата не на экране'};
function renderDiag(diag){
  const list=document.getElementById('diag');list.innerHTML='';
  for(const d of (diag||[]).slice().reverse()){
    const li=document.createElement('li');
    const time=new Date(d.t).toLocaleTimeString();
    li.textContent=time+' · '+(labels[d.reason]||d.reason)+(d.detail?(' · "'+d.detail+'"'):'');
    list.appendChild(li);
  }
}
chrome.storage.onChanged.addListener((changes,area)=>{
  if(area==='session' && Object.prototype.hasOwnProperty.call(changes,'status'))
    document.getElementById('status').textContent=changes.status.newValue||'Не подключено';
  if(area==='session' && Object.prototype.hasOwnProperty.call(changes,'diag'))
    renderDiag(changes.diag.newValue);
});
chrome.storage.session.get(['status','diag']).then(({status,diag})=>{
  document.getElementById('status').textContent=status||'Не подключено';
  renderDiag(diag);
});
