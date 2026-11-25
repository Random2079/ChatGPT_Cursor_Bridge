import {useEffect,useRef,useState} from 'react';
import {copyToClipboard} from './App';
import {cursorChatOptions} from './cursorChatOptions';
import {PendingAction} from './PendingAction';

type Overall = 'ready'|'action'|'working'|'idle';

export function overallStatus(data:any,_acpMode?:boolean,_dirty?:boolean,offline?:boolean):{kind:Overall;label:string;hint:string}{
 if(offline)return {kind:'action',label:'Требуется действие',hint:'Нет связи с Bridge. Проверьте, что окно запущено.'};
 const ext=data?.extension||{};
 if(!data)return {kind:'idle',label:'Проверяю…',hint:'Смотрю расширение и чат Cursor.'};
 if(data.project_busy)return {kind:'idle',label:'Проектная задача занята',hint:'Автопередача ждёт. Команда не отправляется.'};
 if(!ext.installed)return {kind:'action',label:'Расширение Chrome',hint:'Расширение ещё не установлено в обычном Chrome.'};
 if(!ext.recording||!ext.pin_match)return {kind:'action',label:'Расширение Chrome',hint:'Откройте чат в обычном Chrome и нажмите «Наблюдать этот GPT-чат».'};
 if((ext.pending||0)+(ext.uncertain||0)>0)return {kind:'working',label:'Доставка не подтверждена',hint:'Повтор этой команды запрещён.'};
 if(data.automatic_send?.mode==='on'||data.automatic_send?.mode==='once')return {kind:'ready',label:'Автоотправка: ВКЛ',hint:'Каждая новая команда уходит в выбранный чат Cursor без повторного подтверждения.'};
 return {kind:'idle',label:'Наблюдение идёт',hint:'Автоотправка: ВЫКЛ. Запись локальная.'};
}

export function AutoTransferLivePanel({call,onClose,sharedPolling=false}:{call:(method:string,...args:any[])=>Promise<any>;onClose:()=>void;sharedPolling?:boolean}){
 const [data,setData]=useState<any>(null);
 const [pendingAction,setPendingAction]=useState('');
 const [error,setError]=useState(''),[pending,setPending]=useState(false),[offline,setOffline]=useState(false);
 const [diag,setDiag]=useState('');
 const doing=useRef(false),live=useRef(true);
 useEffect(()=>{live.current=true;let timer:ReturnType<typeof setTimeout>;
  async function poll(){
   try{if(doing.current)return;const s=await call(sharedPolling?'get_transfer_window_state':'get_auto_transfer_live_state');if(live.current&&!doing.current){setData(s);setOffline(false);}}
   catch(e){if(live.current){setError(String(e));setOffline(true);}}
   finally{if(live.current)timer=setTimeout(poll,1500);}}
  void poll();return()=>{live.current=false;clearTimeout(timer);};
 },[call,sharedPolling]);
 async function act(method:string,...args:any[]){if(doing.current)return;doing.current=true;setPending(true);setPendingAction(method);setError('');
  try{const r=await call(method,...args);if(live.current)setData((current:any)=>({...(current||{}),...(r||{})}));}
  catch(e){if(live.current)setError(String(e));}
  finally{doing.current=false;if(live.current){setPending(false);setPendingAction('');}}}
 async function copyDiagnostics(){if(doing.current)return;doing.current=true;setPending(true);
  try{const loaded=(document.querySelector('script[src*="assets/index-"]') as HTMLScriptElement|null)?.src.split('/').pop()||'';
   const report=await call('copy_auto_transfer_diagnostics',loaded);
   const text=typeof report==='string'?report:report?.text;if(!text)throw Error('Пустая диагностика');
   await copyToClipboard(text);if(live.current)setDiag('Скопировано.');}
  catch(e){if(live.current)setError(String(e));}
  finally{doing.current=false;if(live.current)setPending(false);}}
 const ext=data?.extension||{};
 const overall=overallStatus(data,true,false,offline);
 const cursorOptions=cursorChatOptions(data?.automatic_cursor_chats||[],data?.automatic_cursor);
 const sendOn=data?.automatic_send?.mode==='on'||data?.automatic_send?.mode==='once';
 const copyOn=data?.answer_auto_copy?.enabled!==false;
 return <dialog open aria-label="Автопередача">
  <div className="heading"><h2>Автопередача</h2><button onClick={onClose}>Закрыть</button></div>
  {error&&<p role="alert" className="transfer-error">{error}</p>}
  <PendingAction action={pendingAction}/>
  <section aria-label="Источник команд">
   <p><b>Источник</b> · Расширение Chrome</p>
   <p className="muted">Обычный Chrome записывает новую команду локально. Служебная вкладка для автопередачи не используется.</p>
   <p>{ext.installed?'Расширение установлено':'Расширение не установлено'} · {ext.recording&&ext.pin_match?'запись идёт':'наблюдение не начато'}</p>
   <p>Захвачено: {ext.captured??0}{(ext.pending||ext.uncertain)?` · в работе ${(ext.pending||0)+(ext.uncertain||0)}`:''}</p>
  </section>
  <section aria-label="Статусы" className="status-board">
   <p role="status"><b>{overall.label}</b> · {overall.hint}</p>
  </section>
  <label className="bound-chat">Чат Cursor для автоотправки<select aria-label="Чат Cursor для автоотправки" disabled={pending} value={cursorOptions.value} onChange={e=>void act('select_automatic_cursor_chat',e.target.value)}>
   <option value="">Не выбран</option>
   {cursorOptions.rows.map(c=><option key={c.key} value={c.key} disabled={c.saved?false:!(c.selectable??c.available)}>{c.label}</option>)}
  </select></label>
  <button disabled={pending} onClick={()=>void act('list_automatic_cursor_chats')}>Обновить чаты Cursor</button>
  <p className="muted">{data?.automatic_cursor?.detail||'Чат Cursor не выбран'}</p>
  <p className="muted">{data?.automatic_send?.detail||'Автоотправка выключена'}</p>
  <p className="muted">{data?.answer_auto_copy?.detail||(copyOn?'Автокопирование ответа: ВКЛ':'Автокопирование ответа: ВЫКЛ')}</p>
  <div className="actions">
   <button aria-pressed={sendOn} disabled={pending} onClick={()=>void act(sendOn?'stop_automatic_send':'arm_automatic_send')}>{sendOn?'Автоотправка: ВКЛ':'Автоотправка: ВЫКЛ'}</button>
   <button aria-pressed={copyOn} disabled={pending} onClick={()=>void act('set_answer_auto_copy',!copyOn)}>{copyOn?'Автокопирование ответа: ВКЛ':'Автокопирование ответа: ВЫКЛ'}</button>
  </div>
  <details>
   <summary>Диагностика</summary>
   {diag&&<p role="status">{diag}</p>}
   <button disabled={pending||offline} onClick={()=>void copyDiagnostics()}>Скопировать диагностику</button>
  </details>
 </dialog>;
}
