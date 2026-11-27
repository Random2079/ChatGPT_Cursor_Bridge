import {useEffect,useRef,useState} from 'react';
import {rpc,copyToClipboard} from './App';
import {cursorChatOptions} from './cursorChatOptions';
import {CursorChatPicker} from './CursorChatPicker';
import {PendingAction} from './PendingAction';

type Page='home'|'history'|'agents'|'settings'|'settings-connections'|'settings-automation'|'settings-appearance'|'settings-context'|'settings-diagnostics';

const PRESETS=[
 {alias:'Bridge',repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge'},
 {alias:'SubRipper',repo:'C:\\Dev\\DS\\YouTube_Translator'},
 {alias:'TV_Bot',repo:'C:\\Users\\Home\\OneDrive\\Desktop\\Инвестиции\\trading'},
];

const STATUS_LABEL:Record<string,string>={
 available:'доступен',busy:'занят',queued:'очередь',unavailable:'недоступен',error:'ошибка',
};
const EXEC_LABEL:Record<string,string>={
 sent:'Отправлено',answered:'Ответ получен',done:'Выполнено',error:'Ошибка',stopped:'Стоп',
 refused:'Отказ',unavailable:'Недоступен',uncertain:'Неясно',queued:'В очереди',
};
const DELIVERY_LABEL:Record<string,string>={
 sent:'доставлено',queued:'в очереди',cancelled:'отменено',held:'удержано',error:'ошибка доставки',
};

function statusClass(status:string){
 if(status==='available')return 'ok';
 if(status==='busy'||status==='queued')return 'run';
 if(status==='error')return 'bad';
 return 'warn';
}

function formatTime(ts:any){
 const n=Number(ts);
 if(!n)return '';
 try{return new Date(n*1000).toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});}
 catch{return '';}
}

function historyTitle(item:any){
 const raw=String(item?.title||item?.request_text||item?.text||item?.detail||item?.status||'Задача').trim();
 const first=raw.split(/\r?\n/).map(s=>s.trim()).find(Boolean)||'Задача';
 return first.replace(/<<<[^>]+>>>/g,'').trim().slice(0,90)||'Задача';
}

function execStatus(item:any){
 const key=String(item?.status||'');
 return EXEC_LABEL[key]||key||'—';
}

function deliveryStatus(item:any){
 const key=String(item?.delivery||'');
 if(!key)return '';
 return DELIVERY_LABEL[key]||key;
}

function workModeLabel(data:any,active:boolean){
 if(active)return 'Идёт передача';
 if(data?.multi_agents?.global_stop)return 'STOP';
 if(data?.state==='watching'||data?.state==='observing')return 'Ожидание задачи';
 return String(data?.state||'Ожидание');
}

const INTERACTIVE='button,select,input,textarea,a,pre,label,.mini-resize,.mini-menu,.mini-page,.mini-card,.mini-nav,.mini-toggle-row,.mini-history-card,.mini-settings-row';

export function TransferMini({call=rpc}:{call?:(method:string,...args:any[])=>Promise<any>}){
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[feedback,setFeedback]=useState('');
 const [pollError,setPollError]=useState('');
 const [pending,setPending]=useState(false);
 const [page,setPage]=useState<Page>('home');
 const [regAlias,setRegAlias]=useState('Bridge');
 const [regRepo,setRegRepo]=useState(PRESETS[0].repo);
 const [regChatKey,setRegChatKey]=useState('');
 const [adding,setAdding]=useState(false);
 const [gptChats,setGptChats]=useState<any>(null);
 const [gptBusy,setGptBusy]=useState(false);
 const [menuFor,setMenuFor]=useState('');
 const [history,setHistory]=useState<any>(null);
 const [expanded,setExpanded]=useState('');
 const [rebindAlias,setRebindAlias]=useState('');
 const doing=useRef(false),generation=useRef(0),mounted=useRef(true);
 const [pendingAction,setPendingAction]=useState('');
 const [fitsPanel,setFitsPanel]=useState(()=>{const w=window.innerWidth,h=window.innerHeight;return w<1||h<1||(w>=100&&h>=70);});
 const resizeRef=useRef<{x:number,y:number,w:number,h:number}|null>(null);

 useEffect(()=>{const check=()=>{const w=window.innerWidth,h=window.innerHeight;setFitsPanel(w<1||h<1||(w>=100&&h>=70));};check();window.addEventListener('resize',check);const id=window.setInterval(check,200);return()=>{window.removeEventListener('resize',check);window.clearInterval(id);};},[]);
 useEffect(()=>{mounted.current=true;let live=true,timer:ReturnType<typeof setTimeout>;
  async function poll(){const revision=generation.current;try{if(doing.current)return;const value=await call('get_transfer_window_state');if(live&&revision===generation.current&&!doing.current){setData(value);setPollError('');}}
   catch(e){if(live&&revision===generation.current&&!doing.current)setPollError(String(e));}
   finally{if(live)timer=setTimeout(poll,1000);}}
  void poll();return()=>{live=false;mounted.current=false;clearTimeout(timer);};
 },[call]);

 useEffect(()=>{if(feedback){const t=window.setTimeout(()=>setFeedback(''),2800);return()=>clearTimeout(t);}},[feedback]);
 useEffect(()=>{
  let live=true;
  void (async()=>{
   try{
    const result=await call('list_multi_agent_history','',8);
    if(live)setHistory((prev:any)=>prev?.alias?prev:result);
   }catch{/* home last-task is best-effort */}
  })();
  return()=>{live=false;};
 },[call,data?.multi_agents?.agents?.length]);

 async function act(method:string,...args:any[]){
  if(doing.current)return false;
  doing.current=true;generation.current++;setPending(true);setPendingAction(method);setError('');
  try{const result=await call(method,...args);
   let fresh:any=null;
   try{fresh=await call('get_transfer_window_state');}
   catch(e){if(mounted.current)setPollError(String(e));}
   if(mounted.current){setData({...(fresh||{}),...(result||{})});setPollError('');if(method==='collapse_transfer_window'&&args[0]===false)setFitsPanel(true);}
   return true;}catch(e){setError(String(e));return false;}
  finally{doing.current=false;setPending(false);setPendingAction('');}
 }

 const cursorOptions=cursorChatOptions(data?.automatic_cursor_chats||[],data?.automatic_cursor);
 const agents=data?.multi_agents?.agents||[];
 const hardError=error||pollError||(data?.mini_window_error&&!String(data.mini_window_error).includes('GetCursorPos')?data.mini_window_error:'')||data?.connection_error||'';
 const active=['sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state)||data?.acp_live?.state==='sending';
 const sendOn=data?.automatic_send?.mode==='on'||data?.automatic_send?.mode==='once';
 const returnOn=!!(data?.gpt_return?.armed||data?.gpt_return?.mode==='on');
 const copyOn=data?.answer_auto_copy?.enabled!==false;
 const gptOk=!!(data?.extension?.recording&&data?.extension?.pin_match);
 const cursorOk=data?.automatic_cursor?.reason==='same_chat'||data?.automatic_cursor?.available===true;
 const cursorLabel=data?.automatic_cursor?.status||data?.automatic_cursor?.detail||'не найден';
 const size=data?.mini_size||[330,480];
 const lastItem=(history?.items&&history.items[0])||null;
 const lastTitle=lastItem?historyTitle(lastItem):'—';

 async function openHistory(alias=''){
  try{
   const result=await call('list_multi_agent_history',alias,30);
   setHistory(result);setMenuFor('');setExpanded('');setPage('history');
  }catch(e){setError(String(e));}
 }
 async function copyLogs(){
  try{
   const build=document.querySelector<HTMLScriptElement>('script[src*="assets/"]')?.src.split('/').pop()||'';
   const report=await call('copy_auto_transfer_diagnostics',build);
   await copyToClipboard(report.text);setFeedback('Логи скопированы');
  }catch(e){setFeedback(String(e));}
 }
 function registerAgent(){
  const row=cursorOptions.rows.find(r=>r.key===regChatKey)||{pin:regChatKey.split(':').slice(2).join(':')};
  const pin=String((row as any).pin||'');
  if(!pin){setError('Нужен существующий Cursor-чат');return;}
  void act('register_multi_agent',regAlias.trim(),pin,regRepo.trim(),regAlias.trim(),regAlias.trim()).then(ok=>{
   if(ok){setAdding(false);setRebindAlias('');setRegChatKey('');}
  });
 }
 function beginResize(e:React.PointerEvent){
  e.preventDefault();e.stopPropagation();
  (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
  resizeRef.current={x:e.clientX,y:e.clientY,w:Number(size[0])||330,h:Number(size[1])||480};
 }
 function moveResize(e:React.PointerEvent){
  if(!resizeRef.current)return;
  const nextW=Math.max(280,Math.min(720,resizeRef.current.w+(e.clientX-resizeRef.current.x)));
  const nextH=Math.max(320,Math.min(900,resizeRef.current.h+(e.clientY-resizeRef.current.y)));
  void call('resize_transfer_window',nextW,nextH).then(r=>{
   if(mounted.current&&r)setData((prev:any)=>({...(prev||{}),mini_size:r.size||[nextW,nextH]}));
  }).catch(()=>{});
 }
 function endResize(e:React.PointerEvent){
  resizeRef.current=null;
  try{(e.target as HTMLElement).releasePointerCapture?.(e.pointerId);}catch{/* ignore */}
 }
 function goHome(){setPage('home');setAdding(false);setMenuFor('');}
 function stopProp(e:React.SyntheticEvent){e.stopPropagation();}

 async function copyText(label:string,text:string){
  try{await copyToClipboard(text||'');setFeedback(label);}catch(e){setFeedback(String(e));}
 }

 if(!fitsPanel)return <button className={'top-edge-tab edge-'+(data?.mini_side||'top')} aria-label="Развернуть пульт" onClick={()=>void act('collapse_transfer_window',false)}>Bridge</button>;

 const pageTitle=page==='history'?'История задач'
  :page==='agents'?'Агенты'
  :page.startsWith('settings')?'Настройки'
  :'Bridge';

 return <main className={'transfer-mini mini-v2 mini-pages page-'+page} aria-label="Мини-окно автопередачи"
  onPointerUp={e=>{const node=e.target as HTMLElement;if(node?.closest?.(INTERACTIVE))return;void call('activate_transfer_input').catch(()=>{});}}
  onPointerDown={e=>{if(e.button===0&&!(e.target as HTMLElement).closest(INTERACTIVE))void call('begin_transfer_drag').catch(err=>setError(String(err)));}}>

  <header className="mini-top">
   {page==='home'
    ?<div className="mini-brand" title="Перетащите пульт — закрепится к краю">Bridge</div>
    :<div className="mini-brand mini-page-title">
      <button type="button" className="mini-back" aria-label="Назад" onPointerDown={stopProp}
       onClick={e=>{stopProp(e);if(page.startsWith('settings-')&&page!=='settings')setPage('settings');else goHome();}}>←</button>
      <span>{page==='settings'||page.startsWith('settings-')?(page==='settings'?'Настройки'
        :page==='settings-connections'?'Подключения'
        :page==='settings-automation'?'Автоматизация'
        :page==='settings-appearance'?'Внешний вид'
        :page==='settings-context'?'Контекст'
        :'Диагностика'):pageTitle}</span>
     </div>}
   {page==='home'&&<button type="button" className="mini-icon" aria-label="Настройки" disabled={pending}
    onPointerDown={stopProp} onClick={e=>{stopProp(e);setPage('settings');}}>⚙</button>}
   {page==='history'&&<button type="button" className="mini-icon" aria-label="Обновить историю" disabled={pending}
    onPointerDown={stopProp} onClick={e=>{stopProp(e);void openHistory(history?.alias||'');}}>↻</button>}
   {page==='agents'&&<button type="button" className="mini-icon" aria-label="Добавить агента" disabled={pending}
    onPointerDown={stopProp} onClick={e=>{stopProp(e);setAdding(true);setRebindAlias('');}}>＋</button>}
  </header>

  {(hardError||feedback)&&<div className="mini-notices" onPointerDown={stopProp}>
   {hardError&&<p role="alert">{hardError}</p>}
   {feedback&&<p role="status">{feedback}</p>}
   <PendingAction action={pendingAction}/>
  </div>}

  {page==='home'&&<div className="mini-page" onPointerDown={stopProp}>
   <div className="mini-status-row" aria-label="Подключение">
    <span className={'mini-chip '+(gptOk?'ok':'warn')} title={data?.extension?.pin||''}>● GPT {gptOk?'онлайн':'нет наблюдения'}</span>
    <span className={'mini-chip '+(cursorOk?'ok':'warn')} title={data?.automatic_cursor?.pin||''}>● Cursor {cursorOk?'онлайн':cursorLabel}</span>
   </div>

   <div className="mini-toggle-row" aria-label="Режимы">
    <button type="button" className={'mini-switch '+(sendOn?'on':'')} aria-pressed={sendOn} disabled={pending}
     onClick={()=>void act(sendOn?'stop_automatic_send':'arm_automatic_send')}>
     <span className="mini-switch-track" aria-hidden><i/></span>
     <span>Автоотправка</span>
    </button>
    <button type="button" className={'mini-switch '+(returnOn?'on':'')} aria-pressed={returnOn} disabled={pending}
     title={data?.gpt_return?.detail||''}
     onClick={()=>void act(returnOn?'stop_gpt_return':'arm_gpt_return')}>
     <span className="mini-switch-track" aria-hidden><i/></span>
     <span>Автовозврат</span>
    </button>
   </div>

   <section className="mini-work" aria-label="Текущая работа">
    <div className="mini-work-row"><span className="muted">Режим</span><b className={active?'run':'ok'}>{workModeLabel(data,active)}</b></div>
    <div className="mini-work-row"><span className="muted">Последняя задача</span><b className="mini-clamp">{lastTitle}</b></div>
    {lastItem&&<small className="muted">{lastItem.alias||'Cursor'} · {execStatus(lastItem)}</small>}
   </section>

   <nav className="mini-nav" aria-label="Разделы">
    <button type="button" disabled={pending} onClick={()=>void openHistory('')}>История</button>
    <button type="button" disabled={pending} onClick={()=>setPage('agents')}>Агенты</button>
    <button type="button" disabled={pending} onClick={()=>void copyLogs()}>Логи</button>
    <button type="button" className="stop" disabled={pending} onClick={()=>void act('stop_multi_agent','')}>STOP</button>
   </nav>
  </div>}

  {page==='history'&&<div className="mini-page mini-history-page" onPointerDown={stopProp} onClick={stopProp}>
   {(history?.items||[]).length===0&&<p className="mini-empty">Записей нет</p>}
   <ul className="mini-history-list" aria-label="История задач">
    {(history?.items||[]).map((item:any)=>{
     const id=String(item.task_id||'');
     const open=expanded===id;
     const request=String(item.request_text||'');
     const answer=String(item.text||'');
     const del=deliveryStatus(item);
     return <li key={id||historyTitle(item)} className={'mini-history-card'+(open?' open':'')}>
      <button type="button" className="mini-history-head" aria-expanded={open}
       onPointerDown={stopProp}
       onClick={e=>{stopProp(e);setExpanded(open?'':id);}}>
       <span className={'mini-dot '+(item.status==='error'||item.status==='refused'?'bad':item.status==='sent'||item.status==='answered'||item.status==='done'?'ok':'run')}>●</span>
       <span className="mini-history-meta">
        <b>{historyTitle(item)}</b>
        <small>{formatTime(item.stored_at)} · {item.alias||'Cursor'} · {execStatus(item)}{del?' · '+del:''}</small>
       </span>
       <span className="mini-chevron" aria-hidden>{open?'▴':'▾'}</span>
      </button>
      {open&&<div className="mini-history-body" onPointerDown={stopProp} onClick={stopProp}>
       <div className="mini-block">
        <strong>Задание GPT</strong>
        <pre>{request||'—'}</pre>
        <button type="button" disabled={!request} onClick={()=>void copyText('Задание скопировано',request)}>Копировать задание</button>
       </div>
       <div className="mini-block">
        <strong>Ответ Cursor</strong>
        <pre>{answer||'—'}</pre>
        <button type="button" disabled={!answer} onClick={()=>void copyText('Ответ скопирован',answer)}>Копировать ответ</button>
       </div>
       <button type="button" className="primary" onClick={()=>void copyText('Запись скопирована',
        ['# '+historyTitle(item),formatTime(item.stored_at),item.alias||'',execStatus(item),del, '', '## Задание',request||'—','','## Ответ',answer||'—'].join('\n'))}>Копировать всё</button>
       <details className="mini-tech">
        <summary>Технические детали</summary>
        <p><code>task_id</code> {id||'—'}</p>
        <p><code>chat_id</code> {String(item.chat_id||'—')}</p>
        <p><code>project_id</code> {String(item.project_id||'—')}</p>
        <p><code>status</code> {String(item.status||'—')}</p>
        {item.detail&&<p><code>detail</code> {String(item.detail)}</p>}
       </details>
      </div>}
     </li>;
    })}
   </ul>
  </div>}

  {page==='agents'&&<div className="mini-page mini-agents-page" onPointerDown={stopProp}>
   {agents.length===0&&!adding&&<p className="mini-empty">Нет зарегистрированных агентов</p>}
   <ul className="mini-agent-cards">
    {agents.map((agent:any)=>{
     const tasks=Number(agent.queue_length||0)+(agent.busy?1:0);
     const connected=agent.status==='available'||agent.status==='busy'||agent.status==='queued';
     return <li key={agent.alias} className={'mini-card status-'+statusClass(agent.status)}>
      <div className="mini-card-top">
       <b>{agent.title||agent.alias}</b>
       <button type="button" className="mini-icon" aria-label={'Меню '+agent.alias} disabled={pending}
        onClick={()=>setMenuFor(menuFor===agent.alias?'':agent.alias)}>⚙</button>
      </div>
      <div className={'mini-dot '+statusClass(agent.status)}>{connected?'Подключён':(STATUS_LABEL[agent.status]||agent.status)}</div>
      <small>Проект: {String(agent.repo||'').split(/[/\\]/).filter(Boolean).slice(-1)[0]||'—'}</small>
      <small>Чат: {agent.chat_title||agent.chat_id||'—'}</small>
      <small>задач: {tasks}</small>
      {menuFor===agent.alias&&<div className="mini-menu" role="menu">
       <button role="menuitem" disabled={pending} onClick={()=>{setRebindAlias(agent.alias);setRegAlias(agent.alias);setRegRepo(agent.repo||'');setRegChatKey('');setAdding(true);setMenuFor('');}}>Изменить привязку</button>
       <button role="menuitem" disabled={pending} onClick={()=>void openHistory(agent.alias)}>История</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('stop_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Остановить</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('unregister_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Удалить</button>
      </div>}
     </li>;
    })}
   </ul>
   <div className="mini-card mini-card-muted" aria-label="Codex позже">
    <b>Codex</b>
    <small className="muted">Скоро · пока не подключаем</small>
   </div>
   {!adding&&<button type="button" className="primary mini-wide" disabled={pending}
    onClick={()=>{setAdding(true);setRebindAlias('');}}>+ Добавить исполнителя</button>}
   {adding&&<section className="mini-add-form" aria-label={rebindAlias?'Изменить привязку':'Новый агент'}>
    <div className="mini-agent-head"><strong>{rebindAlias?'Привязка: '+rebindAlias:'+ Исполнитель'}</strong>
     <button type="button" className="mini-icon" onClick={()=>{setAdding(false);setRebindAlias('');}}>×</button></div>
    <p className="muted">Только существующий локальный Cursor-чат. Новые чаты не создаём.</p>
    <div className="mini-actions">{PRESETS.map(p=>
     <button key={p.alias} type="button" disabled={pending} onClick={()=>{setRegAlias(p.alias);setRegRepo(p.repo);}}>{p.alias}</button>)}</div>
    <label>Название<input aria-label="Alias агента" value={regAlias} disabled={pending||!!rebindAlias} onChange={e=>setRegAlias(e.target.value)}/></label>
    <label>Путь проекта<input aria-label="Путь репозитория агента" value={regRepo} disabled={pending} onChange={e=>setRegRepo(e.target.value)}/></label>
    <label>Cursor-чат<select aria-label="Cursor-чат для агента" disabled={pending} value={regChatKey} onChange={e=>setRegChatKey(e.target.value)}>
     <option value="">Выберите из списка</option>
     {cursorOptions.rows.filter(r=>r.selectable||r.available||r.saved).map(r=>
      <option key={r.key} value={r.key}>{r.label||r.title}</option>)}
    </select></label>
    <button type="button" className="primary" disabled={pending||!regAlias.trim()||!regRepo.trim()||!regChatKey} onClick={registerAgent}>Сохранить</button>
   </section>}
  </div>}

  {page==='settings'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   {([
    ['settings-connections','Подключения','GPT, Cursor, смена чатов'],
    ['settings-automation','Автоматизация','Сохранение режимов, поведение при запуске'],
    ['settings-appearance','Внешний вид','Размер, автоскрытие'],
    ['settings-context','Контекст','Сохранение и перенос между GPT-чатами'],
    ['settings-diagnostics','Диагностика','Технические статусы и pin'],
   ] as [Page,string,string][]).map(([id,title,desc])=>
    <button key={id} type="button" className="mini-settings-row" onClick={()=>setPage(id)}>
     <span><b>{title}</b><small className="muted">{desc}</small></span>
     <span className="mini-chevron" aria-hidden>›</span>
    </button>)}
  </div>}

  {page==='settings-connections'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <div className="mini-agent-head"><strong>GPT-чат</strong>
    <button type="button" disabled={pending||gptBusy} onClick={()=>void (async()=>{
     setGptBusy(true);setError('');
     try{const r=await call('propose_gpt_chat_rebind');setGptChats(r);setFeedback(r?.instruction||'Список обновлён');}
     catch(e){setError(String(e));}
     finally{setGptBusy(false);}
    })()}>{gptChats?'Обновить GPT-чаты':'Показать GPT-чаты'}</button></div>
   <p className="muted">Сейчас: {(data?.extension?.pin||gptChats?.current_pin||'—').toString().slice(0,8)}… · {gptOk?'наблюдение ок':'нужно «Наблюдать»'}</p>
   {gptChats&&<ul className="mini-history-list" aria-label="Открытые GPT-чаты">
    {(gptChats.chats||[]).length===0&&<li className="mini-empty">Нет открытых /c/… в Bridge Chrome</li>}
    {(gptChats.chats||[]).map((chat:any)=>
     <li key={chat.key||chat.pin}>
      <button type="button" disabled={pending||gptBusy||chat.pin===(data?.extension?.pin||gptChats.current_pin)}
       onPointerDown={stopProp}
       onClick={e=>{stopProp(e);void (async()=>{
        setGptBusy(true);setError('');
        try{
         const r=await call('confirm_gpt_chat_rebind',chat.pin,chat.target_id||'');
         setGptChats((prev:any)=>({...(prev||{}),current_pin:r.pin,chats:prev?.chats||[]}));
         setFeedback(r?.detail||'Pin обновлён — нажмите «Наблюдать» на вкладке чата');
         const fresh=await call('get_transfer_window_state');setData(fresh);
        }catch(err){setError(String(err));}
        finally{setGptBusy(false);}
       })();}}>{chat.title||chat.pin}{chat.pin===(data?.extension?.pin||gptChats.current_pin)?' · текущий':''}</button>
     </li>)}
   </ul>}
   <CursorChatPicker rows={cursorOptions.rows} value={cursorOptions.value} disabled={pending||active}
    onSelect={key=>void act('select_automatic_cursor_chat',key)}/>
   <button type="button" disabled={pending||active} onClick={()=>void (data?.automatic_cursor?.reason==='panel_not_found'?act('select_automatic_cursor_chat',data.automatic_cursor.key):act('list_automatic_cursor_chats'))}>
    {data?.automatic_cursor?.reason==='panel_not_found'?'Открыть выбранный чат':'Обновить чаты Cursor'}
   </button>
  </div>}

  {page==='settings-automation'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Включённые режимы запоминаются между обычными запусками. Pin, черновик, STOP и claim/redeem не ослабляются.</p>
   <button type="button" className={'mini-switch '+(sendOn?'on':'')} aria-pressed={sendOn} disabled={pending}
    onClick={()=>void act(sendOn?'stop_automatic_send':'arm_automatic_send')}>
    <span className="mini-switch-track" aria-hidden><i/></span><span>Автоотправка</span>
   </button>
   <button type="button" className={'mini-switch '+(returnOn?'on':'')} aria-pressed={returnOn} disabled={pending}
    onClick={()=>void act(returnOn?'stop_gpt_return':'arm_gpt_return')}>
    <span className="mini-switch-track" aria-hidden><i/></span><span>Автовозврат в GPT</span>
   </button>
   <button type="button" aria-pressed={copyOn} disabled={pending} onClick={()=>void act('set_answer_auto_copy',!copyOn)}>Буфер ответа: {copyOn?'ВКЛ':'ВЫКЛ'}</button>
  </div>}

  {page==='settings-appearance'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Размер: {size[0]}×{size[1]} · край: {data?.mini_placement||'—'}</p>
   <p className="muted">Автоскрытие: курсор ушёл с панели → свернуть к краю. Клики внутри панели скрытие не запускают.</p>
   <button type="button" disabled={pending} onClick={()=>void act('hide_transfer_window')}>Скрыть пульт сейчас</button>
  </div>}

  {page==='settings-context'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Handoff между GPT-чатами хранится на диске per project. Смена GPT-чата — в «Подключения».</p>
   <button type="button" disabled={pending} onClick={()=>void (async()=>{try{const r=await call('copy_multi_agent_roster');await copyToClipboard(r.text||'');setFeedback('Адресаты скопированы');}catch(e){setFeedback(String(e));}})()}>Скопировать адресатов</button>
  </div>}

  {page==='settings-diagnostics'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Pin: {(data?.extension?.pin||'—').toString().slice(0,12)}…</p>
   <p className="muted">Recording: {String(!!data?.extension?.recording)} · match: {String(!!data?.extension?.pin_match)}</p>
   <p className="muted">gpt_return: {data?.gpt_return?.mode||'—'} · pending {data?.gpt_return?.pending??'—'}</p>
   <button type="button" disabled={pending} onClick={()=>void copyLogs()}>Скопировать диагностику</button>
  </div>}

  <div className="mini-resize" aria-label="Изменить размер" title="Потяните угол"
   onPointerDown={beginResize} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}/>
 </main>;
}
