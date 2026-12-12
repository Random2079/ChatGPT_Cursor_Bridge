import {Fragment} from 'react';
import {
 ActivityRow,ActivitySnapshot,groupActivity,operationName,operationStatus,renderSafeMarkdown,
} from './taskActivityView';

const clock=new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
const stepLabel:Record<string,string>={pending:'Ожидает',in_progress:'В работе',completed:'Готово'};
const changeLabel:Record<string,string>={add:'Добавлен',update:'Изменён',delete:'Удалён'};

function Operation({row}:{row:ActivityRow}){
 const result=operationStatus(row.state);
 const timestamp=row.first_at_ms??row.at_ms;
 const title=operationName(row);
 const name=operationName(row,true);
 const details=Boolean(row.command||row.paths?.length||row.changes?.length||row.exit_code!=null||result);
 const state=<>{result&&<small className="mini-operation-status" data-state={row.state}>{result}</small>}</>;
 return <li className="mini-operation">
  {timestamp!=null&&timestamp>0&&<time dateTime={new Date(timestamp).toISOString()}>{clock.format(timestamp)}</time>}
  {details?<details>
   <summary title={title}><span className="mini-clamp">{name}</span>{state}</summary>
   <dl className="mini-operation-details">
    {row.command&&<><dt>Команда</dt><dd><code>{row.command}</code></dd></>}
    {(row.changes?.length||row.paths?.length)?<>
     <dt>Файлы</dt><dd><ul>{row.changes?.length
      ?row.changes.map((change,index)=><li key={index}><code>{change.path}</code>
       {change.kind&&changeLabel[change.kind]&&<small> · {changeLabel[change.kind]}</small>}</li>)
      :row.paths?.map((path,index)=><li key={index}><code>{path}</code></li>)}</ul></dd>
    </>:null}
    {(result||row.exit_code!=null)&&<><dt>Результат</dt>
     <dd>{result}{row.exit_code!=null&&<small>{result?' · ':''}Код выхода {row.exit_code}</small>}</dd></>}
   </dl>
  </details>:<div className="mini-operation-note">
   {row.summary&&row.summary!==row.detail&&<b title={row.summary}>{row.summary}</b>}
   {row.detail&&<p className="mini-md" dangerouslySetInnerHTML={{__html:renderSafeMarkdown(row.detail)}}/>}
  </div>}
 </li>;
}

export function TaskActivityTimeline({snapshot,taskId,execution,delivery}:{
 snapshot:ActivitySnapshot;taskId:string;execution:string;delivery:string;
}){
 const groups=groupActivity(snapshot.items||[],taskId);
 const plan=(snapshot.plans||[]).filter(row=>row.task_id===taskId&&row.steps?.length)
  .reduce<ActivityRow|undefined>((latest,row)=>!latest||(row.at_ms??0)>=(latest.at_ms??0)?row:latest,undefined);
 return <>
  {(execution||delivery)&&<dl className="mini-task-outcomes">
   <div><dt>Исполнение</dt><dd>{execution||'Нет данных'}</dd></div>
   <div><dt>Доставка</dt><dd>{delivery||'Нет данных'}</dd></div>
  </dl>}
  {!!plan?.steps?.length&&<div className="mini-task-plan">
   <b>План агента</b>
   <ul aria-label="План агента">{plan.steps.map((step,index)=><li key={index} data-state={step.state}>
    <span>{step.text}</span><small>{stepLabel[step.state]||'Нет статуса'}</small>
   </li>)}</ul>
  </div>}
  {groups.length?<ol className="mini-activity-list" aria-label="Лента действий">
   {groups.map((group,index)=><li className="mini-operation-group" key={index}>
    <b>{group.label}</b>
    <ol>{group.rows.map((row,rowIndex)=><Fragment key={row.operation_id||rowIndex}><Operation row={row}/></Fragment>)}</ol>
   </li>)}
  </ol>:<p className="mini-empty">Событий пока нет</p>}
 </>;
}
