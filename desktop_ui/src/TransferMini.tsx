import {useEffect,useRef,useState} from 'react';
import {rpc,copyToClipboard} from './App';
import {cursorChatOptions} from './cursorChatOptions';
import {PendingAction} from './PendingAction';

export function TransferMini({call=rpc}:{call?:(method:string,...args:any[])=>Promise<any>}){
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[feedback,setFeedback]=useState('');
 const [pollError,setPollError]=useState('');
 const [pending,setPending]=useState(false),[answer,setAnswer]=useState(false);
 const [requestedKey,setRequestedKey]=useState('');
 useEffect(()=>{if(requestedKey&&requestedKey===data?.selected_gpt_key)setRequestedKey('');},[requestedKey,data?.selected_gpt_key]);
 const doing=useRef(false),generation=useRef(0),mounted=useRef(true);
 const [pendingAction,setPendingAction]=useState('');
 useEffect(()=>{mounted.current=true;let live=true,timer:ReturnType<typeof setTimeout>;
  async function poll(){const revision=generation.current;try{if(doing.current)return;const value=await call('get_transfer_window_state');if(live&&revision===generation.current&&!doing.current){setData(value);setPollError('');}}
   catch(e){if(live&&revision===generation.current&&!doing.current)setPollError(String(e));}
   finally{if(live)timer=setTimeout(poll,1000);}}
  void poll();return()=>{live=false;mounted.current=false;clearTimeout(timer);};
 },[call]);
 async function act(method:string,...args:any[]){
  if(doing.current)return;doing.current=true;generation.current++;setPending(true);setPendingAction(method);setError('');
  try{await call(method,...args);
   // Read only the shared view cache; never run another observer or retry the action.
   try{const fresh=await call('get_transfer_window_state');if(mounted.current){setData(fresh);setPollError('');}}
   catch(e){if(mounted.current)setPollError(String(e));}
   return true;}catch(e){setError(String(e));return false;}
  finally{doing.current=false;setPending(false);setPendingAction('');}
 }
 const cursorOptions=cursorChatOptions(data?.automatic_cursor_chats||[],data?.automatic_cursor);
 const visibleError=error||pollError||data?.mini_window_error||data?.mini_poll_error||data?.error||data?.connection_error;
 const acp=data?.cursor_transport==='acp';
 const blocked=!!pollError||!!data?.mini_poll_error||!!data?.error||!!data?.connection_error
  ||['uncertain','blocked','paused_restart','finalizing_unsent'].includes(data?.state)
  ||['uncertain','finalizing_delivered'].includes(data?.acp_live?.state);
 const active=['sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state)||data?.acp_live?.state==='sending';
 const switching=!!requestedKey&&requestedKey!==data?.selected_gpt_key;
 const sendOn=data?.automatic_send?.mode==='on'||data?.automatic_send?.mode==='once';
 const copyOn=data?.answer_auto_copy?.enabled!==false;
 const transferStatus=data?.extension?.recording&&data?.extension?.pin_match
  ?(sendOn?'Источник: расширение · автоотправка включена':'Источник: расширение · запись идёт, автоотправка выключена')
  :'Источник: расширение · наблюдение в обычном Chrome не начато';
 const placementLabel:Record<string,string>={'docked-left':'Слева','docked-right':'Справа','docked-top':'Сверху',floating:'Справа'};
 const placement=placementLabel[data?.mini_placement]||'Справа';
 async function copyReport(){if(doing.current)return;doing.current=true;setPending(true);setFeedback('');
  try{const build=document.querySelector<HTMLScriptElement>('script[src*="assets/"]')?.src.split('/').pop()||'';
   const report=await call('copy_auto_transfer_diagnostics',build);await copyToClipboard(report.text);setFeedback('Отчёт скопирован');}
  catch(e){setFeedback('Ошибка копирования: '+String(e));}finally{doing.current=false;setPending(false);setPendingAction('');}}
 if(data?.mini_collapsed)return <button className={'top-edge-tab edge-'+(data?.mini_side||'top')} aria-label="Развернуть пульт" onClick={()=>void act('collapse_transfer_window',false)}>Bridge</button>;
 return <main className="transfer-mini" aria-label="Мини-окно автопередачи" onPointerUp={()=>void call('activate_transfer_input').catch(()=>{})}
  onPointerDown={e=>{if(e.button===0&&!(e.target as HTMLElement).closest('button,select,input,textarea,a,pre,label'))void call('begin_transfer_drag').catch(e=>setError(String(e)));}}>
  <div className="mini-heading"><span className="mini-label" title="Перетащите за корпус — пульт закрепится к ближайшей стороне">Bridge<small className="mini-placement">{placement} · скрываемый пульт</small></span><button disabled={pending} aria-label="Скрыть мини-окно" onClick={()=>void act('hide_transfer_window')}>×</button></div>
  <div className="mini-notices">{visibleError&&<p role="alert">{visibleError}</p>}<PendingAction action={pendingAction}/><p role="status" className="mini-state">{transferStatus}</p></div>
  <div className="mini-content">
  <section className="mini-agents" aria-label="Агенты">
   <div><strong>GPT</strong><b title={data?.extension?.pin}>{data?.extension?.pin_match?'Наблюдаемый чат (расширение)':'Чат не наблюдается'}</b>
    <small>{data?.extension?.installed?'Расширение установлено':'Расширение не установлено'}</small>
    <small>{data?.extension?.recording&&data?.extension?.pin_match?'Локальная запись идёт':'Наблюдение не начато'}</small>
    <small>Захвачено: {data?.extension?.captured??0}{(data?.extension?.pending||data?.extension?.uncertain)?` · в работе ${(data?.extension?.pending||0)+(data?.extension?.uncertain||0)}`:''}</small>
   </div>
   <div><strong>Cursor</strong><span>{active?'Выполняет':acp?(data?.mini_cli_found===true?'CLI найден':data?.mini_cli_found===false?'CLI не найден':'CLI не проверен'):data?.mini_controller_connected?'Ожидает':'Не подключён'}</span><small>{data?.mini_executor||'Исполнитель не подтверждён'}</small></div>
  </section>
  <p className="muted">Выбор чата — в обычном Chrome: откройте нужный GPT-чат и нажмите «Наблюдать этот GPT-чат» в расширении.</p>
  <label className="bound-chat">Чат Cursor для автоотправки<select aria-label="Чат Cursor для автоотправки" disabled={pending||active} value={cursorOptions.value} onChange={e=>void act('select_automatic_cursor_chat',e.target.value)}>
   <option value="">Не выбран</option>
   {cursorOptions.rows.map(c=><option key={c.key} value={c.key} disabled={c.saved?false:!(c.selectable??c.available)}>{c.label}</option>)}
  </select></label>
  <button disabled={pending||active} onClick={()=>void (data?.automatic_cursor?.key&&!data.automatic_cursor.available?act('select_automatic_cursor_chat',data.automatic_cursor.key):act('list_automatic_cursor_chats'))}>{data?.automatic_cursor?.key&&!data.automatic_cursor.available?'Открыть выбранный чат Cursor':'Обновить чаты Cursor'}</button>
  <p className="muted">{data?.automatic_cursor?.detail||'Чат Cursor не выбран'}</p>
  <p className="muted">{data?.automatic_send?.detail||'Автоотправка выключена'}</p>
  <p className="muted">{data?.answer_auto_copy?.detail||(copyOn?'Автокопирование ответа: ВКЛ':'Автокопирование ответа: ВЫКЛ')}</p>
  <div className="mini-actions">
   <button aria-pressed={sendOn} disabled={pending} onClick={()=>void act(sendOn?'stop_automatic_send':'arm_automatic_send')}>{sendOn?'Автоотправка: ВКЛ':'Автоотправка: ВЫКЛ'}</button>
   <button aria-pressed={copyOn} disabled={pending} onClick={()=>void act('set_answer_auto_copy',!copyOn)}>{copyOn?'Автокопирование ответа: ВКЛ':'Автокопирование ответа: ВЫКЛ'}</button>
  </div>
  <p className="mini-project" title={data?.mini_project}>Проект: <code>{data?.mini_project?.split(/[\\/]/).pop()||'Не закреплён'}</code></p>
  {data?.mini_cli_transfer_verified&&!blocked&&!active&&!switching&&data?.mini_chat_available&&
   <p className="muted">Последняя передача через CLI проверена</p>}
  {typeof data?.elapsed_seconds==='number'&&<p className="muted">Длительность: {data.elapsed_seconds.toFixed(1)} с</p>}
  <section aria-label="Текущая задача"><pre>{data?.mini_task||'Новой задачи нет'}</pre></section>
  {blocked&&<p className="muted">Повтор не выполняется. Скопируйте отчёт для проверки; мини-окно не снимает блокировку.</p>}
  <div className="mini-actions">
    <button disabled={!data?.return_text} onClick={()=>setAnswer(!answer)}>Ответ агента</button>
   <button disabled={pending} onClick={()=>void copyReport()}>Скопировать отчёт</button>
  </div>
  {answer&&data?.return_text&&<section aria-label="Ответ агента" className="mini-answer">
   <p className="muted">Сохранённый ответ · {data.operation_id}. Просмотр не запускает задачу.</p><pre>{data.return_text}</pre>
   <button onClick={()=>void copyToClipboard(data.return_text).then(()=>setFeedback('Ответ скопирован')).catch(e=>setFeedback(String(e)))}>Копировать</button>
  </section>}
  {feedback&&<p role="status">{feedback}</p>}
  </div>
 </main>;
}
