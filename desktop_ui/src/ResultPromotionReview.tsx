import {useEffect,useRef,useState} from 'react';

export function ResultPromotionReview({task,blocked,call}:{task:any;blocked:boolean;call:(method:string,...args:any[])=>Promise<any>}){
 const [preview,setPreview]=useState<any>(null),[error,setError]=useState(''),[pending,setPending]=useState(false);
 const doing=useRef(false),epoch=useRef(0);
 useEffect(()=>{epoch.current++;setPreview(null);setError('');},[task.id]);
 useEffect(()=>{setError('');},[task.promotion?.id,task.promotion?.state]);
 useEffect(()=>()=>{epoch.current++;},[]);
 if(!task.can_apply_result&&!task.promotion)return null;
 const record=task.promotion,applied=['applied','check_failed'].includes(record?.state);
 async function action(method:string,...args:any[]){
  if(doing.current)return;doing.current=true;setPending(true);setError('');const current=epoch.current;
  try{const r=await call(method,...args);if(epoch.current!==current)return;
   if(method==='prepare_result_promotion')setPreview(r);else setPreview(null);
  }catch(e){if(epoch.current===current){setError(String(e));setPreview(null);}}
  finally{doing.current=false;setPending(false);}
 }
 const disabled=blocked||pending;
 return <section aria-label="Перенос в основной проект">
  <h3>Основной проект</h3>
  {record&&<><p role="status">{record.message}</p><p className="muted">{record.original}</p>
   <details><summary>Резервная копия и проверки</summary><p>{record.backup}</p>
    {record.checks&&<><p>Новых ошибок: {record.checks.new?.length||0}; прежних: {record.checks.baseline?.length||0}.</p>
    <pre>{record.checks.stdout}{record.checks.stderr}</pre></>}
   </details></>}
  <div className="actions">
   {task.can_apply_result&&(!record||record.state==='rolled_back')&&<button disabled={disabled} onClick={()=>void action('prepare_result_promotion',task.id,false)}>Применить к основному проекту</button>}
   {applied&&<button disabled={disabled} onClick={()=>void action('open_promoted_app',task.id)}>Открыть основной проект</button>}
   {record&&record.state!=='rolled_back'&&<button disabled={disabled} onClick={()=>void action('prepare_result_promotion',task.id,true)}>Откатить перенос</button>}
  </div>
  {preview&&<section aria-label="Подтверждение переноса">
   <h4>{preview.kind==='rollback'?'Отменить перенос?':'Применить проверенную копию?'}</h4>
   <p>Основная папка: <b>{preview.original}</b></p>
   <ul>{preview.changes.map((f:any)=><li key={f.path}>{f.action}: <code>{f.path}</code></li>)}</ul>
   {preview.kind==='apply'&&<><p>Будет сохранена резервная копия. Проверки выполнятся в основном проекте до и после переноса.</p><code>{preview.test_cmd}</code></>}
   <p>Закройте основное приложение перед изменением файлов. Конфликтующие правки не перезаписываются. Git commit и push не выполняются.</p>
   <div className="actions"><button className="primary" disabled={disabled}
    onClick={()=>void action('confirm_result_promotion',task.id,preview.preview_id,true,preview.kind==='rollback')}>
    {preview.kind==='rollback'?'Подтверждаю откат':'Подтверждаю перенос'}</button>
    <button disabled={pending} onClick={()=>void action('cancel_result_promotion',preview.preview_id)}>Отмена</button></div>
  </section>}
  {applied&&<p className="muted">Открываются файлы основного проекта с отдельным профилем проверки приложения.</p>}
  {pending&&<p role="status">Проверяю…</p>}{error&&<p role="alert">{error}</p>}
 </section>;
}
