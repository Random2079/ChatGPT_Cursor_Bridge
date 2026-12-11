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
