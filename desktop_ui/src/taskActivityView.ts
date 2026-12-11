/** Pure helpers for the Tasks page activity stream. */

export type ActivityRow={
 task_id?:string;
 alias?:string;
 kind:string;
 summary?:string;
 detail?:string;
 at_ms?:number;
 provider?:string;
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
};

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
