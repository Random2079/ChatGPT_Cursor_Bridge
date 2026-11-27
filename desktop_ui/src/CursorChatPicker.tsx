import {useState} from 'react';

type ChatRow={key:string,label:string,saved?:boolean,selectable?:boolean,available?:boolean};

export function CursorChatPicker({rows,value,disabled,onSelect}:{rows:ChatRow[],value:string,disabled?:boolean,onSelect:(key:string)=>void}){
 const [open,setOpen]=useState(false);
 const current=rows.find(row=>row.key===value);
 function choose(key:string){setOpen(false);onSelect(key);}
 return <div className="cursor-chat-picker">
  <span>Чат Cursor для автоотправки</span>
  <button type="button" aria-expanded={open} aria-label="Чат Cursor для автоотправки" disabled={disabled} onClick={()=>setOpen(shown=>!shown)}>{current?.label||'Не выбран'}</button>
  {open&&<ul role="listbox" aria-label="Чаты Cursor">
   <li><button type="button" role="option" aria-selected={value===''} disabled={disabled} onClick={()=>choose('')}>Не выбран</button></li>
   {rows.map(row=>{
    const blocked=row.saved?false:!(row.selectable??row.available);
    return <li key={row.key}><button type="button" role="option" aria-selected={row.key===value} disabled={disabled||blocked} onClick={()=>choose(row.key)}>{row.label}</button></li>;
   })}
  </ul>}
 </div>;
}
