import {useState} from 'react';

type Entry={id:string;title:string;cwd:string;updated?:number|null;status?:string;disabled?:boolean};

const MAX_AGE_MS=30*24*60*60*1000;
export const folderKey=(cwd:string)=>cwd.replaceAll('\\','/').replace(/\/+$/,'').toLowerCase();
export const folderName=(cwd:string)=>cwd.split(/[/\\]/).filter(Boolean).at(-1)||'Без рабочей папки';
export const testFolder=(cwd:string)=>folderKey(cwd).split('/').some(part=>
 /^(?:bridge-cursor-cli-|bridge-codex-test|bridge-test|smoke_workspace$|_tmp_cli|stage2-cli-session-check$)/.test(part));

export function SessionDirectory({label,entries,value,onSelect,projects=false}:{
 label:string;entries:Entry[];value:string;onSelect:(id:string)=>void;projects?:boolean;
}){
 const [query,setQuery]=useState('');
 const [showAll,setShowAll]=useState(false);
 const selected=entries.find(entry=>entry.id===value);
 const needle=query.trim().toLowerCase();
 const hidden=(entry:Entry)=>entry.id!==value&&(testFolder(entry.cwd)||
  (!projects&&entry.updated!=null&&entry.updated>0&&Date.now()-entry.updated>MAX_AGE_MS));
 const groups=new Map<string,Entry[]>();
 for(const entry of [...entries].sort((a,b)=>(b.updated??0)-(a.updated??0))){
  if(!showAll&&hidden(entry))continue;
  if(needle&&![entry.title,entry.cwd,entry.id].some(text=>text.toLowerCase().includes(needle)))continue;
  const key=projects?'':folderKey(entry.cwd);
  const group=groups.get(key)||[];
  group.push(entry);groups.set(key,group);
 }
 return <details className="mini-directory">
  <summary>{label}{selected&&<>
   <span className="mini-directory-title" title={selected.title}>{selected.title}</span>
   {projects&&<small className="mini-directory-path" title={selected.cwd}>{selected.cwd}</small>}
  </>}</summary>
  <input type="search" aria-label={`Поиск · ${label}`} placeholder="Название, папка или ID"
   value={query} onChange={event=>setQuery(event.target.value)}/>
  {entries.some(hidden)&&<label className="mini-directory-filter"><input type="checkbox" checked={showAll}
   onChange={event=>setShowAll(event.target.checked)}/>{projects?'Показать тестовые':'Показать старые и тестовые'}</label>}
  <div className="mini-directory-results" role="group" aria-label={label}>
   {!groups.size&&<p className="mini-empty">Ничего не найдено</p>}
   {[...groups].map(([key,group])=><div className="mini-directory-group" key={key}>
    {!projects&&<div className="mini-directory-folder">
     <strong className="mini-directory-title" title={folderName(group[0].cwd)}>{folderName(group[0].cwd)}</strong>
     <small className="mini-directory-path" title={group[0].cwd}>{group[0].cwd}</small>
    </div>}
    {group.map(entry=><button type="button" key={entry.id} aria-pressed={value===entry.id} disabled={entry.disabled}
     onClick={()=>onSelect(entry.id)} title={[entry.title,entry.cwd].filter(Boolean).join('\n')}>
     <b className="mini-directory-title">{entry.title}</b><small className={projects?'mini-directory-path':undefined}>{projects?entry.cwd:[entry.id.slice(0,8),
      entry.updated?new Date(entry.updated).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'}):'',entry.status].filter(Boolean).join(' · ')}</small>
    </button>)}
   </div>)}
  </div>
 </details>;
}
