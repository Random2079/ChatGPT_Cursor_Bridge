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

export function projectLabel(agent:{repo?:string;title?:string;alias?:string;project_id?:string}){
 const repo=String(agent?.repo||'').trim().replace(/[\\/]+$/,'');
 if(repo){
  const parts=repo.split(/[/\\]/).filter(Boolean);
  const name=parts[parts.length-1];
  if(name)return name;
 }
 return String(agent?.title||agent?.alias||agent?.project_id||'Проект').trim()||'Проект';
}

export function clipHomeText(text:string,max=56){
 const value=String(text||'').replace(/\s+/g,' ').trim();
 if(!value)return '';
 if(value.length<=max)return value;
 return value.slice(0,Math.max(1,max-1)).trimEnd()+'…';
}

/** Newest coalesced activity text for the home lane (detail → summary → kind). */
export function latestHomeAction(rows:ActivityRow[]){
 const list=coalesceActivityMessages(rows||[]);
 for(let i=list.length-1;i>=0;i-=1){
  const row=list[i];
  const detail=String(row.detail||'').trim();
  const summary=String(row.summary||'').trim();
  const raw=detail||summary||activityKindLabel(row.kind);
  if(raw)return raw;
 }
 return '';
}

export function formatElapsedMs(ms:number){
 const s=Math.max(0,Math.floor(Number(ms)||0)/1000);
 const m=Math.floor(s/60);
 const r=s%60;
 return String(m).padStart(2,'0')+':'+String(r).padStart(2,'0');
}

export type HomeLaneView={
 alias:string;
 project:string;
 action:string;
 elapsed:string;
};

/** Compact home rows for currently busy executors only. */
export function buildHomeLanes(
 agents:Array<{alias?:string;busy?:boolean;status?:string;repo?:string;title?:string;project_id?:string;current_started_at_ms?:number}>,
 activityByAlias:Record<string,ActivityRow[]>,
 nowMs:number,
 clipMax=56,
):HomeLaneView[]{
 const lanes:HomeLaneView[]=[];
 for(const agent of agents||[]){
  if(!(agent?.busy||agent?.status==='busy'))continue;
  const alias=String(agent.alias||'').trim();
  if(!alias)continue;
  const raw=latestHomeAction(activityByAlias[alias]||[]);
  const started=Number(agent.current_started_at_ms||0);
  const elapsedMs=started>0?Math.max(0,(Number(nowMs)||0)-started):0;
  lanes.push({
   alias,
   project:clipHomeText(projectLabel(agent),28),
   action:raw?clipHomeText(raw,clipMax):'Ожидание событий',
   elapsed:formatElapsedMs(elapsedMs),
  });
 }
 return lanes;
}
