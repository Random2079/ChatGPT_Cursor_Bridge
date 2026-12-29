import React,{useEffect,useRef,useState} from 'react';
import {copyToClipboard,rpc} from './bridgeRpc';

type Observation={observed_at:number;values:Record<string,number>};
type Quota={observed_at:number|null;stale:boolean;windows:Record<string,number>};
type Compaction={count:number;last_at:number|null;source?:string;reliability?:string;reason?:string;observed_at?:number|null;archive_segments?:number|null;store_rows?:number|null};
type CursorSummary={number:number;text:string;masked:boolean};
type CursorHistory={available:boolean;summaries:CursorSummary[];archive_segments:number|null;last_archive_at:number|null};
type Session={
 alias:string;provider:'codex'|'cursor_acp';session_id:string;project_id:string|null;
 project_name:string;active:boolean;observation:Observation|null;
 compactions:Compaction|null;
 model?:string;mode?:string;transfer_state?:'idle'|'running';
 transfer_available?:boolean;previous_session_id?:string;rollback_available?:boolean;
};
type TransferOutcome={
 status:'activated'|'failed'|'refused'|'busy'|'uncertain';
 confirmed?:boolean;reason?:string;alias?:string;project_id?:string;
 previous_session_id?:string;new_session_id?:string;model?:string;mode?:string;
 operation_id?:string;return_delivery?:string;
};
type RollbackOutcome={status:'rolled_back'|'refused'|'failed'|'already';reason?:string;active_session_id?:string};
type Catalogue={
 quotas:{codex:Quota|null;cursor:Quota|null};
 sessions?:Session[];
 preferred_alias?:string;
 selected_session?:string|null;
};
type Summary={
 handoff:string;
 unfinished_ids:string[];
 incomplete:boolean;
 notes?:string;
 sources?:{ref:string;label:string;observed_at:string;available:boolean}[];
};

const timestamp=(value:number|null)=>value?new Date(value*1000).toLocaleString('ru-RU'):'неизвестно';
const tokens=(value:number|undefined)=>value===undefined?'неизвестно':value.toLocaleString('ru-RU');
const periods:Record<string,string>={primary:'основное окно',secondary:'второе окно',auto:'Auto',api:'API',total:'всего'};

function QuotaLine({name,quota}:{name:string;quota:Quota|null}){
 if(!quota)return <p>{name}: неизвестно</p>;
 return <p>{name} · остаток: {Object.entries(quota.windows).map(([period,value])=>
  `${periods[period]} ${value}%`).join(' · ')} · {quota.stale?'устаревший кэш':'кэш Bridge'} · {timestamp(quota.observed_at)}</p>;
}

function LocalSummary({summary}:{summary:Summary}){
 const [status,setStatus]=useState('');
 const [error,setError]=useState('');
 const sources=(summary.sources??[]).map(s=>`[${s.ref}] ${s.label} · ${s.observed_at}${s.available?'':' · недоступно'}`);
 const text=[summary.handoff,summary.notes&&'Решения и прогресс\n'+summary.notes].filter(Boolean).join('\n\n');
 async function copy(){
  setError('');
  setStatus('');
  try{
   await copyToClipboard(text);
   setStatus('Сводка скопирована');
  }catch{setError('Не удалось скопировать сводку.');}
 }
 return <section aria-label="Контекст проекта">
  <h2>Контекст для переноса</h2>
  {summary.incomplete&&<p className="warning">Снимок неполный или записи расходятся.</p>}
  <pre>{summary.handoff}</pre>
  {summary.notes&&<pre>{summary.notes}</pre>}
  {summary.unfinished_ids.length>0&&<details>
   <summary>Все незавершённые ID ({summary.unfinished_ids.length})</summary>
   <ul>{summary.unfinished_ids.map(id=><li key={id}><code>{id}</code></li>)}</ul>
  </details>}
  {sources.length>0&&<details><summary>Источники и время наблюдения</summary>
   <ul>{sources.map(line=><li key={line}>{line}</li>)}</ul>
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
const REASON_LABELS:Record<string,string>={
 format_unverified:'нулевое обнаружение не доказывает отсутствие сжатий',
 archive_missing:'архив сегментов не найден',
 archive_mismatch:'база и архив расходятся',
 store_unavailable:'локальная база недоступна',
 store_missing:'локальная база не найдена',
 baseline_missing:'нет измерения до задания',
 session_changed:'сессия изменилась во время задания',
};
function knownCompactions(session:Session|undefined){
 const data=session?.compactions;
 // A detected zero is a real observation; only the count has to be a number.
 if(!data||typeof data.count!=='number'||!Number.isFinite(data.count)||data.count<0)return null;
 return data;
}
function compactionTime(data:Compaction|null){
 return data&&typeof data.last_at==='number'&&Number.isFinite(data.last_at)&&data.last_at>0
  ?timestamp(data.last_at):'Неизвестно';
}

function TransferPreparation({projectId,call,notes}:{projectId:string|null;call:typeof rpc;notes:string}){
 const [report,setReport]=useState<Summary|null>(null);
 const [loading,setLoading]=useState(false);
 const [error,setError]=useState('');
 async function prepare(){
  if(!projectId)return;
  setLoading(true);
  setError('');
  setReport(null);
  try{
   const extra=notes.trim();
   setReport(extra?await call('multi_agent_handoff',projectId,extra):await call('multi_agent_handoff',projectId));
  }
  catch{setError('Не удалось подготовить сводку проекта.');}
  finally{setLoading(false);}
 }
 return <>
  <button className="context-prepare" type="button" disabled={!projectId||loading} onClick={()=>void prepare()}>
   {loading?'Готовлю перенос…':'Подготовить перенос'}
  </button>
  {!projectId&&<p className="muted">Для подготовки переноса выберите доступный проект.</p>}
  {error&&<p role="alert">{error}</p>}
  {report&&<div className="context-transfer">
   <p>Скопируйте сводку в новую сессию вручную. Исходная сессия и её история сохраняются.</p>
   <LocalSummary summary={report}/>
  </div>}
 </>;
}

const TRANSFER_REASONS:Record<string,string>={
 no_binding:'Привязка ChatGPT не подтверждена — результат остался локально.',
 binding_changed:'Привязка ChatGPT изменилась — результат остался локально.',
 auto_return_off:'Автовозврат выключен — результат остался локально.',
 not_successful:'Перенос не подтверждён — уведомление не отправлялось.',
};

function TransferAction({session,call,onDone,notes}:{
 session:Session;call:typeof rpc;onDone:(outcome:TransferOutcome)=>void;notes:string;
}){
 const [state,setState]=useState<'idle'|'running'>('idle');
 const [error,setError]=useState('');
 const supported=session.provider==='cursor_acp'&&!!session.project_id;
 const running=session.transfer_state==='running';
 const enabled=supported&&session.active&&session.transfer_available===true&&!running&&state==='idle';
 const blockedReason=!supported?'Переход доступен только для CursorCLI ACP.'
  :running||state==='running'?'Перенос уже выполняется.'
  :!session.active?'Перейти можно только из привязанной сессии.'
  :session.transfer_available!==true?'У агента есть активная работа или очередь — дождитесь завершения.'
  :'';
 async function start(){
  if(!enabled)return;
  setState('running');
  setError('');
  try{
   const outcome:TransferOutcome=await call('transfer_cursor_cli_acp_session',
    session.alias,session.session_id,notes);
   onDone(outcome);
  }catch{
   setError('Не удалось выполнить перенос. Состояние привязки не изменено.');
  }finally{setState('idle');}
 }
 if(!supported)return <p className="muted">Переход доступен только для CursorCLI ACP.</p>;
 return <>
  <button className="context-transfer-primary" type="button" disabled={!enabled} onClick={()=>void start()}>
   {state==='running'||running?'Создаю новую сессию…':'Перейти в новую сессию'}
  </button>
  {blockedReason&&!enabled&&state!=='running'&&<p className="muted">{blockedReason}</p>}
  {state==='running'&&<p role="status">Идёт перенос: создаю новую сессию, передаю контекст и проверяю подтверждение. Навигация и STOP доступны.</p>}
  {error&&<p role="alert">{error}</p>}
 </>;
}

function RollbackAction({session,call,previous,onRefresh}:{
 session:Session;call:typeof rpc;previous:string;onRefresh:()=>void;
}){
 const [confirming,setConfirming]=useState(false);
 const [rollback,setRollback]=useState<RollbackOutcome|null>(null);
 const [error,setError]=useState('');
 if(!previous)return null;
 async function doRollback(){
  setConfirming(false);
  setError('');
  try{
   const result:RollbackOutcome=await call('rollback_cursor_cli_acp_session',
    session.alias,session.session_id);
   setRollback(result);
   if(result.status==='rolled_back')onRefresh();
   else if(result.reason)setError(result.reason);
  }catch{setError('Не удалось вернуться к предыдущей сессии.');}
 }
 return <div className="context-rollback">
  {rollback?.status==='rolled_back'
   ?<p role="status">Возврат выполнен. Активная сессия: <code>{rollback.active_session_id}</code></p>
   :confirming?<div className="context-rollback-confirm">
    <p>Вернуться к предыдущей сессии? История сохраняется, повторного запуска заданий не будет.</p>
    <button type="button" onClick={()=>void doRollback()}>Подтвердить возврат</button>
    <button type="button" onClick={()=>setConfirming(false)}>Отмена</button>
   </div>
   :<button type="button" onClick={()=>setConfirming(true)}>Вернуться к предыдущей сессии</button>}
  {error&&<p role="alert">{error}</p>}
 </div>;
}

function TransferResult({session,outcome,call,onRefresh}:{
 session:Session;outcome:TransferOutcome;call:typeof rpc;onRefresh:()=>void;
}){
 const activated=outcome.status==='activated'&&outcome.confirmed===true;
 if(!activated)return <div className="context-transfer-result is-error">
  <p role="alert">{outcome.reason||'Перенос не выполнен. Прежняя привязка сохранена.'}</p>
  <p className="muted">Активная сессия: <code>{session.session_id}</code>. При неизвестном результате обновите контекст перед повтором.</p>
 </div>;
 const previous=outcome.previous_session_id??session.previous_session_id??'';
 return <div className="context-transfer-result">
  <p role="status">Контекст перенесён</p>
  <p>Активная сессия: <code>{outcome.new_session_id}</code></p>
  {outcome.model&&<p>Модель: <code>{outcome.model}</code></p>}
  {outcome.return_delivery&&outcome.return_delivery!=='queued'&&
   <p className="muted">{TRANSFER_REASONS[outcome.return_delivery]??'Уведомление ChatGPT не отправлено.'}</p>}
  <RollbackAction session={{...session,session_id:outcome.new_session_id??session.session_id}}
   call={call} previous={previous} onRefresh={onRefresh}/>
 </div>;
}

function CursorSummaries({session,call}:{session:Session;call:typeof rpc}){ const [history,setHistory]=useState<CursorHistory|null>(null);
 const [number,setNumber]=useState(0);
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState('');
 const selected=history?.summaries.find(entry=>entry.number===number);
 async function open(){
  setBusy(true);setMessage('');
  try{
   const data:CursorHistory=await call('cursor_summary_history',session.project_id,session.alias,session.session_id);
   setHistory(data);setNumber(data.summaries.at(-1)?.number??0);
  }catch{setMessage('Не удалось прочитать оригинальные summary Cursor.');}
  finally{setBusy(false);}
 }
 async function copy(entry:CursorSummary){
  try{await copyToClipboard(entry.text);setMessage('Summary скопирован');}
  catch{setMessage('Не удалось скопировать summary.');}
 }
 return <section className="context-cursor-history" aria-label="Оригинальные summary Cursor">
  <button type="button" disabled={busy} onClick={()=>void open()}>
   {busy?'Читаю summary…':history?'Обновить оригинальные summary Cursor':'Открыть оригинальные summary Cursor'}
  </button>
  {history&&!history.available&&<p>Хранилище summary недоступно.</p>}
  {history?.available&&history.summaries.length===0&&<p>Сохранённых summary нет.</p>}
  {selected&&<><label>Summary Cursor <select value={number} onChange={event=>{
   setNumber(Number(event.target.value));setMessage('');
  }}>
   {history?.summaries.map(entry=><option key={entry.number} value={entry.number}>№ {entry.number}</option>)}
  </select></label>
   <p>Дата отдельного summary неизвестна. Последний архивный сегмент · {timestamp(history?.last_archive_at??null)}</p>
   {selected.masked&&<p>Секреты и идентификаторы скрыты в просматриваемом тексте.</p>}
   <pre>{selected.text}</pre>
   <button type="button" onClick={()=>void copy(selected)}>Копировать полный summary</button>
  </>}
  {message&&<p role="status">{message}</p>}
 </section>;
}

export function ProjectContext({projectId,compact=false,call=rpc}:{projectId?:string;compact?:boolean;call?:typeof rpc}){
 const [summary,setSummary]=useState<Catalogue|null>(null);
 const [refresh,setRefresh]=useState(0);
 const [error,setError]=useState('');
 const [selected,setSelected]=useState('');
 const [selectionError,setSelectionError]=useState('');
 const [expanded,setExpanded]=useState(false);
 const card=useRef<HTMLElement>(null);
 useEffect(()=>{
  let live=true;
  setSummary(null);
  setError('');
  const load=projectId?call('get_context_sessions',projectId):call('get_context_sessions');
  load.then(data=>{if(live)setSummary(data);},
   ()=>{if(live)setError('Не удалось прочитать рабочие сессии.');});
  return ()=>{live=false;};
 },[call,projectId,refresh]);
 const sessions=(summary?.sessions??[]).filter(s=>!projectId||s.project_id===projectId);
 const bound=sessions.filter(s=>s.active);
 const current=sessions.find(s=>sessionKey(s)===(selected||summary?.selected_session))
  ??bound.find(s=>s.alias===summary?.preferred_alias)??bound[0];
 const others=sessions.filter(s=>s!==current);
 const compaction=knownCompactions(current);
 const count=compaction?.count;
 const [notes,setNotes]=useState('');
 const [outcome,setOutcome]=useState<TransferOutcome|null>(null);
 useEffect(()=>{setOutcome(null);},[selected]);
 const transferBusy=current?.transfer_state==='running'||outcome?.status==='activated';
 useEffect(()=>{
  if(!selected)return;
  card.current?.scrollIntoView?.({block:'start',inline:'nearest'});
 },[selected]);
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
   <section className="context-current" aria-label="Выбранная сессия" ref={card}>
    <h2>{current?.active?'Текущая сессия':'Выбранная сессия'}</h2>
    {current?<><div className="context-identity">
     <div><h3>{providerName(current)}{current.alias!==providerName(current)&&' · '+current.alias}</h3>
      <p>Проект: {current.project_name}</p></div>
     <span className={current.active?'context-bound':''}>{current.active?'Привязана':'Сохранена'}</span>
    </div>
    <div className="context-compactions">
     <div><strong className="context-count">{count===undefined?'Неизвестно':count}</strong><p>Сжатия контекста · справочно</p></div>
     {count!==undefined&&<div className="context-guide"><p>Количество сжатий информационное. Жёсткого порога переключения нет.</p></div>}
    </div>
    <div className="context-last"><span>Последнее сжатие</span><strong>{compactionTime(compaction)}</strong></div>
    {compaction&&<p className="muted">Источник: {compaction.source||'cursor_acp_store'} · достоверность: {compaction.reliability||'observed'}
     {compaction.reason?` · ${REASON_LABELS[compaction.reason]||compaction.reason}`:''}</p>}
    {current.provider==='cursor_acp'&&<div className="context-agent">
     <p>Агент: <b>{current.alias}</b> · модель: <code>{current.model||'неизвестно'}</code> · режим: {current.mode||'неизвестно'}</p>
     <p className="muted">Привязка: {current.active?'активная сессия':'сохранённая сессия'}
      {current.transfer_state==='running'?' · перенос выполняется':''}</p>
    </div>}
    {outcome?<TransferResult key={'result:'+sessionKey(current)} session={current} outcome={outcome}
      call={call} onRefresh={()=>setRefresh(i=>i+1)}/>:
     <TransferAction key={'transfer:'+sessionKey(current)} session={current} call={call} notes={notes}
      onDone={result=>{setOutcome(result);if(result.status==='activated')setRefresh(i=>i+1);}}/>}
    {outcome&&outcome.status!=='activated'&&
     <TransferAction key={'retry:'+sessionKey(current)} session={current} call={call} notes={notes}
      onDone={result=>{setOutcome(result);if(result.status==='activated')setRefresh(i=>i+1);}}/>}
    {current.project_id&&<details className="context-details"><summary>Добавить решения и прогресс</summary>
     <label>Решения и прогресс<textarea rows={2} maxLength={4000} value={notes} disabled={transferBusy}
      onChange={event=>setNotes(event.target.value)}/></label>
    </details>}
    <TransferPreparation key={'handoff:'+sessionKey(current)} projectId={current.project_id} call={call} notes={notes}/>
    {current.provider==='cursor_acp'&&current.project_id&&
     <CursorSummaries key={'history:'+sessionKey(current)} session={current} call={call}/>}
    <details className="context-details"><summary>Показатели и ID сессии</summary>
     <code>{current.session_id}</code>
     {current.previous_session_id&&<p>Предыдущая сессия: <code>{current.previous_session_id}</code></p>}
     <Usage session={current}/>
    </details></>:<>
     <p>{projectId?'У выбранного проекта нет привязанной сессии.':'Активная рабочая сессия не выбрана.'}</p>
     {projectId&&<TransferPreparation key={projectId} projectId={projectId} call={call} notes={notes}/>}
    </>}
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
  </>}
 </div>;
}
