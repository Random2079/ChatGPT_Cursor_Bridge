import {useEffect,useRef,useState} from 'react';

const reasons:Record<string,string>={
 analysis_preview_required:'Подготовьте снимок и точный запрос. До вашего согласия отправки нет.',
 analysis_readiness_unverified:'Подключение выбранного GPT-чата пока не подтверждено.',
 analysis_readiness_error:'Не удалось проверить готовность GPT. Проверьте pin и подключение Chrome.',
 analysis_sessions_blocked:'Есть pending/uncertain. Повтор запрещён; сначала разберите прежнюю отправку.',
 analysis_backend_unreachable:'Связь с Bridge потеряна. Дождитесь восстановления подключения.',
 analysis_pin_not_open:'В Chrome Bridge не открыт выбранный чат.',
 analysis_chat_not_ready:'GPT не готов: проверьте вход, завершение ответа и пустое поле ввода.',
 composer_not_empty:'В поле ввода GPT остался черновик. Очистите его перед новым запросом.',
 chat_generating:'GPT ещё отвечает. Дождитесь завершения ответа.',
 draft_unreadable:'Не удалось проверить поле ввода GPT.',
 chat_probe_failed:'Не удалось прочитать выбранный GPT-чат.',
 chat_not_authorized_or_ready:'Проверьте вход в выбранный GPT-чат.',
};

export function AnalysisPanel({call,initialPin,onClose}: {call:(method:string,...args:any[])=>Promise<any>;initialPin:string;onClose:()=>void}){
 const [data,setData]=useState<any>(null),[pin,setPin]=useState(initialPin||''),[path,setPath]=useState('');
 const [error,setError]=useState(''),[pending,setPending]=useState(false),[result,setResult]=useState<any>(null);
 const doing=useRef(false),requestId=useRef(''),preparedPath=useRef('');
 useEffect(()=>{let live=true,timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const s=await call('get_analysis_state');if(live)setData(s);}catch(e){if(live){setError(String(e));
   setData((old:any)=>old?{...old,readiness:{ready:false,blockers:['analysis_backend_unreachable']}}:old);}}
   finally{if(live)timer=setTimeout(poll,1000);}}
  void poll();return()=>{live=false;clearTimeout(timer);};
 },[call]);
 async function act(method:string,...args:any[]){if(doing.current)return;doing.current=true;setPending(true);setError('');
  try{const value=await call(method,...args);setData(await call('get_analysis_state'));return value;}
  catch(e){setError(String(e));}finally{doing.current=false;setPending(false);}}
 async function choose(){const choice=await act('choose_analysis_file');if(choice?.path){setPath(choice.path);requestId.current='';}}
 async function prepare(){const next=await act('prepare_analysis',path,pin);if(next){setData(next);preparedPath.current=path;requestId.current='';setResult(null);}}
 const preview=data?.preview,offline=data?.transport==='offline';
 const stale=!!preview&&(pin!==preview.pin||path!==preparedPath.current);
 const allow=!!preview&&!pending&&!data?.busy&&!data?.project_busy&&!stale&&data?.readiness?.can_confirm;
 return <dialog open aria-label="Анализ GPT"><div className="heading"><h2>Анализ GPT</h2><button onClick={onClose}>Закрыть</button></div>
  <p>Исследование JSON-снимка без Cursor и без изменений проекта. Сейчас поддержаны только искусственные снимки.</p>
  <p><b>{offline?'Офлайн-проверка — искусственный ответ, без отправки GPT.':'До вашего нажатия отправки нет. Согласие действует только на показанный запрос и один вызов GPT.'}</b></p>
  <label>GPT-чат (точный pin)<input aria-label="GPT pin анализа" value={pin} disabled={pending||data?.busy} onChange={e=>setPin(e.target.value)}/></label>
  <div className="actions"><button disabled={pending||data?.busy||data?.project_busy} onClick={()=>void choose()}>Выбрать JSON-снимок</button>
   <span>{path||data?.preview?.source_file||'Снимок не выбран'}</span></div>
  <button disabled={!path||!pin||pending||data?.busy||data?.project_busy} onClick={()=>void prepare()}>Подготовить запрос анализа</button>
  <button disabled={pending||data?.busy} onClick={()=>void act('get_analysis_state',true)}>Проверить подключение GPT</button>
  {error&&<p role="alert">{error}</p>}{data?.error&&<p role="alert">{data.error}</p>}
  {data?.project_busy&&<p role="alert">Сейчас выполняется проектная задача. Дождитесь её завершения.</p>}
  {!!data?.readiness?.blockers?.length&&<ul aria-label="Блокировки анализа">{data.readiness.blockers.map((b:string)=><li key={b}>{reasons[b]||b}</li>)}</ul>}
  {preview&&<section aria-label="Preview анализа"><h3>Проверьте запрос</h3>
   <p>Снимок: {preview.snapshot_id}</p><p>SHA-256 исходного JSON: <code>{preview.sha256}</code></p>
   {preview.metadata?.schema==='btc_market_snapshot.v1'&&<><p>BTCUSDT · искусственные данные · срез {preview.metadata.cut_time_utc}</p>
    <p>Свечи unconfirmed не подтверждены и не считаются окончательными.</p>
    <ul>{preview.metadata.frames.map((f:any)=><li key={f.timeframe}>{f.timeframe}: проверенных {f.verified}, неподтверждённых {f.unconfirmed}</li>)}</ul></>}
   <p>Целевой чат: <code>{preview.pin}</code></p><p>SHA-256 запроса: <code>{preview.payload_sha256}</code></p>
   <pre aria-label="Точный запрос анализа">{preview.payload}</pre>
   {stale&&<p role="alert">Файл или pin изменён. Подготовьте запрос заново.</p>}
   <div className="actions"><button className="primary" disabled={!allow} onClick={()=>{requestId.current ||= crypto.randomUUID();void act('request_analysis',preview.operation_id,requestId.current,pin,true);}}>
    {offline?'Подтвердить офлайн-анализ':'Разрешить один анализ GPT'}</button>
    {!data.busy&&<button disabled={pending} onClick={()=>void act('stop_analysis',preview.operation_id)}>Отказаться</button>}</div>
  </section>}
  {data?.busy&&<div role="status">GPT Analysis выполняется.<button onClick={()=>void act('stop_analysis',data.operation_id)}>Остановить анализ</button></div>}
  <h3>Исследовательский архив</h3>{!data?.archive?.length&&<p>Ответов пока нет.</p>}
  {data?.archive?.map((r:any)=><div key={r.operation_id}><p>{r.snapshot_id} · {r.state} · {r.transport}</p>
   {r.state==='complete'?<button onClick={async()=>{try{setResult(await call('get_analysis_result',r.operation_id));}catch(e){setError(String(e));}}}>Открыть ответ {r.snapshot_id}</button>:<p>{r.detail||'Доставка ещё не подтверждена. Автоматического повтора нет.'}</p>}</div>)}
  {result&&<pre aria-label="Ответ исследования">{JSON.stringify(result,null,2)}</pre>}
 </dialog>;
}
