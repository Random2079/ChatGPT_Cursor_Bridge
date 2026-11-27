// Presentation only: never bind a chat or resolve an ambiguous native ID here.
export function cursorChatOptions(rows:any[], selected:any){
 const pin=(row:any)=>String(row?.pin||String(row?.key||'').split(':').slice(2).join(':'));
 const unique=rows.filter((r,i)=>rows.findIndex(other=>other.key===r.key)===i);
 const samePin=selected&&pin(selected)?unique.filter(r=>pin(r)===pin(selected)):[];
 const exact=unique.find(r=>r.key===selected?.key);
 const current=exact||(samePin.length===1?samePin[0]:null);
 const options=unique.map(row=>{
  const names=unique.filter(r=>r.title===row.title);
  const identity=names.length>1?` · ID ${pin(row)} · target ${row.target_id||String(row.key).split(':')[1]}`:'';
  return {...row,label:`${row.title}${identity} · ${row.status||'Не подтверждён'}`};
 });
 if(selected?.key&&!current)options.unshift({...selected,saved:true,label:`${selected.title||'Сохранённый чат'} · ${selected.status||'не подтверждён'}`});
 return {value:current?.key||selected?.key||'',rows:options};
}
