// Presentation only: never bind a chat or resolve an ambiguous native ID here.
export function cursorChatOptions(rows:any[], selected:any){
 const pin=(row:any)=>String(row?.pin||String(row?.key||'').split(':').slice(2).join(':'));
 const unique=rows.filter((r,i)=>rows.findIndex(other=>other.key===r.key)===i);
 const selectedPin=selected&&pin(selected);
 const grouped=new Map<string,any[]>();
 for(const row of unique){const id=pin(row);grouped.set(id,[...(grouped.get(id)||[]),row]);}
 const collapsed=[...grouped.entries()].map(([id,group])=>{
  if(group.length===1)return group[0];
  const base=group.find(r=>r.key===selected?.key)||group[0];
  return {...base,key:id===selectedPin?selected.key:`cursor-ambiguous:${id}`,available:false,selectable:false,
   ambiguous:true,status:`${group.length} окна · выбор неоднозначен`};
 });
 const samePin=selectedPin?collapsed.filter(r=>pin(r)===selectedPin):[];
 const exact=collapsed.find(r=>r.key===selected?.key);
 const current=exact||(samePin.length===1?samePin[0]:null);
 const options=collapsed.map(row=>{
  const names=collapsed.filter(r=>r.title===row.title);
  const identity=names.length>1?` · ID ${pin(row)} · target ${row.target_id||String(row.key).split(':')[1]}`:'';
  return {...row,label:`${row.title}${identity} · ${row.status||'Не подтверждён'}`};
 });
 if(selected?.key&&!current&&!samePin.length)options.unshift({...selected,saved:true,label:`${selected.title||'Сохранённый чат'} · ${selected.status||'не подтверждён'}`});
 return {value:current?.key||selected?.key||'',rows:options};
}
