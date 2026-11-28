import {useEffect,useState} from 'react';
import {folderKey,folderName,SessionDirectory} from './SessionDirectory';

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

export function CodexSessionPicker({agents,projects,call,disabled,onSelect,onCreate,onAddProject,onChooseFolder}:{
 agents:Agent[];
 projects:{cwd:string;title:string}[];
 call:(method:string,...args:any[])=>Promise<any>;
 disabled:boolean;
 onSelect:(alias:string,id:string)=>Promise<boolean>;
 onCreate:(alias:string)=>Promise<boolean>;
 onAddProject:(cwd:string)=>void;
 onChooseFolder:()=>void;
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

 const matchingAgent=row&&agents.find(item=>folderKey(item.repo)===folderKey(row.cwd));
 const registered=agents.map(item=>({id:item.alias,title:item.title||item.alias,cwd:item.repo}));
 const folders=new Map<string,{id:string;title:string;cwd:string}>();
 for(const item of [...projects,...rows.map(row=>({cwd:row.cwd,title:folderName(row.cwd)}))]){
  const key=folderKey(item.cwd);
  if(!folders.has(key)&&!registered.some(agent=>folderKey(agent.cwd)===key))folders.set(key,{...item,id:'folder:'+key});
 }
 return <section className="mini-session-picker" aria-label="Локальные сессии Codex">
  <SessionDirectory label="Проекты Codex" projects value={alias} entries={[...registered,...folders.values()]} onSelect={key=>{
   if(key.startsWith('folder:')){
    const folder=folders.get(key.slice(7));
    if(folder&&!disabled)onAddProject(folder.cwd);
   }else{setProject(key);setChoice(null);}
  }}/>
  <SessionDirectory label="Сессии Codex" value={id} onSelect={id=>setChoice({alias,id})} entries={[
   ...(active?[{id:'',title:'Новая · при следующей задаче',cwd:agent?.repo||''}]:[]),
   ...(id&&!row?[{id,title:'Сохранённая сессия',cwd:agent?.repo||''}]:[]),
   ...rows.map(item=>({...item,updated:item.updated_at==null?null:item.updated_at*1000,
    status:item.writer==='busy'?'Занята':item.writer==='unknown'?'Запись не подтверждена':undefined})),
  ]}/>
  <button type="button" disabled={disabled} onClick={onChooseFolder}>Выбрать папку для Codex</button>
  <button type="button" disabled={!listed} onClick={()=>setRevision(value=>value+1)}>Обновить список Codex</button>
  {!!alias&&<button type="button" disabled={disabled} onClick={()=>void onCreate(alias).then(ok=>{
   if(ok){setChoice(null);setRevision(value=>value+1);}
  })}>Создать сессию Codex</button>}
  {!listed&&<small role="status">Загружаю сессии Codex…</small>}
  {listed?.error&&<small role="status">{listed.error}</small>}
  {listed&&!listed.error&&!rows.length&&<small>Локальных сессий не найдено</small>}
  {row&&<>
   <strong className="mini-directory-title" title={row.title}>{row.title}</strong>
   <small className="mini-directory-path" title={row.cwd}>{row.cwd}</small>
   <small className="muted">{lastActivity(row)}</small>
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
