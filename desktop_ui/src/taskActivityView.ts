/** Pure helpers for the Tasks page activity stream. */

export type ActivityRow={
 task_id?:string;
 alias?:string;
 kind:string;
 summary?:string;
 detail?:string;
 at_ms?:number;
 provider?:string;
 operation_id?:string;
 first_at_ms?:number;
 state?:string;
 paths?:string[];
 command?:string;
 exit_code?:number;
 changes?:{path:string;kind?:string}[];
 steps?:{text:string;state:string}[];
};

export type ActivitySnapshot={
 queriedTaskId:string;
 items?:ActivityRow[];
 active_operations?:ActivityRow[];
 plans?:ActivityRow[];
 executions?:Record<string,{status:string;at_ms?:number}>;
};

export const ACTIVITY_KIND_LABEL:Record<string,string>={
 file_read:'Чтение файла',
 file_write:'Запись файла',
 command:'Команда',
 test:'Тест',
 message:'Сообщение',
 error:'Ошибка',
 stage:'Этап',
 tool:'Инструмент',
 status:'Статус',
 result:'Результат',
 session:'Сессия',
 reasoning_summary:'Сводка агента',
 plan:'План',
};

const groupLabels:Record<string,string>={
 file_read:'Чтение файлов',file_write:'Изменения файлов',command:'Команды',test:'Тесты',
};
const operationStates:Record<string,string>={
 pending:'Ожидает запуска',in_progress:'Выполняется',completed:'Завершено',failed:'Ошибка',
 declined:'Отклонено',cancelled:'Отменено',interrupted:'Прервано',unconfirmed:'Исход не подтверждён',
};

export function operationStatus(state?:string){
 return state?operationStates[state]||'Исход неизвестен':'';
}

export function operationName(row:ActivityRow, compact=false){
 const paths=row.paths||[];
 const path=compact?paths[0]?.split(/[/\\]/).pop():paths.join(', ');
 const target=row.command||path||row.detail||row.summary;
 const label=activityKindLabel(row.kind);
 return target&&target!==label?label+' · '+target:label;
}

export function groupActivity(rows:ActivityRow[],taskId:string){
 const visible=rows.filter(row=>Object.hasOwn(ACTIVITY_KIND_LABEL,row.kind)&&row.kind!=='plan'
  &&(!taskId||!row.task_id||row.task_id===taskId));
 const ordered=[...visible].sort((a,b)=>(a.first_at_ms??a.at_ms??0)-(b.first_at_ms??b.at_ms??0));
 const groups:{label:string;rows:ActivityRow[]}[]=[];
 for(const row of coalesceActivityMessages(ordered)){
  const prev=groups.at(-1);
  if(groupLabels[row.kind]&&prev?.rows[0].kind===row.kind)prev.rows.push(row);
  else groups.push({label:activityKindLabel(row.kind),rows:[row]});
 }
 return groups.map(group=>group.rows.length>1
  ?{...group,label:groupLabels[group.rows[0].kind]+' · '+group.rows.length}:group);
}

export function activityKindLabel(kind:string){
 const key=String(kind||'').trim();
 return ACTIVITY_KIND_LABEL[key]||key||'Событие';
}

/** Merge consecutive assistant message chunks into readable messages. */
export function coalesceActivityMessages(items:ActivityRow[]):ActivityRow[]{
 const out:ActivityRow[]=[];
 for(const row of items||[]){
  if(!row||typeof row!=='object')continue;
  const kind=String(row.kind||'');
  const prev=out[out.length-1];
  if(kind==='message'&&prev&&prev.kind==='message'
   &&!prev.operation_id&&!row.operation_id
   &&String(prev.task_id||'')===String(row.task_id||'')
   &&String(prev.alias||'')===String(row.alias||'')){
   const left=String(prev.detail||'');
   const right=String(row.detail||'');
   prev.detail=(left&&right&&!left.endsWith(right)?left+right:left||right);
   prev.summary=prev.summary||row.summary||'assistant message';
   prev.at_ms=row.at_ms??prev.at_ms;
   continue;
  }
  out.push({...row});
 }
 return out;
}

export function countDispatcherLoad(agents:Array<{busy?:boolean;queue_length?:number;queue?:unknown[]}>){
 let active=0;
 let pending=0;
 for(const agent of agents||[]){
  if(agent?.busy)active+=1;
  const queued=Array.isArray(agent?.queue)?agent.queue.length:Number(agent?.queue_length||0);
  if(Number.isFinite(queued)&&queued>0)pending+=queued;
 }
 return {active,pending};
}

export function partitionTaskAgents<T extends {busy?:boolean;status?:string;queue_length?:number;queue?:unknown[]}>(
 agents:T[]):{active:T[];idle:T[]}{
 const active:T[]=[];
 const idle:T[]=[];
 for(const agent of agents||[]){
  const queued=Array.isArray(agent.queue)?agent.queue.length:Number(agent.queue_length||0);
  const working=!!agent.busy||agent.status==='busy'||agent.status==='queued'||queued>0;
  (working?active:idle).push(agent);
 }
 return {active,idle};
}

function escapeHtml(text:string){
 return String(text||'')
  .replace(/&/g,'&amp;')
  .replace(/</g,'&lt;')
  .replace(/>/g,'&gt;')
  .replace(/"/g,'&quot;')
  .replace(/'/g,'&#39;');
}

/** Escape HTML then apply a tiny safe Markdown subset for activity text. */
export function renderSafeMarkdown(text:string){
 let value=escapeHtml(text);
 value=value.replace(/`([^`]+)`/g,'<code>$1</code>');
 value=value.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
 value=value.replace(/\n/g,'<br/>');
 return value;
}

export function projectLabel(agent:{repo?:string;title?:string;alias?:string;project_id?:string}){
 const repo=String(agent?.repo||'').trim().replace(/[\\/]+$/,'');
 if(repo){
  const parts=repo.split(/[/\\]/).filter(Boolean);
  const name=parts[parts.length-1];
  if(name)return name;
 }
 return String(agent?.title||agent?.alias||agent?.project_id||'Проект').trim()||'Проект';
}

export function formatElapsedMs(ms:number){
 const seconds=Number.isFinite(ms)?Math.max(0,Math.floor(ms/1000)):0;
 const hours=Math.floor(seconds/3600);
 const pad=(value:number)=>String(value).padStart(2,'0');
 return (hours?hours+':':'')+pad(Math.floor(seconds/60)%60)+':'+pad(seconds%60);
}

export type HomeLaneView={
 alias:string;
 project:string;
 taskTitle:string;
 action:string;
 actionTitle:string;
 running:number;
 elapsed:string;
};

/** Compact home rows for currently busy executors only. */
export function buildHomeLanes(
 agents:Array<{alias?:string;busy?:boolean;status?:string;repo?:string;title?:string;project_id?:string;
  current_started_at_ms?:number;current_task_id?:string;current_title?:string;current_title_full?:string}>,
 activityByAlias:Record<string,ActivitySnapshot>,
 nowMs:number,
):HomeLaneView[]{
 const lanes:HomeLaneView[]=[];
 for(const agent of agents||[]){
  if(!(agent?.busy||agent?.status==='busy'))continue;
  const alias=String(agent.alias||'').trim();
  if(!alias)continue;
  const taskId=agent.current_task_id||'';
  const snapshot=activityByAlias[alias];
  const ops=taskId&&snapshot?.queriedTaskId===taskId
   ?(snapshot.active_operations??snapshot.items??[]).filter(row=>row.task_id===taskId
    &&(!row.alias||row.alias===alias)&&Object.hasOwn(groupLabels,row.kind)):[];
  const running=ops.filter(row=>row.state==='in_progress');
  const pool=running.length?running:ops.filter(row=>row.state==='pending');
  const operation=pool.reduce<ActivityRow|undefined>((latest,row)=>
   !latest||(row.at_ms??0)>=(latest.at_ms??0)?row:latest,undefined);
  const prefix=operation?.state==='pending'?'Ожидает · ':'';
  const started=Number(agent.current_started_at_ms||0);
  const elapsedMs=started>0?Math.max(0,(Number(nowMs)||0)-started):0;
  lanes.push({
   alias,
   project:projectLabel(agent),
   taskTitle:agent.current_title_full||agent.current_title||'',
   action:operation?prefix+operationName(operation,true):'Ожидание событий',
   actionTitle:operation?prefix+operationName(operation):'',
   running:running.length,
   elapsed:started>0?formatElapsedMs(elapsedMs):'',
  });
 }
 return lanes;
}
