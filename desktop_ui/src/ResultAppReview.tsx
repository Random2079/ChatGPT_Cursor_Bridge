import React from 'react';

export function ResultAppReview({task, pending, blocked, onOpen}: {
 task:any; pending:boolean; blocked:boolean; onOpen:(id:string, token:string)=>void;
}) {
 const app=task.result_app;
 if(task.state!=='complete'||!app)return null;
 const running=app.status==='running';
 return <section aria-label="Проверить приложение">
  <div className="actions"><button disabled={pending||blocked||!app.available||running}
   onClick={()=>onOpen(task.id,app.token)}>{pending?'Запускаю…':running?'Приложение запущено':'Открыть результат'}</button>
   <span className="muted">{app.label||'Проверка приложения'}</span></div>
  <p role={app.status==='error'?'alert':'status'}>{blocked?'Сначала завершите или отмените подготовку текущей задачи.':app.message}</p>
  {app.available&&<details><summary>Какая копия откроется</summary><p>{app.project}</p><p>Открытие не означает принятие результата или перенос в оригинал.</p></details>}
  {app.log&&<details><summary>Журнал запуска приложения</summary><pre>{app.log}</pre></details>}
 </section>;
}
