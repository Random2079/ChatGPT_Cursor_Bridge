import {useEffect,useState} from 'react';

export function PendingAction({action}:{action:string}){
 const [seconds,setSeconds]=useState(0);
 useEffect(()=>{
  setSeconds(0);if(!action)return;
  const start=performance.now();
  const timer=setInterval(()=>setSeconds(Math.floor((performance.now()-start)/1000)),1000);
  return()=>clearInterval(timer);
 },[action]);
 if(!action)return null;
 const label=action==='select_transfer_chat'||action==='auto_connect_auto_transfer_chats'?'Подключаю выбранный GPT-чат'
  :action==='select_automatic_cursor_chat'?'Открываю и проверяю выбранный Cursor-чат'
  :action.startsWith('list_')?'Обновляю список чатов':'Выполняю действие';
 return <p role="status" className="mini-progress" aria-live="polite">{label}… {seconds} с. Повторно нажимать не нужно.</p>;
}
