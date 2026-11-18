import {useEffect,useRef,useState} from 'react';
import {copyToClipboard} from './App';

type Overall = 'ready'|'action'|'working'|'idle';

function gptStatusText(data:any,gptRow:any,dirty:boolean,connectionBusy:boolean):string{
 if(connectionBusy)return 'Проверяю…';
 if(!gptRow)return 'Выберите чат';
 if(dirty||!data?.confirmed_gpt_pin)return 'Не подтверждён';
 if(data.gpt_status==='content_unverified')return 'Ждёт загрузки текста';
 if(data.gpt_status==='rebound_disarmed')return 'Чат сменён · отправка выключена';
 if(data.confirmed_gpt_pin)return 'Подключён · '+(gptRow.title||'чат');
 return 'Нужна проверка';
}

function cursorStatusText(data:any,cursorRow:any,acpMode:boolean,dirty:boolean,connectionBusy:boolean):string{
 if(acpMode)return 'Фоновый режим · окно не нужно';
 if(connectionBusy)return 'Проверяю…';
 if(!cursorRow)return 'Выберите чат';
 if(dirty||!data?.confirmed_cursor_pin)return 'Не подтверждён';
 if(data.cursor_surface==='cached')return 'В фоне · отправка выключена';
 if(data.confirmed_cursor_pin)return 'Подключён · '+(cursorRow.title||'чат');
 return 'Нужна проверка';
}

function unfinishedHint(data:any):string{
 const id=data?.acp_live?.state==='uncertain'||data?.acp_live?.state==='finalizing_delivered'
  ?(data.acp_live.operation_id||data.operation_id):data?.operation_id;
 const reason=data?.acp_live?.state==='uncertain'||data?.acp_live?.state==='finalizing_delivered'
  ?(data.acp_live.error||data.error):(data.error||data.connection_error||data.state);
 const action=data?.acp_live?.state==='uncertain'||data?.acp_live?.state==='finalizing_delivered'
  ?'Нажмите «Проверить незавершённую попытку».'
  :data?.unsent_close_kind==='gpt_return_ack'
   ?'Нажмите «Закрыть незавершённую попытку».'
  :['uncertain','finalizing_unsent'].includes(data?.state)
   ?'Нажмите «Проверить незавершённую попытку».'
   :'Повтор запрещён. Скопируйте диагностику ниже — автоматический сброс не делается.';
 return `Незавершённая попытка${id?` ${id}`:''}. ${reason||'состояние сохранено'}. ${action}`;
}

function waitingForCommand():{kind:Overall;label:string;hint:string}{
 return {kind:'ready',label:'Готов',hint:'Ожидание новой команды @Cursor'};
}

function overallStatus(data:any,acpMode:boolean,dirty:boolean,offline:boolean,preview:any,active:boolean):{kind:Overall;label:string;hint:string}{
 if(offline)return {kind:'action',label:'Требуется действие',hint:'Нет связи с Bridge. Проверьте, что окно запущено.'};
 if(!data)return {kind:'idle',label:'Проверяю…',hint:'Смотрю выбранные чаты.'};
 if(active||['sending_cursor','waiting_cursor','sending_gpt'].includes(data.state)||data.acp_live?.state==='sending')
  return {kind:'working',label:'Работает',hint:'Идёт передача. Можно остановить.'};
 // stopped/abandoned is finished — never treat it as an open attempt.
 if(data.acp_live?.state==='uncertain'||data.acp_live?.state==='finalizing_delivered'
  ||['uncertain','finalizing_unsent','paused_restart','blocked'].includes(data.state))
  return {kind:'action',label:'Требуется действие',hint:unfinishedHint(data)};
 if(dirty)return {kind:'action',label:'Требуется действие',hint:'Выбран другой чат. Дождитесь проверки.'};
 if(data.baseline_required||data.ordering_status==='watching_required')
  return {kind:'action',label:'Требуется действие',hint:'Подключите чат — Bridge отметит уже видимые сообщения и будет ждать только новые.'};
 if(data.gpt_status==='content_unverified')
  return {kind:'action',label:'Требуется действие',hint:'Дождитесь, пока текст в выбранном чате GPT полностью загрузится.'};
 if(data.error||data.connection_error)
  return {kind:'action',label:'Требуется действие',hint:'Нужно проверить подключение выбранного чата.'};
 if(preview)
  return {kind:'action',label:'Требуется действие',hint:'Найдено новое задание. Проверьте текст и разрешите одну передачу.'};
 if(data.gpt_status==='rebound_disarmed')
  return {kind:'idle',label:'Отправка выключена',hint:'Чат перепривязан. Передача остаётся выключенной, пока не будет отдельного разрешения.'};
 if((data.state==='stopped'&&data.closure_outcome==='abandoned'&&!data.baseline_required)
  ||((data.observing||data.source_ready)&&!data.error&&!data.connection_error
   &&(!data.ordering_status||['ready','idle'].includes(data.ordering_status))))
  return waitingForCommand();
 if(data.state==='disconnected')
  return {kind:'idle',label:'Ожидает',hint:'Чаты ещё не подключены.'};
 return {kind:'idle',label:'Ожидает',hint:'Выберите чат и дождитесь проверки.'};
}

export function AutoTransferLivePanel({call,onClose}:{call:(method:string,...args:any[])=>Promise<any>;onClose:()=>void}){
 const [data,setData]=useState<any>(null),[list,setList]=useState<any>({gpt:[],cursor:[],errors:[]});
 const [gpt,setGpt]=useState(''),[cursor,setCursor]=useState(''),[dirty,setDirty]=useState(false);
 const [error,setError]=useState(''),[pending,setPending]=useState(false),[offline,setOffline]=useState(false);
 const [closure,setClosure]=useState<any>(null),[diag,setDiag]=useState('');
 const [connecting,setConnecting]=useState(false);
 const [rebind,setRebind]=useState<any>(null),[rebindChoice,setRebindChoice]=useState(''),[rebindHold,setRebindHold]=useState(false);
 const doing=useRef(false),live=useRef(true),generation=useRef(0);
 const attempted=useRef('');
 const restored=useRef(false);
 useEffect(()=>{live.current=true;let timer:ReturnType<typeof setTimeout>,listTimer:ReturnType<typeof setTimeout>;
  async function load(){const epoch=generation.current;try{if(doing.current)return;const r=await call('list_auto_transfer_chats','auto');if(live.current&&epoch===generation.current&&!doing.current)setList(r);}
   catch(e){if(live.current)setError(String(e));}
   finally{if(live.current)listTimer=setTimeout(load,document.hidden?15000:5000);}}
  async function poll(){const epoch=generation.current;
   try{if(doing.current)return;const s=await call('get_auto_transfer_live_state');if(live.current&&epoch===generation.current&&!doing.current){setData(s);setOffline(false);}}
   catch(e){if(live.current){setError(String(e));setOffline(true);}}
   finally{if(live.current)timer=setTimeout(poll,1500);}}
  let mounted=true;
  async function openPanel(){
   try{
    const saved=await call('list_auto_transfer_chats');
    if(mounted&&!doing.current&&generation.current===0){
     // Saved names are display-only until discovery verifies the targets.
     setList({...saved,gpt:(saved.gpt||[]).map((row:any)=>({...row,available:false,status:'Проверяю…'})),cursor:[]});
    }
   }catch{/* Regular discovery reports connection errors. */}
   if(mounted)void load();
  }
  void openPanel();void poll();return()=>{mounted=false;live.current=false;clearTimeout(timer);clearTimeout(listTimer);};
 },[call]);
 useEffect(()=>{
  if(dirty||pending||restored.current||!data||!list.gpt?.length)return;
  const bound=(rows:any[],pin:string,target:string)=>{const found=rows.filter(c=>c.pin===pin&&(!target||c.target_id===target));return found.length===1?found[0].key:'';};
  const nextGpt=list.selected?.gpt_key??bound(list.gpt,data.gpt_pin,data.gpt_target_id);
  const nextCursor=list.selected?.cursor_key??bound(list.cursor||[],data.cursor_pin,data.cursor_target_id);
  restored.current=true;
  if(!gpt&&nextGpt)setGpt(nextGpt);
  if(!cursor&&nextCursor)setCursor(nextCursor);
  if(nextGpt&&data.gpt_pin&&nextGpt!==bound(list.gpt,data.gpt_pin,data.gpt_target_id))setDirty(true);
 },[data,list,gpt,cursor,dirty,pending]);
 useEffect(()=>{
  if(pending||data?.permitted)return;
  for(const [value,rows,setter] of [[gpt,list.gpt,setGpt],[cursor,list.cursor,setCursor]] as const){
   if(!value||rows.some((r:any)=>r.key===value))continue;
   const pin=value.startsWith('gpt:')?value.split(':')[1]:value.split(':').slice(2).join(':');
   const matches=rows.filter((r:any)=>r.pin===pin);
   if(matches.length===1){setter(matches[0].key);setDirty(true);}
  }
 },[list,gpt,cursor,pending,data?.permitted]);
 async function act(method:string,...args:any[]){if(doing.current)return;doing.current=true;generation.current++;setPending(true);setError('');
  setConnecting(method==='auto_connect_auto_transfer_chats');
  try{const r=await call(method,...args);if(!live.current)return;
   if(method==='prepare_auto_transfer_unsent')setClosure(r);
   else if(method==='prepare_acp_delivered_closure')setData(r);
   else if(method==='list_auto_transfer_chats')setList(r);
   else{setData(r);setOffline(false);if(method==='finish_auto_transfer_unsent'||method==='confirm_acp_delivered_closure'){setClosure(null);setDirty(false);attempted.current=signature;}
    if(method==='initialize_auto_transfer_baseline'||method==='initialize_acp_gpt_baseline'){setDirty(false);attempted.current=signature;}
    if(method==='auto_connect_auto_transfer_chats'){
    if(r.chat_list)setList(r.chat_list);if(r.selection){setGpt(r.selection.gpt_key);setCursor(r.selection.cursor_key);}setDirty(r.cursor_transport==='acp'?!r.confirmed_gpt_pin:!!r.error||!!r.connection_error);}}
  }catch(e){if(live.current){setError(String(e));if(method==='finish_auto_transfer_unsent'||method==='prepare_auto_transfer_unsent')setClosure(null);}}finally{doing.current=false;if(live.current){setPending(false);setConnecting(false);}}}
 const active=!!data?.permitted;
 const abandoned=data?.state==='stopped'&&data?.closure_outcome==='abandoned';
 const abandonedId=abandoned?data.operation_id:null;
 useEffect(()=>{if(abandonedId){setClosure(null);setError('');}},[abandonedId]);
 const blocked=['uncertain','paused_restart','blocked','finalizing_unsent','sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state);
 const preview=dirty?null:data?.preview;
 const gptRow=(list.gpt||[]).find((c:any)=>c.key===gpt),cursorRow=(list.cursor||[]).find((c:any)=>c.key===cursor);
 const signature=JSON.stringify([data?.cursor_transport,gpt,data?.cursor_transport==='acp'?'':cursor,gptRow?.available,gptRow?.state,data?.cursor_transport==='acp'?null:cursorRow?.available]);
 const connectionBusy=connecting||(dirty&&!pending&&!error&&!data?.error&&!data?.connection_error);
 const acpWatching=!!(data?.observing||data?.source_ready)&&!data?.baseline_required;
 useEffect(()=>{
  if(rebindHold)return;
  if(data?.cursor_transport==='acp'){
   if(pending||offline||active||blocked||data.project_busy||!gpt||!gptRow?.available)return;
   // After stopped/abandoned, confirmed pin alone is not enough — need an active watch.
   if(!dirty&&data.confirmed_gpt_pin===gptRow.pin&&data.opened_gpt_target_id===gptRow.target_id
    &&!data.error&&acpWatching)return;
   if(attempted.current===signature)return;
   const timer=setTimeout(()=>{attempted.current=signature;void act('auto_connect_auto_transfer_chats',gpt,'');},250);
   return()=>clearTimeout(timer);
  }
  if(pending||offline||active||blocked||data?.project_busy||!data||(!gpt&&!cursor)||(abandoned&&!dirty)||data?.baseline_required)return;
  if(!dirty&&data.observing&&data.gpt_pin===gptRow?.pin&&data.cursor_pin===cursorRow?.pin&&
    data.gpt_target_id===gptRow?.target_id&&data.cursor_target_id===cursorRow?.target_id&&!data.error)return;
  if(!dirty&&!data.error&&data.confirmed_gpt_pin===gptRow?.pin&&data.opened_gpt_target_id===gptRow?.target_id&&
    data.selected_cursor_key===(cursorRow?.available?cursor:'')&&['gpt_ready','available'].includes(data.connection_state))return;
  if(attempted.current===signature)return;
  const timer=setTimeout(()=>{attempted.current=signature;void act('auto_connect_auto_transfer_chats',gpt,cursorRow?.available?cursor:'');},250);
  return()=>clearTimeout(timer);
 },[signature,pending,offline,active,blocked,data,dirty,gpt,cursor,acpWatching,rebindHold]);
 const select=(setter:(s:string)=>void,value:string)=>{setRebindHold(false);setter(value);setDirty(true);setError('');};
 async function proposeRebind(){
  if(doing.current)return;
  doing.current=true;setPending(true);setError('');
  try{
   const found=await call('propose_gpt_chat_rebind');
   if(!live.current)return;
   setRebind(found);
   setRebindChoice(found?.proposal==='confirm_one'&&found.chats?.[0]?found.chats[0].key:'');
  }catch(e){if(live.current)setError(String(e));}
  finally{doing.current=false;if(live.current)setPending(false);}
 }
 async function confirmRebind(){
  const row=(rebind?.chats||[]).find((c:any)=>c.key===rebindChoice);
  if(!row||doing.current)return;
  doing.current=true;generation.current++;setPending(true);setError('');
  try{
   const next=await call('confirm_gpt_chat_rebind',row.pin,row.target_id);
   if(!live.current)return;
   setRebindHold(true);
   setData(next);setOffline(false);
   if(next.chat_list)setList(next.chat_list);
   if(next.selection){setGpt(next.selection.gpt_key||'');setCursor(next.selection.cursor_key||'');}
   setDirty(false);setRebind(null);setRebindChoice('');
  }catch(e){if(live.current)setError(String(e));}
  finally{doing.current=false;if(live.current)setPending(false);}
 }
 async function copyDiagnostics(){if(doing.current)return;doing.current=true;setPending(true);setError('');
  try{const loaded=(document.querySelector('script[src*="assets/index-"]') as HTMLScriptElement|null)?.src.split('/').pop()||'';
   const report=await call('copy_auto_transfer_diagnostics',loaded);
   const text=typeof report==='string'?report:report?.text;if(!text)throw Error('Пустая диагностика');
   await copyToClipboard(text);if(live.current)setDiag('Скопировано. Можно вставить в ChatGPT.');}
  catch(e){if(live.current)setError(String(e));}
  finally{doing.current=false;if(live.current)setPending(false);}}
 const acpMode=!data||data.cursor_transport==='acp';
 const overall=overallStatus(data,acpMode,dirty,offline,preview,active);
 const acpClosure=data?.acp_live?.acp_closure;
 const sendSafe=!!preview&&!!data?.live_available&&!data?.error&&!data?.project_busy&&!pending&&!offline&&!active
  &&(acpMode?!!data?.acp_handoff_available&&preview.cursor_pin==='acp:bridge'&&gptRow?.pin===preview.gpt_pin
             :data.cursor_transport!=='acp'&&gptRow?.pin===preview.gpt_pin&&cursorRow?.pin===preview.cursor_pin&&data.cursor_surface!=='cached');
 const canBaseline=!!data?.baseline_required&&!!data?.can_initialize_baseline&&!dirty&&!pending&&!offline&&!active&&!data?.project_busy
  &&data.gpt_pin===gptRow?.pin&&(acpMode||data.cursor_pin===cursorRow?.pin);
 return <dialog open aria-label="Автопередача">
  <div className="heading"><h2>Автопередача</h2><button onClick={onClose}>Закрыть</button></div>

  <section aria-label="Статусы" className="status-board">
   <p><b>GPT</b> · {gptStatusText(data,gptRow,dirty,connectionBusy)}</p>
   <p><b>Cursor</b> · {cursorStatusText(data,cursorRow,!!acpMode,dirty,connectionBusy)}</p>
   <p role="status"><b>{overall.label}</b> · {overall.hint}</p>
  </section>

  <button disabled={pending||active||blocked} onClick={()=>void proposeRebind()}>Сменить GPT-чат</button>
  {rebind&&<section aria-label="Смена GPT-чата">
   {rebind.proposal==='none'&&<p>{rebind.instruction}</p>}
   {rebind.proposal==='confirm_one'&&<p>Перейти на {rebind.chats[0]?.title||'выбранный чат'}?</p>}
   {rebind.proposal==='choose'&&<>
    <p>Открыто несколько чатов. Выберите один — случайный выбор не делается.</p>
    {(rebind.chats||[]).map((c:any)=><label key={c.key}><input type="radio" name="gpt-rebind" aria-label={c.title} value={c.key}
     checked={rebindChoice===c.key} onChange={()=>setRebindChoice(c.key)}/> {c.title}</label>)}
   </>}
   {rebind.proposal!=='none'&&<>
    <button disabled={pending||!rebindChoice} onClick={()=>void confirmRebind()}>Подтвердить смену</button>
    <button onClick={()=>{setRebind(null);setRebindChoice('');}}>Отмена</button>
   </>}
   {rebind.proposal==='none'&&<button onClick={()=>{setRebind(null);setRebindChoice('');}}>Закрыть</button>}
  </section>}
  <label>Чат GPT<select aria-label="GPT-чат" disabled={pending||active||blocked} value={gpt} onChange={e=>select(setGpt,e.target.value)}>
   <option value="">Выберите чат</option>{(list.gpt||[]).map((c:any)=><option key={c.key} value={c.key}>{c.title} · {c.status}</option>)}</select></label>
  {!acpMode&&<label>Чат Cursor<select aria-label="Cursor-чат" disabled={pending||active||blocked} value={cursor} onChange={e=>select(setCursor,e.target.value)}>
   <option value="">Выберите чат</option>{(list.cursor||[]).map((c:any)=><option key={c.key} value={c.key} disabled={!c.available}>{c.title} · {c.status}</option>)}</select></label>}

  {acpClosure&&<section aria-label="Закрытие попытки">
   <p>Запрос уже ушёл в Cursor, но ответ не подтверждён. Эту попытку нельзя повторить.</p>
   <button className="primary" disabled={pending||offline||data?.project_busy}
    onClick={()=>void act('confirm_acp_delivered_closure',acpClosure.preview_id,true)}>Закрыть попытку</button>
   <button onClick={()=>void act('cancel_acp_delivered_closure')}>Отменить</button>
  </section>}

  {closure&&<section aria-label="Закрытие попытки">
   <p>{closure.summary||'Передача не была нажата. Закройте попытку, чтобы можно было начать новую.'}</p>
   {closure.result_text&&<pre>{closure.result_text}</pre>}
   <button className="primary" disabled={pending||active||offline||data?.project_busy}
    onClick={()=>void act('finish_auto_transfer_unsent',closure.preview_id,true)}>Закрыть попытку</button>
   <button onClick={()=>{setClosure(null);void call('cancel_auto_transfer_unsent').catch(e=>setError(String(e)));}}>Отменить</button>
  </section>}

  {!acpClosure&&!closure&&overall.kind==='working'&&<button className="stop"
   onClick={()=>void call(
    data.acp_live?.state==='sending'?'stop_acp_live_test':acpMode?'stop_acp_pair_live':'stop_auto_transfer_live',
    data.acp_live?.state==='sending'?data.acp_live.operation_id:data.operation_id
   ).then(setData).catch(e=>setError(String(e)))}>Остановить</button>}

  {!acpClosure&&!closure&&!active&&data?.acp_live?.state==='uncertain'&&<button className="primary" disabled={pending||offline||data?.project_busy}
   onClick={()=>void act('prepare_acp_delivered_closure')}>Проверить незавершённую попытку</button>}

  {!acpClosure&&!closure&&!active&&['uncertain','finalizing_unsent'].includes(data?.state)&&data?.acp_live?.state!=='uncertain'&&<button className="primary"
   disabled={pending||offline||data?.project_busy} onClick={()=>void act('prepare_auto_transfer_unsent')}>
   {data?.unsent_close_kind==='gpt_return_ack'?'Закрыть незавершённую попытку':'Проверить незавершённую попытку'}</button>}

  {!acpClosure&&!closure&&!active&&data?.baseline_required&&data?.acp_live?.state!=='uncertain'
   &&!['uncertain','finalizing_unsent'].includes(data?.state)&&<button className="primary" disabled={!canBaseline}
   onClick={()=>acpMode?void act('initialize_acp_gpt_baseline',data.gpt_pin,true)
    :void act('initialize_auto_transfer_baseline',data.gpt_pin,data.cursor_pin,true)}>Отметить видимые сообщения и ждать новые</button>}

  {!acpClosure&&!closure&&!active&&preview&&<section aria-label="Новое задание">
   <pre>{preview.payload}</pre>
   {preview.diagnostic_expected&&<p>Диагностика Cursor CLI Auto · {preview.project}. Ответ сохранится только в Bridge.</p>}
   <button className="primary" disabled={!sendSafe}
    onClick={()=>void act(acpMode?'start_acp_pair_live':'start_auto_transfer_live',
     preview.operation_id,true,preview.gpt_pin,acpMode?'acp:bridge':preview.cursor_pin)}>Разрешить одну передачу</button>
  </section>}

  {!acpClosure&&!closure&&!active&&!preview&&!data?.baseline_required&&(error||data?.error)&&!blocked&&<button disabled={pending||offline}
   onClick={()=>{attempted.current='';setDirty(true);void act('auto_connect_auto_transfer_chats',gpt,acpMode?'':cursor);}}>Проверить подключение</button>}

  {abandoned&&!data?.observing&&!data?.source_ready&&!data?.baseline_required&&!preview&&!blocked&&<button disabled={pending||active||offline||data?.project_busy||!gpt||(!acpMode&&!cursor)}
   onClick={()=>{attempted.current=signature;setDirty(true);void act('auto_connect_auto_transfer_chats',gpt,acpMode?'':cursor);}}>
   {acpMode?'Продолжить наблюдение':'Проверить чаты'}</button>}

  {data?.return_text&&<details open><summary>Ответ · {
    ({draft_inserted:'Вставлено в черновик',awaiting_action:'Ожидает действия',unconfirmed:'Не удалось подтвердить'} as Record<string,string>)[data.gpt_return_status]
    || (data.state==='complete'?'Вставлено в черновик':'локально')
  }</summary>
   {data.gpt_return_detail&&<p className="muted">{data.gpt_return_detail}</p>}
   <pre>{data.return_text}</pre></details>}
  {!connectionBusy&&error&&overall.kind==='action'&&<p role="alert">{error}</p>}
  {!connectionBusy&&!error&&overall.kind==='action'&&['blocked','paused_restart'].includes(data?.state)&&data?.operation_id
   &&<p role="status">Попытка: {data.operation_id}{data.error?` · ${data.error}`:''}</p>}
  {(list.errors||[]).map((e:string,i:number)=><p className="warning" key={i}>{e}</p>)}

  <details>
   <summary>Диагностика</summary>
   {diag&&<p role="status">{diag}</p>}
   {!connectionBusy&&data?.error&&<p role="alert">{data.error}</p>}
   <button disabled={pending||offline} onClick={()=>void copyDiagnostics()}>Скопировать диагностику подключения</button>
   {data?.gpt_pin&&<button disabled={active||pending} onClick={()=>void act('disconnect_auto_transfer_live')}>Отключить чаты</button>}
   {data&&acpMode&&<section aria-label="Служебный текстовый тест">
    <p className="muted">Служебная проверка. Не заменяет обычную передачу задания.</p>
    {!['prepared','sending'].includes(data.acp_live?.state)&&<button
     disabled={pending||active||offline||blocked||data?.project_busy||['complete','uncertain','closed_unconfirmed','finalizing_delivered'].includes(data.acp_live?.state)}
     onClick={()=>void act('prepare_acp_live_test')}>Подготовить один текстовый ACP-тест</button>}
    {data.acp_live?.preview&&<>
     <p>Operation: <code>{data.acp_live.preview.operation_id}</code></p>
     <pre>{data.acp_live.preview.text}</pre>
     <p>SHA-256: <code>{data.acp_live.preview.sha256}</code></p>
     <button className="primary" disabled={pending||offline||data?.project_busy}
      onClick={()=>void act('start_acp_live_test',data.acp_live.preview.operation_id,true)}>Разрешить одну текстовую отправку</button>
     <button disabled={pending} onClick={()=>void act('stop_acp_live_test',data.acp_live.preview.operation_id)}>Отменить подготовку</button>
    </>}
    {data.acp_live?.state==='complete'&&data.acp_live.matched&&<p role="status">Ответ принят. {data.acp_live.answer}</p>}
    {data.acp_live?.state==='closed_unconfirmed'&&<p role="status">Попытка закрыта. Повтор запрещён.</p>}
    {['uncertain','complete','closed_unconfirmed'].includes(data.acp_live?.state)&&<p className="muted">
     {data.acp_live.stop_reason?`stopReason: ${data.acp_live.stop_reason}`:'stopReason не сохранён.'}
     {' '}{data.acp_live.permissions?.length?`Решения: ${data.acp_live.permissions.map((item:any)=>`${item.method}:${item.decision}`).join(', ')}`:'Решения не сохранены.'}
    </p>}
    {acpClosure&&<>
     <p className="muted">Fingerprint: <code>{acpClosure.fingerprint}</code></p>
     <p className="muted">Заметка: {acpClosure.note}</p>
    </>}
   </section>}
   <p className="muted">Выбран: {gptRow?.title||'—'} · target: {data?.opened_gpt_target_id||'—'} · pin: {dirty?'—':data?.confirmed_gpt_pin||'—'}</p>
   {data?.baseline_anchor&&<p className="muted">Граница: {data.baseline_anchor}</p>}
   {data?.observation_note&&<p className="muted">{data.observation_note.message} {data.observation_note.message_id||''}</p>}
   {data?.detected_message_id&&!preview&&<p className="muted">Найденное задание: {data.detected_message_id}</p>}
   {preview&&<p className="muted">SHA-256: <code>{preview.sha256}</code> · источник: {preview.source_message_id||preview.operation_id}</p>}
   {closure&&<p className="muted">Задача: {closure.task_id} · попытка: {closure.attempt_id} · SHA: {closure.payload_sha256}</p>}
   {!error&&data?.error&&data?.state==='uncertain'&&data?.operation_id&&<p className="muted">Сохранённая ошибка: {data.operation_id}</p>}
   {data?.baseline_block_reason&&<p className="muted">{data.baseline_block_reason}</p>}
  </details>
 </dialog>;
}
