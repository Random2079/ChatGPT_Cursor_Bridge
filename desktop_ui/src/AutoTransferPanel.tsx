import {useEffect,useRef,useState} from 'react';
import {AutoTransferLivePanel} from './AutoTransferLivePanel';

const states:Record<string,string>={idle:'Передача не запущена',watching:'Ожидаю новое завершённое задание GPT',
 sending_cursor:'Передаю задание Cursor',waiting_cursor:'Ожидаю завершённый отчёт Cursor',
 sending_gpt:'Возвращаю отчёт GPT',complete:'Одна передача завершена',stopped:'Остановлено',
 blocked:'Передача заблокирована',uncertain:'Доставка не подтверждена — повтор запрещён',
 paused_restart:'После перезапуска автоматического продолжения нет'};

export function OfflineAutoTransferPanel({call,onClose}:{call:(method:string,...args:any[])=>Promise<any>;onClose:()=>void}){
 const [liveView,setLiveView]=useState(false);
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[pending,setPending]=useState(false);
 const [connectionError,setConnectionError]=useState('');
 const [text,setText]=useState('@Cursor\nЭто искусственное задание для проверки транспорта. Файлы не менять.');
 const [gpt,setGpt]=useState('offline:gpt'),[cursor,setCursor]=useState('offline:cursor');
 const doing=useRef(false);
 useEffect(()=>{let live=true,timer:ReturnType<typeof setTimeout>;
  if(liveView)return;
  async function poll(){try{const state=await call('get_auto_transfer_state');if(live){setData(state);setConnectionError('');}}
   catch(e){if(live)setConnectionError(String(e));}
   finally{if(live)timer=setTimeout(poll,500);}}
  void poll();return()=>{live=false;clearTimeout(timer);};
 },[call,liveView]);
 async function act(method:string,...args:any[]){if(doing.current)return;doing.current=true;setPending(true);setError('');
  try{setData(await call(method,...args));}catch(e){setError(String(e));}finally{doing.current=false;setPending(false);}}
 const active=!!data?.permitted||['watching','sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state);
 const preview=data?.preview,stale=!!preview&&(preview.text!==text||preview.gpt_pin!==gpt||preview.cursor_pin!==cursor);
 const blocked=!data||!!connectionError||data.transport!=='offline'||data.live_available!==false||data.project_busy||active||pending;
 const terminal=data&&['idle','complete','stopped'].includes(data.state);
 if(liveView)return <AutoTransferLivePanel call={call} onClose={onClose}/>;
 return <dialog open aria-label="Автопередача"><div className="heading"><h2>Автопередача</h2><button onClick={onClose}>Закрыть</button></div>
  <p className="warning">Учебный прототип. Только искусственные чаты; реальная отправка недоступна.</p>
  <button disabled={active} onClick={()=>setLiveView(true)}>Настоящие чаты (CDP)</button>
  <p>Одна пара: задание GPT → Cursor → отчёт GPT. Новая задача требует нового разрешения.</p>
  <label>Главный GPT-чат<select aria-label="Главный GPT-чат" value={gpt} disabled={active||pending} onChange={e=>setGpt(e.target.value)}>
   <option value="offline:gpt">Учебный GPT · offline:gpt</option></select></label>
  <label>Целевой Cursor-чат<select aria-label="Целевой Cursor-чат" value={cursor} disabled={active||pending} onChange={e=>setCursor(e.target.value)}>
   <option value="offline:cursor">Учебный Cursor · offline:cursor</option></select></label>
  <p className="muted">Маркер: отдельная первая строка @Cursor. @Sol и выбор модели в этом прототипе не поддержаны.</p>
  <label htmlFor="auto-transfer-text">Искусственное сообщение GPT</label><textarea id="auto-transfer-text" value={text} maxLength={18000}
   disabled={active||pending} onChange={e=>setText(e.target.value)}/>
  <button disabled={!!blocked||!terminal||!text.trim()} onClick={()=>void act('prepare_auto_transfer',text,gpt,cursor)}>Подготовить учебную передачу</button>
  {preview&&<section aria-label="Разрешение автопередачи"><h3>Проверьте одну пару сообщений</h3>
   <p>Из {preview.gpt_pin} в {preview.cursor_pin} и обратно. До 10 минут, ровно одна пара.</p>
   <pre>{preview.payload}</pre><details><summary>Отпечаток задания</summary><code>{preview.sha256}</code></details>
   {stale&&<p role="alert">Сообщение или чат изменены. Подготовьте передачу заново.</p>}
   <button className="primary" disabled={!!blocked||stale} onClick={()=>void act('start_auto_transfer',preview.operation_id,true,gpt,cursor)}>Разрешить одну учебную передачу</button>
  </section>}
  <p role="status">{data&&!connectionError?states[data.state]||'Неизвестное состояние — запуск недоступен':'Нет подтверждённого соединения с backend'}</p>
  {data?.recipient&&<p>Текущий получатель: <strong>{data.recipient}</strong></p>}
  {active&&<button className="stop" onClick={()=>void call('stop_auto_transfer',data.operation_id).then(setData).catch(e=>setError(String(e)))}>Stop — остановить передачу</button>}
  {data?.project_busy&&<p role="alert">Другой режим Bridge занят. Учебный запуск недоступен.</p>}
  {(error||connectionError||data?.error)&&<p role="alert">{error||connectionError||data.error}</p>}
  {data?.return_text&&!preview&&<section aria-label="Возвращённый отчёт"><h3>Учебный отчёт возвращён GPT</h3><pre>{data.return_text}</pre></section>}
  <details><summary>Журнал учебной передачи</summary><pre>{JSON.stringify(data?.history||[],null,2)}</pre></details>
 </dialog>;
}

// Normal product entry: no fixture switch or offline endpoint in owner UI.
export function AutoTransferPanel({call,onClose}:{call:(method:string,...args:any[])=>Promise<any>;onClose:()=>void}){
 return <AutoTransferLivePanel call={call} onClose={onClose}/>;
}
