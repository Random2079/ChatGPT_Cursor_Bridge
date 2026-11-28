import {useEffect,useState} from 'react';

type Agent={
 alias:string;
 title?:string;
 repo:string;
 session?:{active?:string};
};

type Session={
 id:string;
 title:string;
 cwd:string;
 updated_at:number|null;
 project_matches:boolean;
 writer:'free'|'busy'|'unknown';
};

function lastActivity(session:Session){
 return session.updated_at
  ?new Date(session.updated_at*1000).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'})
  :'Дата неизвестна';
}

export function CodexSessionPicker({agents,call,disabled,onSelect,onCreate,onAddProject}:{
 agents:Agent[];
 call:(method:string,...args:any[])=>Promise<any>;
 disabled:boolean;
 onSelect:(alias:string,id:string)=>Promise<boolean>;
 onCreate:(alias:string)=>Promise<boolean>;
 onAddProject:(cwd:string)=>void;
}){
 const [project,setProject]=useState('');
 const [revision,setRevision]=useState(0);
 const [choice,setChoice]=useState<{alias:string;id:string}|null>(null);
 const [catalog,setCatalog]=useState<{alias:string;rows:Session[];error:string}|null>(null);
 const agent=agents.find(item=>item.alias===project)||agents[0];
 const alias=agent?.alias||'';
 const active=agent?.session?.active||'';
 const id=choice?.alias===alias?choice.id:active;
 const listed=catalog?.alias===alias?catalog:null;
 const rows=listed?.rows||[];
 const row=rows.find(item=>item.id===id);

 useEffect(()=>{
  let live=true;
  setCatalog(null);
  void call('list_codex_sessions',alias).then(
   result=>{if(live)setCatalog({alias,rows:result?.sessions||[],error:''});},
   error=>{if(live)setCatalog({alias,rows:[],error:String(error)});},
  );
  return()=>{live=false;};
 },[alias,revision,call]);

 const matchingAgent=row&&agents.find(item=>item.repo?.replaceAll('/','\\').toLowerCase()===row.cwd.replaceAll('/','\\').toLowerCase());
 return <section className="mini-session-picker" aria-label="Локальные сессии Codex">
  {agents.length>0&&<label>Проект Codex
   <select aria-label="Проект Codex" value={alias} onChange={event=>{setProject(event.target.value);setChoice(null);}}>
    {agents.map(item=><option key={item.alias} value={item.alias}>{item.title||item.alias} · {item.repo}</option>)}
   </select>
  </label>}
  <label>Сессия Codex
   <select aria-label="Сессия Codex" value={id} onChange={event=>setChoice({alias,id:event.target.value})}>
    <option value="">Новая · при следующей задаче</option>
    {id&&!row&&<option value={id}>Сохранённая сессия · {id.slice(0,12)}…</option>}
    {rows.map(item=><option key={item.id} value={item.id}>
     {item.title} · {item.cwd} · {lastActivity(item)} · {item.id.slice(0,8)}{item.writer==='busy'?' · занята':''}
    </option>)}
   </select>
  </label>
  <button type="button" disabled={!listed} onClick={()=>setRevision(value=>value+1)}>Обновить список Codex</button>
  {!!alias&&<button type="button" disabled={disabled} onClick={()=>void onCreate(alias).then(ok=>{
   if(ok){setChoice(null);setRevision(value=>value+1);}
  })}>Создать сессию Codex</button>}
  {!listed&&<small role="status">Загружаю сессии Codex…</small>}
  {listed?.error&&<small role="status">{listed.error}</small>}
  {listed&&!listed.error&&!rows.length&&<small>Локальных сессий не найдено</small>}
  {row&&<>
   <small className="muted">{row.title} · {row.cwd} · {lastActivity(row)}</small>
   {row.writer!=='free'&&<small className="muted">{row.writer==='busy'?'Сессия открыта другим процессом':'Владелец записи не подтверждён'}</small>}
   {!row.project_matches&&<button type="button" disabled={disabled} onClick={()=>{
    if(matchingAgent){setProject(matchingAgent.alias);setChoice({alias:matchingAgent.alias,id:row.id});}
    else onAddProject(row.cwd);
   }}>{matchingAgent?'Перейти к проекту сессии':'Добавить исполнителя для проекта сессии'}</button>}
  </>}
  {!!alias&&id!==active&&(!id||row?.project_matches)&&<button type="button" disabled={disabled||!!id&&row?.writer!=='free'}
   onClick={()=>void onSelect(alias,id).then(ok=>{if(ok)setChoice(null);})}>Выбрать сессию Codex</button>}
 </section>;
}
