import React,{useEffect,useState} from 'react';
import {copyToClipboard,rpc} from './bridgeRpc';

type Observation={observed_at:number;values:Record<string,number>};
type Quota={observed_at:number|null;stale:boolean;windows:Record<string,number>};
type Session={
 alias:string;provider:'codex'|'cursor_acp';session_id:string;project_id:string|null;
 project_name:string;active:boolean;observation:Observation|null;
 compactions:{count:number;last_at:number|null}|null;
};
type Catalogue={
 quotas:{codex:Quota|null;cursor:Quota|null};
 sessions?:Session[];
 preferred_alias?:string;
 selected_session?:string|null;
};
type Summary=Catalogue&{
 project_id:string;
 handoff:string;
 unfinished_ids:string[];
 incomplete:boolean;
 observations:{alias:string;provider:'codex'|'cursor_acp';observation:Observation|null}[];
};

const timestamp=(value:number|null)=>value?new Date(value*1000).toLocaleString('ru-RU'):'неизвестно';
const tokens=(value:number|undefined)=>value===undefined?'неизвестно':value.toLocaleString('ru-RU');
const periods:Record<string,string>={primary:'основное окно',secondary:'второе окно',auto:'Auto',api:'API',total:'всего'};

function QuotaLine({name,quota}:{name:string;quota:Quota|null}){
 if(!quota)return <p>{name}: неизвестно</p>;
 return <p>{name} · остаток: {Object.entries(quota.windows).map(([period,value])=>
  `${periods[period]} ${value}%`).join(' · ')} · {quota.stale?'устаревший кэш':'кэш Bridge'} · {timestamp(quota.observed_at)}</p>;
}

function LocalSummary({summary,extra=''}:{summary:Summary;extra?:string}){
 const [status,setStatus]=useState('');
 const [error,setError]=useState('');
 const text=[extra,summary.handoff,summary.unfinished_ids.length
  ?'Все незавершённые задачи: '+summary.unfinished_ids.join(', '):''].filter(Boolean).join('\n\n');
 async function copy(){
  setError('');
  setStatus('');
  try{
   await copyToClipboard(text);
   setStatus('Сводка скопирована');
  }catch{setError('Не удалось скопировать сводку.');}
 }
 return <section aria-label="Контекст проекта">
  <h2>Локальная сводка</h2>
  {summary.incomplete&&<p className="warning">Снимок неполный или записи расходятся.</p>}
  <pre>{extra&&extra+'\n\n'}{summary.handoff}</pre>
  {summary.unfinished_ids.length>0&&<details>
   <summary>Все незавершённые ID ({summary.unfinished_ids.length})</summary>
   <ul>{summary.unfinished_ids.map(id=><li key={id}><code>{id}</code></li>)}</ul>
  </details>}
  <button type="button" onClick={()=>void copy()}>Копировать сводку</button>
  {error&&<p role="alert">{error}</p>}
  {status&&<p role="status">{status}</p>}
 </section>;
}

function Usage({session}:{session:Session}){
 const {observation,provider}=session;
 if(!observation)return <p>Показатели CLI: неизвестно</p>;
 const {values,observed_at}=observation;
 return <>
  {provider==='codex'?<p>Расход хода, токены. Вход: {tokens(values.input_tokens)}, из кэша: {tokens(values.cached_input_tokens)}, выход: {tokens(values.output_tokens)}. Окно сессии: неизвестно.</p>
   :<p>Окно сессии: {tokens(values.used)} из {tokens(values.size)} токенов.</p>}
  <p>Последнее наблюдение · <code>{provider==='codex'?'turn.completed.usage':'usage_update'}</code> · {timestamp(observed_at)}</p>
 </>;
}

const sessionKey=(s:Session)=>JSON.stringify([s.project_id,s.provider,s.alias,s.session_id]);
const providerName=(s:Session)=>s.provider==='codex'?'Codex':'CursorCLI';

function SessionTransfer({session,call}:{session:Session;call:typeof rpc}){
 const [report,setReport]=useState<Summary|null>(null);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState('');
 const [notes,setNotes]=useState('');
 const source=session.project_id;
 async function prepare(){
  if(!source)return;
  setLoading(true);
  setError('');
  try{setReport(await call('multi_agent_handoff',source));}
  catch{setError('Не удалось подготовить сводку проекта.');}
  finally{setLoading(false);}
 }
 return <>
  <button className="context-prepare" type="button" disabled={!source||loading} onClick={()=>void prepare()}>
   {loading?'Готовлю перенос…':'Подготовить перенос'}
  </button>
  {!source&&<p className="muted">Сводка доступна для проектов, открытых в Bridge.</p>}
  {error&&<p role="alert">{error}</p>}
  {report&&<div className="context-transfer">
   <p>Скопируйте сводку в новую сессию вручную. Исходная сессия и её история сохраняются.</p>
   <label>Решения и прогресс<textarea rows={2} maxLength={4000} value={notes} onChange={event=>setNotes(event.target.value)}/></label>
   <LocalSummary summary={report} extra={[`Источник: ${providerName(session)} · ${session.alias} · ${session.session_id}`,
    notes.trim()&&'Решения и прогресс\n'+notes.trim()].filter(Boolean).join('\n\n')}/>
  </div>}
 </>;
}

export function ProjectContext({projectId,compact=false,call=rpc}:{projectId?:string;compact?:boolean;call?:typeof rpc}){
 const [summary,setSummary]=useState<Catalogue|Summary|null>(null);
 const [refresh,setRefresh]=useState(0);
 const [error,setError]=useState('');
 const [selected,setSelected]=useState('');
 const [selectionError,setSelectionError]=useState('');
 const [expanded,setExpanded]=useState(false);
 const [showSummary,setShowSummary]=useState(false);
 useEffect(()=>{
  let live=true;
  setSummary(null);
  setError('');
  const load=projectId?call('multi_agent_handoff',projectId):call('get_context_sessions');
  load.then(data=>{if(live)setSummary(data);},
   ()=>{if(live)setError('Не удалось прочитать рабочие сессии.');});
  return ()=>{live=false;};
 },[call,projectId,refresh]);
 const sessions=summary?.sessions??[];
 const bound=sessions.filter(s=>(!projectId||s.project_id===projectId)&&s.active);
 const current=sessions.find(s=>sessionKey(s)===(selected||summary?.selected_session))
  ??bound.find(s=>s.alias===summary?.preferred_alias)??bound[0];
 const others=sessions.filter(s=>s!==current);
 const count=current?.compactions?.count;
 async function inspect(session:Session){
  const key=sessionKey(session);
  setSelected(key);
  setSelectionError('');
  try{await call('set_context_view_selection',projectId??null,key);}
  catch{setSelectionError('Не удалось сохранить выбор для следующего запуска.');}
 }
 return <div className="project-context context-page">
  <div className="context-heading">
   {compact?<p>Рабочие сессии</p>:<h1>Контекст</h1>}
   <button type="button" aria-label="Обновить контекст" title="Обновить контекст" disabled={!summary&&!error} onClick={()=>setRefresh(i=>i+1)}>
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M20 5v5h-5M4 19v-5h5M4.6 9a8 8 0 0 1 13.2-3L20 9M4 15l2.2 3a8 8 0 0 0 13.2-3"/></svg>
   </button>
  </div>
  {error&&<p role="alert">{error}</p>}
  {selectionError&&<p role="alert">{selectionError}</p>}
  {!summary&&!error&&<p role="status">Читаю рабочие сессии…</p>}
  {summary&&<>
   <section className="context-current" aria-label="Выбранная сессия">
    <h2>{current?.active?'Текущая сессия':'Выбранная сессия'}</h2>
    {current?<><div className="context-identity">
     <div><h3>{providerName(current)}{current.alias!==providerName(current)&&' · '+current.alias}</h3>
      <p>Проект: {current.project_name}</p></div>
     <span className={current.active?'context-bound':''}>{current.active?'Привязана':'Сохранена'}</span>
    </div>
    <div className="context-compactions">
     <div><strong className="context-count">{count===undefined?'Неизвестно':`${count} / 3`}</strong><p>Сжатия контекста</p></div>
     {count!==undefined&&<div className="context-guide"><div className="context-segments" aria-hidden="true">
      {[1,2,3].map(step=><i key={step} data-filled={count>=step}/>)}</div><p>Ориентир переноса</p></div>}
    </div>
    <div className="context-last"><span>Последнее сжатие</span><strong>{current.compactions?.last_at?timestamp(current.compactions.last_at):'Неизвестно'}</strong></div>
    {count===2&&<p className="context-warning">Наблюдалось 2 сжатия.</p>}
    {count!==undefined&&count>=3&&<p className="context-warning">Рекомендуется подготовить перенос.</p>}
    <SessionTransfer key={sessionKey(current)} session={current} call={call}/>
    <details className="context-details"><summary>Показатели и ID сессии</summary>
     <code>{current.session_id}</code><Usage session={current}/>
    </details></>:<p>{projectId?'У выбранного проекта нет привязанной сессии.':'Активная рабочая сессия не выбрана.'}</p>}
   </section>
   {others.length>0&&<section className="context-others" aria-label="Другие сессии">
    <h2>Другие сессии</h2>
    <ul>{(expanded?others:others.slice(0,3)).map(s=><li key={sessionKey(s)}>
     <button type="button" onClick={()=>void inspect(s)}>
      <span><b>{providerName(s)}{s.alias!==providerName(s)&&' · '+s.alias}</b><small>{s.project_name}</small></span>
      <span className="context-row-meta">{s.active?'Привязана':'Сохранена'} <span aria-hidden="true">›</span></span>
     </button>
    </li>)}</ul>
    {others.length>3&&<button type="button" aria-expanded={expanded} onClick={()=>setExpanded(on=>!on)}>
     {expanded?'Свернуть список':`Показать все (${others.length})`}
    </button>}
   </section>}
   <details className="context-details"><summary>Лимиты аккаунта</summary>
    <QuotaLine name="Codex" quota={summary.quotas.codex}/>
    <QuotaLine name="Cursor" quota={summary.quotas.cursor}/>
    <p>ChatGPT Web · остаток контекста и число сжатий: неизвестно</p>
   </details>
   {'handoff' in summary&&<>
    <button type="button" aria-expanded={showSummary} onClick={()=>setShowSummary(on=>!on)}>Локальная сводка проекта</button>
    {showSummary&&<LocalSummary summary={summary}/>}
   </>}
  </>}
 </div>;
}
