import {useEffect,useRef,useState} from 'react';
import {rpc,copyToClipboard} from './App';
import {cursorChatOptions} from './cursorChatOptions';
import {CursorChatPicker} from './CursorChatPicker';
import {PendingAction} from './PendingAction';

const PRESETS=[
 {alias:'Bridge',repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge'},
 {alias:'SubRipper',repo:'C:\\Dev\\DS\\YouTube_Translator'},
 {alias:'TV_Bot',repo:'C:\\Users\\Home\\OneDrive\\Desktop\\Инвестиции\\trading'},
];

const STATUS_LABEL:Record<string,string>={
 available:'доступен',busy:'занят',queued:'очередь',unavailable:'недоступен',error:'ошибка',
};

function statusClass(status:string){
 if(status==='available')return 'ok';
 if(status==='busy'||status==='queued')return 'run';
 if(status==='error')return 'bad';
 return 'warn';
}

export function TransferMini({call=rpc}:{call?:(method:string,...args:any[])=>Promise<any>}){
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[feedback,setFeedback]=useState('');
 const [pollError,setPollError]=useState('');
 const [pending,setPending]=useState(false);
 const [regAlias,setRegAlias]=useState('Bridge');
 const [regRepo,setRegRepo]=useState(PRESETS[0].repo);
 const [regChatKey,setRegChatKey]=useState('');
 const [adding,setAdding]=useState(false);
 const [settings,setSettings]=useState(false);
 const [gptChats,setGptChats]=useState<any>(null);
 const [gptBusy,setGptBusy]=useState(false);
 const [menuFor,setMenuFor]=useState('');
 const [history,setHistory]=useState<any>(null);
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
 const visibleError=error||pollError||data?.mini_window_error||data?.mini_poll_error||data?.error||data?.connection_error;
 const active=['sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state)||data?.acp_live?.state==='sending';
 const sendOn=data?.automatic_send?.mode==='on'||data?.automatic_send?.mode==='once';
 const returnOn=!!(data?.gpt_return?.armed||data?.gpt_return?.mode==='on');
 const copyOn=data?.answer_auto_copy?.enabled!==false;
 const gptOk=!!(data?.extension?.recording&&data?.extension?.pin_match);
 const cursorOk=data?.automatic_cursor?.reason==='same_chat'||data?.automatic_cursor?.available===true;
 const cursorLabel=data?.automatic_cursor?.status||data?.automatic_cursor?.detail||'не выбран';
 const size=data?.mini_size||[330,480];

 async function showHistory(alias=''){
  try{const result=await call('list_multi_agent_history',alias,30);setHistory(result);setMenuFor('');}
  catch(e){setError(String(e));}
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

 if(!fitsPanel)return <button className={'top-edge-tab edge-'+(data?.mini_side||'top')} aria-label="Развернуть пульт" onClick={()=>void act('collapse_transfer_window',false)}>Bridge</button>;

 return <main className="transfer-mini mini-v2" aria-label="Мини-окно автопередачи"
  onPointerUp={e=>{const node=e.target as HTMLElement;if(node?.closest?.('select,label,button,input,textarea,a,pre,.mini-menu,.mini-resize'))return;void call('activate_transfer_input').catch(()=>{});}}
  onPointerDown={e=>{if(e.button===0&&!(e.target as HTMLElement).closest('button,select,input,textarea,a,pre,label,.mini-resize,.mini-menu'))void call('begin_transfer_drag').catch(err=>setError(String(err)));}}>
  <header className="mini-top">
   <div className="mini-brand" title="Перетащите пульт — закрепится к краю">Bridge</div>
   <button className="mini-icon" disabled={pending} aria-label="Скрыть мини-окно" onClick={()=>void act('hide_transfer_window')}>×</button>
  </header>

  <div className="mini-status-row" aria-label="Подключение">
   <span className={'mini-chip '+(gptOk?'ok':'warn')} title={data?.extension?.pin||''}>GPT {gptOk?'●':'○'} {gptOk?'онлайн':'нет наблюдения'}</span>
   <span className={'mini-chip '+(cursorOk?'ok':'warn')} title={data?.automatic_cursor?.pin||''}>Cursor {cursorOk?'●':'○'} {cursorLabel}</span>
  </div>

  <div className="mini-toggles">
   <button className="mini-toggle" aria-pressed={sendOn} disabled={pending} onClick={()=>void act(sendOn?'stop_automatic_send':'arm_automatic_send')}>Автоотправка {sendOn?'ВКЛ':'ВЫКЛ'}</button>
   <button className="mini-toggle" aria-pressed={returnOn} disabled={pending} title={data?.gpt_return?.detail||''} onClick={()=>void act(returnOn?'stop_gpt_return':'arm_gpt_return')}>Автовозврат в GPT {returnOn?'ВКЛ':'ВЫКЛ'}</button>
  </div>

  {(visibleError||feedback)&&<div className="mini-notices">{visibleError&&<p role="alert">{visibleError}</p>}{feedback&&<p role="status">{feedback}</p>}<PendingAction action={pendingAction}/></div>}

  <section className="mini-agent-panel" aria-label="Агенты">
   <div className="mini-agent-head">
    <strong>Агенты</strong>
    <button className="mini-add" disabled={pending} onClick={()=>{setAdding(true);setRebindAlias('');setMenuFor('');}}>+ Агент</button>
   </div>
   {agents.length===0&&<p className="mini-empty">Нет зарегистрированных агентов</p>}
   <ul className="mini-agent-list">
    {agents.map((agent:any)=>{
     const tasks=Number(agent.queue_length||0)+(agent.busy?1:0);
     return <li key={agent.alias} className={'mini-agent-row status-'+statusClass(agent.status)}>
      <div className="mini-agent-main">
       <b>{agent.title||agent.alias}</b>
       <span className={'mini-dot '+statusClass(agent.status)}>{STATUS_LABEL[agent.status]||agent.status}</span>
       <small>задач: {tasks}</small>
      </div>
      <button className="mini-icon" aria-label={'Меню '+agent.alias} disabled={pending} onClick={()=>setMenuFor(menuFor===agent.alias?'':agent.alias)}>⋮</button>
      {menuFor===agent.alias&&<div className="mini-menu" role="menu">
       <button role="menuitem" disabled={pending} onClick={()=>{setRebindAlias(agent.alias);setRegAlias(agent.alias);setRegRepo(agent.repo||'');setRegChatKey('');setAdding(true);setMenuFor('');}}>Изменить привязку</button>
       <button role="menuitem" disabled={pending} onClick={()=>void showHistory(agent.alias)}>История</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('stop_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Остановить</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('unregister_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Удалить</button>
      </div>}
     </li>;
    })}
   </ul>
  </section>

  {adding&&<section className="mini-add-form" aria-label={rebindAlias?'Изменить привязку':'Новый агент'}>
   <div className="mini-agent-head"><strong>{rebindAlias?'Привязка: '+rebindAlias:'+ Агент'}</strong>
    <button className="mini-icon" onClick={()=>{setAdding(false);setRebindAlias('');}}>×</button></div>
   <p className="muted">Только существующий локальный Cursor-чат. Новые чаты не создаём.</p>
   <div className="mini-actions">{PRESETS.map(p=>
    <button key={p.alias} disabled={pending} onClick={()=>{setRegAlias(p.alias);setRegRepo(p.repo);}}>{p.alias}</button>)}</div>
   <label>Название<input aria-label="Alias агента" value={regAlias} disabled={pending||!!rebindAlias} onChange={e=>setRegAlias(e.target.value)}/></label>
   <label>Путь проекта<input aria-label="Путь репозитория агента" value={regRepo} disabled={pending} onChange={e=>setRegRepo(e.target.value)}/></label>
   <label>Cursor-чат<select aria-label="Cursor-чат для агента" disabled={pending} value={regChatKey} onChange={e=>setRegChatKey(e.target.value)}>
    <option value="">Выберите из списка</option>
    {cursorOptions.rows.filter(r=>r.selectable||r.available||r.saved).map(r=>
     <option key={r.key} value={r.key}>{r.label||r.title}</option>)}
   </select></label>
   <button className="primary" disabled={pending||!regAlias.trim()||!regRepo.trim()||!regChatKey} onClick={registerAgent}>Сохранить</button>
  </section>}

  {history&&<section className="mini-history" aria-label="История агентов">
   <div className="mini-agent-head"><strong>История{history.alias?' · '+history.alias:''}</strong>
    <button className="mini-icon" onClick={()=>setHistory(null)}>×</button></div>
   {(history.items||[]).length===0&&<p className="mini-empty">Записей нет</p>}
   <ul className="mini-history-list">{(history.items||[]).map((item:any)=>
    <li key={item.task_id}><b>{item.status}</b> <small>{item.alias}</small> <code>{String(item.task_id||'').slice(0,8)}</code></li>)}</ul>
  </section>}

  <div className="mini-footer-actions">
   <button disabled={pending} onClick={()=>void showHistory('')}>История</button>
   <button disabled={pending} onClick={()=>void copyLogs()}>Логи</button>
   <button className="stop" disabled={pending} onClick={()=>void act('stop_multi_agent','')}>STOP</button>
   <button className="mini-icon" aria-pressed={settings} aria-label="Настройки" disabled={pending} onClick={()=>setSettings(!settings)}>⚙</button>
  </div>

  {settings&&<section className="mini-settings" aria-label="Настройки">
   <p className="muted">Служебные параметры. Основной пульт не расширяем.</p>
   <div className="mini-agent-head"><strong>GPT-чат</strong>
    <button disabled={pending||gptBusy} onClick={()=>void (async()=>{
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
       onPointerDown={e=>e.stopPropagation()}
       onClick={e=>{e.stopPropagation();void (async()=>{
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
   <button disabled={pending||active} onClick={()=>void (data?.automatic_cursor?.reason==='panel_not_found'?act('select_automatic_cursor_chat',data.automatic_cursor.key):act('list_automatic_cursor_chats'))}>
    {data?.automatic_cursor?.reason==='panel_not_found'?'Открыть выбранный чат':'Обновить чаты Cursor'}
   </button>
   <button aria-pressed={copyOn} disabled={pending} onClick={()=>void act('set_answer_auto_copy',!copyOn)}>Буфер ответа: {copyOn?'ВКЛ':'ВЫКЛ'}</button>
   <button disabled={pending} onClick={()=>void (async()=>{try{const r=await call('copy_multi_agent_roster');await copyToClipboard(r.text||'');setFeedback('Адресаты скопированы');}catch(e){setFeedback(String(e));}})()}>Скопировать адресатов</button>
   <p className="muted">Размер: {size[0]}×{size[1]} · край: {data?.mini_placement||'—'}</p>
  </section>}

  <div className="mini-resize" aria-label="Изменить размер" title="Потяните угол"
   onPointerDown={beginResize} onPointerMove={moveResize} onPointerUp={endResize} onPointerCancel={endResize}/>
 </main>;
}
