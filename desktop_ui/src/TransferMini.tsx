import {useEffect,useRef,useState} from 'react';
import {rpc,copyToClipboard} from './bridgeRpc';
import {cursorChatOptions} from './cursorChatOptions';
import {CursorChatPicker} from './CursorChatPicker';
import {PendingAction} from './PendingAction';
import {CodexSessionPicker} from './CodexSessionPicker';
import {folderName,SessionDirectory,testFolder} from './SessionDirectory';
import {
 ActivitySnapshot,buildCopyReport,buildHomeLanes,countDispatcherLoad,formatElapsedMs,partitionTaskAgents,
} from './taskActivityView';
import {TaskActivityTimeline} from './TaskActivityTimeline';
import {ProjectContext} from './ProjectContext';

type Page='home'|'chats'|'tasks'|'history'|'agents'|'logs'|'context'|'settings'|'settings-connections'|'settings-automation'|'settings-appearance'|'settings-context'|'settings-diagnostics';

function channelShortPin(channel:any){
 return String(channel?.pin||'').replace(/-/g,'').slice(0,8)||'беседа';
}
function channelDisplayName(channel:any){
 const label=String(channel?.label||'').trim();
 return label||channelShortPin(channel);
}
function channelConnectLabel(channel:any){
 if(channel?.state==='connected')return 'Подключён';
 if(channel?.state==='waiting_document')return 'Ожидает документ';
 return 'Отключён';
}
function channelExecLabel(channel:any){
 if(channel?.channel_stopped||channel?.execution==='stopped')return 'Остановлен';
 if(channel?.execution==='running')return 'Выполняется';
 return 'Ожидает';
}

type CodexLimitWindow={
 period:'primary'|'secondary';
 remaining_percent:number|null;
 duration_minutes:number|null;
 resets_at:number|null;
};

type CursorLimitWindow={
 period:'auto'|'api';
 remaining_percent:number|null;
 resets_at:number|null;
};

type CodexLimitsView={
 windows:CodexLimitWindow[];
 refreshing:boolean;
 stale?:boolean;
 updated_at?:number|null;
};

type CursorLimitsView={
 windows:CursorLimitWindow[];
 total_remaining_percent?:number|null;
 refreshing:boolean;
 stale?:boolean;
 updated_at?:number|null;
 error?:string|null;
};

type RateLimitRow={
 key:string;
 label:string;
 remaining_percent:number|null;
 resets_at:number|null;
 duration_minutes:number|null;
 weekly:boolean;
};

function pad2(n:number){return String(n).padStart(2,'0');}

function sameLocalDay(a:Date,b:Date){
 return a.getFullYear()===b.getFullYear()&&a.getMonth()===b.getMonth()&&a.getDate()===b.getDate();
}

function formatResetAt(resetsAt:number,weekly:boolean,nowMs:number){
 const reset=new Date(resetsAt*1000);
 const now=new Date(nowMs);
 const clock=`${pad2(reset.getHours())}:${pad2(reset.getMinutes())}`;
 const day=`${pad2(reset.getDate())}.${pad2(reset.getMonth()+1)}`;
 if(weekly)return `Сброс ${day} в ${clock}`;
 if(sameLocalDay(reset,now))return `Сброс ${clock}`;
 return `Сброс ${day} ${clock}`;
}

function formatUpdatedAt(updatedAt:number|null|undefined,nowMs:number){
 if(updatedAt==null)return null;
 const at=new Date(updatedAt*1000);
 const age=Math.max(0,Math.floor(nowMs/1000-updatedAt));
 const clock=at.toLocaleString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
 if(age<60)return 'Обновлено '+clock;
 if(age<3600)return 'Обновлено '+clock+' · '+Math.floor(age/60)+' мин назад';
 return 'Обновлено '+clock;
}

function formatRemaining(value:number|null|undefined){
 if(value==null||Number.isNaN(value))return 'Нет данных';
 return value.toLocaleString('ru-RU',{maximumFractionDigits:1})+'%';
}

function codexLabel(period:CodexLimitWindow['period'],minutes:number|null){
 if(minutes!=null&&minutes>0){
  if(minutes%1440===0){
   const days=minutes/1440;
   return `Codex — ${days} ${days===1?'день':days<5?'дня':'дней'}`;
  }
  if(minutes%60===0){
   const hours=minutes/60;
   return `Codex — ${hours} ${hours===1?'час':hours<5?'часа':'часов'}`;
  }
  return `Codex — ${minutes} мин`;
 }
 return period==='primary'?'Codex — 5 часов':'Codex — 7 дней';
}

function cursorLabel(period:CursorLimitWindow['period']){
 return period==='auto'?'Cursor — Auto':'Cursor — API';
}

function buildRateLimitRows(codex?:CodexLimitsView,cursor?:CursorLimitsView):RateLimitRow[]{
 const rows:RateLimitRow[]=[];
 for(const window of codex?.windows||[]){
  const minutes=window.duration_minutes;
  rows.push({
   key:'codex-'+window.period,
   label:codexLabel(window.period,minutes),
   remaining_percent:window.remaining_percent,
   resets_at:window.resets_at,
   duration_minutes:minutes,
   weekly:minutes!=null&&minutes>=1440,
  });
 }
 for(const window of cursor?.windows||[]){
  rows.push({
   key:'cursor-'+window.period,
   label:cursorLabel(window.period),
   remaining_percent:window.remaining_percent,
   resets_at:window.resets_at,
   duration_minutes:null,
   weekly:true,
  });
 }
 return rows;
}

function RateLimits({codex,cursor,pending,onRefresh}:{
 codex?:CodexLimitsView;
 cursor?:CursorLimitsView;
 pending:boolean;
 onRefresh:()=>void;
}){
 const [nowMs,setNowMs]=useState(()=>Date.now());
 const askedStale=useRef(false);
 const refreshing=!!(codex?.refreshing||cursor?.refreshing);
 const stale=!!(codex?.stale||cursor?.stale);
 const updatedAt=[codex?.updated_at,cursor?.updated_at]
  .filter((value):value is number=>typeof value==='number')
  .sort((a,b)=>b-a)[0]??null;
 useEffect(()=>{
  const id=window.setInterval(()=>setNowMs(Date.now()),1000);
  return()=>window.clearInterval(id);
 },[]);
 useEffect(()=>{
  if(pending||refreshing||askedStale.current)return;
  const codexNeeds=!!codex&&(!!codex.stale||codex.updated_at==null);
  const cursorNeeds=!!cursor&&(!!cursor.stale||cursor.updated_at==null);
  if(codexNeeds||cursorNeeds){
   askedStale.current=true;
   onRefresh();
  }
 },[codex,cursor,pending,refreshing,onRefresh]);
 const updated=formatUpdatedAt(updatedAt,nowMs);
 const rows=buildRateLimitRows(codex,cursor);
 const total=cursor?.total_remaining_percent;
 return <section className="mini-rate-limits" aria-label="Лимиты" aria-busy={refreshing}>
  <div className="mini-rate-limits-head">
   <b>Лимиты</b>
   <button type="button" className="mini-icon" aria-label="Обновить лимиты"
    title="Обновить лимиты" disabled={pending||refreshing} onClick={onRefresh}>↻</button>
  </div>
  {(stale||updated)&&<small className="mini-rate-limits-meta">
   {stale?'Устарело':null}
   {stale&&updated?' · ':null}
   {updated}
  </small>}
  {rows.length?<div className="mini-rate-limits-grid">
   {rows.map(row=>{
    const reset=row.resets_at==null?null:new Date(row.resets_at*1000);
    const remaining=reset&&reset.getTime()<=nowMs?null:row.remaining_percent;
    return <div className="mini-rate-window" key={row.key}>
     <div><b>{row.label}</b><span>{formatRemaining(remaining)}</span></div>
     {remaining!=null&&<meter min={0} max={100} value={remaining} aria-label={row.label+' · осталось'}/>}
     <small>{reset
      ?<time dateTime={reset.toISOString()}>{formatResetAt(row.resets_at!,row.weekly,nowMs)}</time>
      :'Нет данных'}</small>
    </div>;
   })}
  </div>:<small>{refreshing?'Обновление…':'Нет данных'}</small>}
  <details className="mini-rate-limits-details">
   <summary>Общий лимит Cursor</summary>
   <small>{formatRemaining(total)}</small>
  </details>
 </section>;
}

const PRESETS=[
 {alias:'Bridge',repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge'},
 {alias:'SubRipper',repo:'C:\\Dev\\DS\\YouTube_Translator'},
];

const STATUS_LABEL:Record<string,string>={
 available:'доступен',busy:'занят',queued:'очередь',unavailable:'недоступен',error:'ошибка',
};
const EXEC_LABEL:Record<string,string>={
 sent:'Передано исполнителю',completed:'Выполнено',answered:'Ответ получен',done:'Выполнено',error:'Ошибка',stopped:'Стоп',
 refused:'Отказ',unavailable:'Недоступен',uncertain:'Неясно',queued:'В очереди',
 budget_exhausted:'Исчерпан бюджет',
};
const GPT_RETURN_LABEL:Record<string,string>={
 pending:'Ожидает возврата в GPT',sending:'Возврат в GPT',sent:'Ответ доставлен',
 held_pin:'Возврат привязан к прежнему чату',held_busy:'Ожидает GPT',
 held_draft:'Ожидает пустого поля GPT',held_streaming:'Ожидает конца генерации GPT',
 uncertain:'Доставка в GPT не подтверждена',cancelled:'Возврат отменён',
 not_attempted:'Возврат не отправлен',
 archived:'Возврат в архиве',
 local:'Результат сохранён в Bridge',not_queued:'Возврат в GPT не ставился в очередь',
};
const RETURN_SERVICE_ISSUE:Record<string,string>={
 owner_conflict:'канал занят другим экземпляром Bridge',
 thread_missing:'локальный сервис остановился',
 discovery_missing:'отсутствует файл подключения',
 discovery_restore_failed:'не удалось восстановить файл подключения',
 discovery_replaced:'файл подключения принадлежит другому экземпляру',
 discovery_unreadable:'не удалось прочитать файл подключения',
 startup_failed:'локальный сервис не запустился',
 config_missing:'отсутствует конфигурация Chrome',
 manual_returns_unverified:'не удалось проверить отметки ручного переноса',
};
const INBOX_ISSUE_LABEL:Record<string,string>={
 recipient_not_selected:'выберите исполнителя или укажите target в новой команде',
 cursor_unverified:'выбранный чат Cursor не подтверждён',
 unknown_target:'исполнитель не зарегистрирован',
 ambiguous_target:'имя подходит нескольким исполнителям',
 agent_stopped:'выбранный исполнитель остановлен',
 global_stop:'действует STOP',
 stopped:'передача остановлена',
 disarmed:'разрешение на отправку снято',
 control_unavailable:'управляющая команда недоступна',
 registry_chat_mismatch:'рабочий чат исполнителя изменился',
 model_not_supported:'этот исполнитель не принимает выбор модели',
 model_unavailable:'модель недоступна в каталоге исполнителя',
 cursor_cli_model_required:'выберите модель в настройках автозаданий CursorCLI или укажите model:',
 cursor_acp_session_required:'для Agent нужна ACP-сессия проекта. Создайте её в ручной отправке или укажите mode: ask',
 model_catalog_unavailable:'каталог моделей исполнителя недоступен',
 unavailable:'выбранный исполнитель недоступен',
 error:'ошибка при обработке команды',
 refused:'команда отклонена',
 event_expired:'истёк срок отправки',
 source_or_content_changed:'чат, документ или точный текст команды не подтверждены',
 gpt_binding_changed:'команда относится к предыдущему GPT-чату',
 one_shot_required:'автоотправка выключена',
 source_conflict_or_stop:'действует STOP',
 journal_pending_or_uncertain:'предыдущая передача требует проверки',
 journal_unavailable:'журнал передачи недоступен',
 invalid_command:'проверьте формат команды',
 executor_retargeted:'исполнитель изменился после захвата',
 executor_busy:'исполнитель ещё занят предыдущей задачей',
 cursor_retargeted:'чат Cursor изменился после захвата',
 already_seen_by_other_source:'эта команда уже учтена',
 model_requires_cli_target:'для выбора модели укажите CLI-исполнителя',
 pending_or_uncertain:'предыдущая команда ещё выполняется или требует проверки',
 execution_outcome_unconfirmed:'результат выполнения не подтверждён',
};

function statusClass(status:string){
 if(status==='available')return 'ok';
 if(status==='busy'||status==='queued')return 'run';
 if(status==='error')return 'bad';
 return 'warn';
}

function formatTime(ts:any){
 const n=Number(ts);
 if(!n)return '';
 try{return new Date(n*1000).toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});}
 catch{return '';}
}

function formatElapsed(ms:number){
 return formatElapsedMs(ms);
}

function historyTitle(item:any){
 const raw=String(item?.title||item?.request_text||item?.text||item?.detail||item?.status||'Задача').trim();
 const first=raw.split(/\r?\n/).map(s=>s.trim()).find(Boolean)||'Задача';
 return first.replace(/<<<[^>]+>>>/g,'').trim().slice(0,90)||'Задача';
}

function executionKey(item:any){
 if(item?.execution_status)return String(item.execution_status);
 if(item?.status==='answered'||item?.status==='done'||(item?.status==='sent'&&item.text))return 'completed';
 return String(item?.status||'');
}

function execStatus(item:any){
 if(item?.inbox_resolution==='abandoned')return 'Закрыто без повтора';
 if(item?.status==='answered')return EXEC_LABEL.answered;
 const key=executionKey(item);
 return EXEC_LABEL[key]||key||'—';
}

function gptDeliveryKey(item:any){
 return item?.gpt_return_status||(executionKey(item)==='completed'?'not_queued':'');
}

function deliveryStatus(item:any){
 if(gptDeliveryKey(item)==='archived'&&item?.gpt_return_detail==='manually_delivered')
  return 'Результат перенесён вручную';
 const detail=String(item?.gpt_return_detail||'');
 if(detail==='return_payload_too_large')return 'Ответ превышает допустимый размер';
 if(gptDeliveryKey(item)==='uncertain')return 'Отправка не подтверждена, автоматический повтор запрещён';
 if(gptDeliveryKey(item)==='held_streaming')return 'Ожидает завершения ответа ChatGPT';
 if(gptDeliveryKey(item)==='held_draft')return 'Ожидает освобождения поля ввода';
 if(detail==='return_connection_lost'||detail==='native_timeout')return 'Ожидает подключения расширения';
 if(item?.gpt_return_blocked_by)return 'Ожидает предыдущий результат';
 if(gptDeliveryKey(item)==='pending'&&!detail&&!item?.gpt_return_last_attempt?.reason)
  return 'Ожидает возврата в GPT · причина не подтверждена';
 return GPT_RETURN_LABEL[gptDeliveryKey(item)]||'';
}

function canConfirmManualReturn(item:any){
 const status=gptDeliveryKey(item);
 return ['pending','held_draft','held_streaming','held_pin','held_busy','not_attempted'].includes(status);
}

function technicalHistory(item:any){
 return [
  ['task_id',item.task_id],
  ['executor',item.executor||item.alias],
  ['executor_alias',item.alias],
  ['model',item.model],
  ['session_id',item.session_id||item.chat_id],
  ['execution_status',executionKey(item)],
  ['delivery_status',gptDeliveryKey(item)],
  ['execution_reason',item.detail==='gpt_return_queued'?'':item.detail],
  ['delivery_reason',item.gpt_return_detail],
  ...(item.acp_diagnostics?[['acp_diagnostics',JSON.stringify(item.acp_diagnostics,null,2)]]:[]),
 ].map(([key,value])=>key+': '+String(value||'—')).join('\n');
}

function deliveryLabel(item:any){
 if(!item)return 'Нет записей';
 return deliveryStatus(item)||execStatus(item);
}

function workHeadline(data:any,active:boolean){
 if(active){
  if(data?.state==='sending_cursor')return 'Передаёт в Cursor';
  if(data?.state==='waiting_cursor')return 'Ждёт ответ Cursor';
  if(data?.state==='sending_gpt')return 'Возвращает в GPT';
  return 'Выполняет задачу';
 }
 if(data?.multi_agents?.global_stop)return 'Остановлено';
 if(data?.gpt_return?.sending>0)return 'Возвращает в GPT';
 if(data?.gpt_return?.pending>0)return 'Ожидает доставки в GPT';
 return 'Ожидание задачи';
}

function workSubline(data:any,active:boolean){
 if(active){
  const agent=(data?.multi_agents?.agents||[]).find((a:any)=>a.busy||a.status==='busy');
  if(agent?.budget_warning)return (agent.alias||'Codex')+' · до лимита меньше минуты';
  return (agent?.title||agent?.alias||data?.automatic_cursor?.title||'Bridge')+' · '+(agent?.current_title||'текущая передача');
 }
 if(data?.gpt_return?.sending>0 || data?.gpt_return?.pending>0){
  const count=Number(data?.gpt_return?.pending||0);
  return count>0?'В очереди: '+count:'Результат передаётся';
 }
 return 'Нет активной передачи';
}


function DotMatrix({active}:{active:boolean}){
 return <svg className={'mini-matrix'+(active?' is-active':'')} viewBox="0 0 72 40" aria-hidden focusable="false">
  {Array.from({length:6},(_,row)=>Array.from({length:12},(_,col)=>{
   const wave=Math.sin((col/11)*Math.PI*2+(row/5)*1.2);
   const on=active?wave> -0.15:((col+row)%3!==0);
   return <circle key={row+'-'+col} className={on?'on':''} cx={3+col*6} cy={4+row*6} r={1.35}/>;
  }))}
 </svg>;
}

function BridgeMark(){
 return <span className="mini-logo-mark" aria-hidden>
  <i/><i/><i/><i/>
 </span>;
}

function ExecutionBudget({label,value,presets,disabled,save}:{
 label:string;value:number;presets:number[];disabled:boolean;save:(seconds:number)=>void;
}){
 const [custom,setCustom]=useState('');
 const seconds=Number(custom);
 const valid=/^\d+$/.test(custom)&&Number.isSafeInteger(seconds);
 return <div role="group" aria-label={label}>
  <div className="mini-actions">
   {[0,...presets].map(option=><button type="button" key={option}
    className={option===value?'primary':''} disabled={disabled} aria-pressed={option===value}
    onClick={()=>{setCustom('');save(option);}}>{option===0?'Без ограничения':`${option/60} мин`}</button>)}
  </div>
  <form className="mini-actions" onSubmit={event=>{
   event.preventDefault();
   if(valid&&!disabled){save(seconds);setCustom('');}
  }}>
   <input type="text" inputMode="numeric" aria-label="Свой лимит, секунды" placeholder={`${value} с`}
    value={custom} disabled={disabled} onChange={event=>setCustom(event.target.value)}/>
   <button type="submit" disabled={disabled||!valid}>Сохранить лимит</button>
  </form>
 </div>;
}

export function TransferMini({call=rpc}:{call?:(method:string,...args:any[])=>Promise<any>}){
 const [data,setData]=useState<any>(null),[error,setError]=useState(''),[feedback,setFeedback]=useState('');
 const [pollError,setPollError]=useState('');
 const [pending,setPending]=useState(false);
 const [page,setPage]=useState<Page>('home');
 const [regAlias,setRegAlias]=useState('Bridge');
 const [regRepo,setRegRepo]=useState(PRESETS[0].repo);
 const [regChatKey,setRegChatKey]=useState('');
 const [regExecutor,setRegExecutor]=useState<'cursor'|'codex'|'cursor_cli'>('cursor');
 const [regCursorMode,setRegCursorMode]=useState<'ask'|'agent'>('agent');
 const [regCursorModel,setRegCursorModel]=useState('auto');
 const [adding,setAdding]=useState(false);
 const [manualAlias,setManualAlias]=useState(''),[manualTask,setManualTask]=useState('');
 const [cursorMode,setCursorMode]=useState('');
 const [cursorPrefs,setCursorPrefs]=useState<{alias:string;mode:'ask'|'agent';model:string}|null>(null);
 const [cursorPrefModels,setCursorPrefModels]=useState<{
  ask?:string[];agent?:string[];names?:Record<string,string>;notes?:Record<string,string>;
 }|null>(null);
 const [modelQuery,setModelQuery]=useState<string|null>(null);
 const [acpModels,setAcpModels]=useState<any>(null);
 const [menuFor,setMenuFor]=useState('');
 const [chatMenu,setChatMenu]=useState('');
 const [chatRename,setChatRename]=useState('');
 const [chatRenameValue,setChatRenameValue]=useState('');
 const [chatDisconnect,setChatDisconnect]=useState('');
 const [history,setHistory]=useState<any>(null);
 const [captureEvents,setCaptureEvents]=useState<any[]>([]);
 const [captureSelector,setCaptureSelector]=useState('');
 const [confirmInbox,setConfirmInbox]=useState('');
 const [confirmManual,setConfirmManual]=useState('');
 const [expanded,setExpanded]=useState('');
 const [rebindAlias,setRebindAlias]=useState('');
 const [elapsedMs,setElapsedMs]=useState(0);
 const [nowMs,setNowMs]=useState(()=>Date.now());
 const [taskActivity,setTaskActivity]=useState<Record<string,ActivitySnapshot>>({});
 const [activityHistory,setActivityHistory]=useState<Record<string,any[]>>({});
 const [activityOpen,setActivityOpen]=useState('');
 const [hiddenDoc,setHiddenDoc]=useState(()=>typeof document!=='undefined'&&document.hidden);
 const doing=useRef(false),generation=useRef(0),mounted=useRef(true);
 const activeSince=useRef<number|null>(null);
 const [pendingAction,setPendingAction]=useState('');
 const [testingNotification,setTestingNotification]=useState(false);
 const [notificationCheck,setNotificationCheck]=useState('');
 const [fitsPanel,setFitsPanel]=useState(()=>{const w=window.innerWidth,h=window.innerHeight;return w<1||h<1||(w>=100&&h>=70);});
 const resizeRef=useRef<{x:number,y:number,w:number,h:number,direction:number}|null>(null);
 const geometryQueue=useRef<Promise<void>>(Promise.resolve());
 const requestedWide=useRef(false);
 const wide=page!=='home';
 function changeGeometry(method:string,...args:any[]){
  geometryQueue.current=geometryQueue.current.then(async()=>{
   const result=await call(method,...args);
   if(mounted.current&&result?.size)setData((prev:any)=>prev?{...prev,mini_size:result.size}:prev);
  }).catch(err=>{if(mounted.current)setError(String(err));});
 }
 useEffect(()=>{
  if(requestedWide.current===wide)return;
  requestedWide.current=wide;
  changeGeometry('set_transfer_window_expanded',wide);
 },[wide,call]);

 useEffect(()=>{const check=()=>{const w=window.innerWidth,h=window.innerHeight;setFitsPanel(w<1||h<1||(w>=100&&h>=70));};check();window.addEventListener('resize',check);const id=window.setInterval(check,200);return()=>{window.removeEventListener('resize',check);window.clearInterval(id);};},[]);
 useEffect(()=>{const onVis=()=>setHiddenDoc(document.hidden);document.addEventListener('visibilitychange',onVis);return()=>document.removeEventListener('visibilitychange',onVis);},[]);
 useEffect(()=>{mounted.current=true;let live=true,timer:ReturnType<typeof setTimeout>;
  async function poll(){const revision=generation.current;try{if(doing.current)return;const value=await call('get_transfer_window_state');if(live&&revision===generation.current&&!doing.current){setData(value);setPollError('');}}
   catch(e){if(live&&revision===generation.current&&!doing.current)setPollError(String(e));}
   finally{if(live)timer=setTimeout(poll,1000);}}
  void poll();return()=>{live=false;mounted.current=false;clearTimeout(timer);};
 },[call]);

 useEffect(()=>{if(feedback){const t=window.setTimeout(()=>setFeedback(''),2800);return()=>clearTimeout(t);}},[feedback]);
 useEffect(()=>{
  let live=true;
  void (async()=>{
   try{
    const result=await call('list_multi_agent_history','',8);
    if(live)setHistory((prev:any)=>prev?.alias?prev:result);
   }catch{/* home last-task is best-effort */}
  })();
  return()=>{live=false;};
 },[call,data?.multi_agents?.agents?.length]);

 const agentBusy=(data?.multi_agents?.agents||[]).find((a:any)=>a.busy||a.status==='busy');
 const active=['sending_cursor','waiting_cursor','sending_gpt'].includes(data?.state)||data?.acp_live?.state==='sending'||!!agentBusy;
 useEffect(()=>{
  if(active){
   if(activeSince.current==null)activeSince.current=Date.now();
  }else{
   activeSince.current=null;setElapsedMs(0);
  }
 },[active]);
 useEffect(()=>{
  if(!active||hiddenDoc)return;
  const tick=()=>{if(activeSince.current!=null)setElapsedMs(Date.now()-activeSince.current);};
  tick();
  const id=window.setInterval(tick,1000);
  return()=>window.clearInterval(id);
 },[active,hiddenDoc]);
 useEffect(()=>{
  if(hiddenDoc)return;
  if(page!=='tasks'&&page!=='home')return;
  const id=window.setInterval(()=>setNowMs(Date.now()),1000);
  return()=>window.clearInterval(id);
 },[page,hiddenDoc]);
 const openTaskId=String((data?.multi_agents?.agents||[])
  .find((row:any)=>row.alias===activityOpen)?.current_task_id||'');
 useEffect(()=>{
  if(page!=='tasks'||!activityOpen||hiddenDoc)return;
  let live=true,timer:ReturnType<typeof setTimeout>;
  async function pull(){
   await Promise.allSettled([
    call('list_task_activity',activityOpen,openTaskId,80).then(view=>{
     if(live&&mounted.current)setTaskActivity(prev=>({...prev,[activityOpen]:{...view,queriedTaskId:openTaskId}}));
    }),
    call('list_multi_agent_history',activityOpen,30).then(view=>{
     if(live&&mounted.current)setActivityHistory(prev=>({...prev,[activityOpen]:view?.items||[]}));
    }),
   ]);
   if(live)timer=setTimeout(pull,1500);
  }
  void pull();
  return()=>{live=false;clearTimeout(timer);};
 },[page,activityOpen,openTaskId,hiddenDoc,call]);
 const homeBusyKey=JSON.stringify((data?.multi_agents?.agents||[])
  .filter((row:any)=>row?.busy||row?.status==='busy')
  .filter((row:any)=>row.alias&&row.current_task_id)
  .map((row:any)=>[String(row.alias),String(row.current_task_id)]));
 useEffect(()=>{
  if(page!=='home'||hiddenDoc||homeBusyKey==='[]')return;
  let live=true,timer:ReturnType<typeof setTimeout>;
  const busy:[string,string][]=JSON.parse(homeBusyKey);
  async function pull(){
   await Promise.all(busy.map(async([alias,taskId])=>{
    try{
     const view=await call('list_task_activity',alias,taskId,40);
     if(live&&mounted.current){
      setTaskActivity(prev=>({...prev,[alias]:{...view,queriedTaskId:taskId}}));
     }
    }catch{/* home activity is best-effort */}
   }));
   if(live)timer=setTimeout(pull,1500);
  }
  void pull();
  return()=>{live=false;clearTimeout(timer);};
 },[page,hiddenDoc,homeBusyKey,call]);

 async function act(method:string,...args:any[]){
  if(doing.current)return false;
  doing.current=true;generation.current++;setPending(true);setPendingAction(method);setError('');
  try{const result=await call(method,...args);
   let fresh:any=null;
   try{fresh=await call('get_transfer_window_state');}
   catch(e){if(mounted.current)setPollError(String(e));}
   if(mounted.current){setData({...(fresh||{}),...(result||{})});setPollError('');if(method==='collapse_transfer_window'&&args[0]===false)setFitsPanel(true);}
   return true;}catch(e){setError(String(e));return false;}
  finally{doing.current=false;setPending(false);setPendingAction('');}
 }

 const cursorOptions=cursorChatOptions(data?.automatic_cursor_chats||[],data?.automatic_cursor);
 const agents=data?.multi_agents?.agents||[];
 const loadCounts=countDispatcherLoad(agents);
 const maxParallel=Number(data?.multi_agents?.max_parallel||2);
 const codexAgent=agents.find((a:any)=>a.executor==='codex');
 const codexOk=!!codexAgent&&(codexAgent.availability==='available'||codexAgent.status==='available'||codexAgent.busy===true);
 const defaultAlias=String(data?.multi_agents?.default_alias||'');
 const defaultAgent=agents.find((a:any)=>a.alias===defaultAlias);
 const manualAgent=agents.find((a:any)=>a.alias===manualAlias);
 const hardError=error||pollError||(data?.mini_window_error&&!String(data.mini_window_error).includes('GetCursorPos')?data.mini_window_error:'')||data?.connection_error||'';
 const isolatedChats=!!data?.gpt_channels?.isolated;
 const gptChannels=Array.isArray(data?.gpt_channels?.channels)?data.gpt_channels.channels:[];
 const selectedChannel=gptChannels.find((row:any)=>row.binding_id===data?.gpt_channels?.selected_binding_id)||gptChannels[0]||null;
 const sendOn=isolatedChats?(selectedChannel?.auto_send==='on'):(data?.automatic_send?.mode==='on'||data?.automatic_send?.mode==='once');
 const returnOn=isolatedChats?(selectedChannel?.auto_return==='on'):!!(data?.gpt_return?.armed||data?.gpt_return?.mode==='on');
 const channelStopped=!!(isolatedChats&&selectedChannel?.channel_stopped);
 const selectedBinding=String(selectedChannel?.binding_id||'');
 const toggleSend=()=>{
  if(isolatedChats){
   if(!selectedBinding)return;
   void act(sendOn?'disarm_channel_automatic_send':'arm_channel_automatic_send',selectedBinding);
   return;
  }
  void act(sendOn?'stop_automatic_send':'arm_automatic_send');
 };
 const toggleReturn=()=>{
  if(isolatedChats){
   if(!selectedBinding)return;
   void act(returnOn?'disarm_channel_gpt_return':'arm_channel_gpt_return',selectedBinding);
   return;
  }
  void act(returnOn?'stop_gpt_return':'arm_gpt_return');
 };
 const returnIssue=RETURN_SERVICE_ISSUE[data?.gpt_return?.relay_health];
 const copyOn=data?.answer_auto_copy?.enabled!==false;
 const gptOk=isolatedChats?(selectedChannel?.state==='connected'):!!(data?.extension?.recording&&data?.extension?.pin_match);
 // Home chips: CursorCLI = selected CLI session readiness, not Desktop CDP (:9226).
 const cursorCliAgents=agents.filter((a:any)=>a.executor==='cursor_cli'||String(a.alias||'')==='CursorCLI');
 const cursorCliAgent=cursorCliAgents.find((a:any)=>a.availability==='available'||a.status==='available'||a.busy)
  ||cursorCliAgents[0];
 const cliSessions=data?.cursor_cli_sessions;
 const [cursorCliProject,setCursorCliProject]=useState('');
 const cursorCliProjects=cliSessions?.projects||[];
 const cursorCliProjectId=cursorCliProjects.some((project:any)=>project.id===cursorCliProject)
  ?cursorCliProject:cursorCliProjects.find((project:any)=>project.cwd===cliSessions?.selected?.cwd&&!testFolder(project.cwd))?.id||
   cursorCliProjects.find((project:any)=>!testFolder(project.cwd))?.id||'';
 const [cursorCliFolder,setCursorCliFolder]=useState('');
 async function chooseCliFolder(){
  if(doing.current)return '';
  doing.current=true;setPending(true);setError('');
  try{return String((await call('choose_cli_project_folder'))?.path||'');}
  catch(error){setError(String(error));return '';}
  finally{doing.current=false;setPending(false);}
 }
 function addCodexProject(cwd:string){
  const name=cwd.split(/[/\\]/).filter(Boolean).at(-1)||'Проект';
  const alias=('Codex-'+name).replace(/[^A-Za-z0-9_.-]/g,'-').slice(0,54);
  let candidate=alias,index=2;
  while(agents.some((agent:any)=>agent.alias===candidate))candidate=alias+'-'+index++;
  setRegAlias(candidate);setRegRepo(cwd);setRegExecutor('codex');setRegChatKey('');
  setRebindAlias('');setAdding(true);setPage('agents');
 }
 const cursorCliOk=!!(
  (cursorCliAgent&&(cursorCliAgent.availability==='available'||cursorCliAgent.status==='available'||cursorCliAgent.busy===true))
  ||(cliSessions?.available===true&&cliSessions?.selected_session_id)
 );
 const cursorCliState=cursorCliOk?'онлайн'
  :(cliSessions&&!cliSessions.selected_session_id?'нет сессии':'недоступен');
 const cursorCliDetail=String(
  cursorCliAgent?.detail
  ||cliSessions?.unavailable_reason
  ||(cliSessions?.selected_session_id?`CLI ${String(cliSessions.selected_session_id).slice(0,8)}`:'')
  ||cursorCliState
 );
 // Desktop CDP / IDE catalog — connections + diagnostics only.
 const cursorOk=data?.automatic_cursor?.reason==='same_chat'||data?.automatic_cursor?.available===true;
 const inboxIssue=data?.extension?.last_issue;
 const inboxBlockers:Array<{id:number;target?:string;at_ms?:number|null;reason?:string}>=
  Array.isArray(data?.extension?.blockers)?data.extension.blockers:[];
 const desktopCdpRaw=String(data?.automatic_cursor?.status||data?.automatic_cursor?.detail||data?.cursor_recovery?.message||'не проверен');
 const desktopCdpState=cursorOk?'доступен':desktopCdpRaw.replace(/^Cursor\s+/i,'').trim()||'недоступен';
 const desktopCdpDetail=String(data?.cursor_recovery?.message||data?.automatic_cursor?.detail||data?.automatic_cursor?.pin||desktopCdpRaw);
 const size=data?.mini_size||[450,560];
 const gripOnLeft=data?.mini_side==='right';
 const lastItem=(history?.items&&history.items[0])||null;
 const lastTitle=lastItem?historyTitle(lastItem):'—';
 const lastDelivered=gptDeliveryKey(lastItem)==='sent';
 const activityWho=(agentBusy?.alias||data?.automatic_cursor?.title||'CURSOR').toString().toUpperCase();
 const activityWhere='BRIDGE';
 const homeLanes=buildHomeLanes(agents,taskActivity,nowMs);

 async function confirmManualReturn(taskId:string){
  try{
   await call('confirm_manual_gpt_return',taskId,true);
   const result=await call('list_multi_agent_history','',30);
   setHistory(result);setConfirmManual('');
  }catch(e){setError(String(e));}
 }
 async function openHistory(alias=''){
  try{
   const result=await call('list_multi_agent_history',alias,30);
   setHistory(result);setMenuFor('');setExpanded('');setConfirmInbox('');setPage('history');
  }catch(e){setError(String(e));}
 }
 async function openLogs(){
  void refreshCapture();
  try{
   const result=await call('list_multi_agent_history','',20);
   setHistory(result);setPage('logs');
  }catch(e){setError(String(e));setPage('logs');}
 }
 async function refreshCapture(){
  try{
   const report=await call('get_capture_route','');
   setCaptureEvents(report?.events||[]);
   if(report?.error||report?.errors?.length)
    setFeedback('Диагностика захвата недоступна · '+(report.error||report.errors.join(', ')));
  }catch(e){setFeedback(String(e));}
 }
 async function copyCaptureRoute(selector:string){
  try{
   const report=await call('get_capture_route',selector.trim());
   if(report?.error) {setFeedback('Маршрут недоступен · '+report.error);return;}
   if(!report?.events?.length&&!report?.inbox?.length&&!report?.returns?.length&&!Object.keys(report?.tasks||{}).length){
    setFeedback(report?.errors?.length?'Маршрут недоступен · '+report.errors.join(', '):'Событий по этому ID нет');
    return;
   }
   await copyToClipboard(JSON.stringify(report,null,2));
   setFeedback('Маршрут команды скопирован');
  }catch(e){setFeedback(String(e));}
 }
 async function copyLogs(){
  try{
   const build=document.querySelector<HTMLScriptElement>('script[src*="assets/"]')?.src.split('/').pop()||'';
   const report=await call('copy_auto_transfer_diagnostics',build);
   await copyToClipboard(report.text);setFeedback('Логи скопированы');
  }catch(e){setFeedback(String(e));}
 }
 async function checkNotification(){
  if(testingNotification)return;
  setTestingNotification(true);setNotificationCheck('');
  try{
   const result=await call('test_notification');
   setNotificationCheck(result?.message||'Windows не подтвердила тестовое уведомление.');
  }catch(e){setNotificationCheck(String(e));}
  finally{setTestingNotification(false);}
 }
 function registerAgent(){
  if(regExecutor==='cursor_cli'){
   void act('register_cursor_cli_agent',regAlias.trim(),regRepo.trim(),regCursorModel.trim(),regCursorMode).then(ok=>{
    if(ok){setAdding(false);setRebindAlias('');setRegChatKey('');}
   });
   return;
  }
  if(regExecutor==='codex'){
   void act('register_codex_agent',regAlias.trim(),regRepo.trim(),regAlias.trim(),regAlias.trim()).then(ok=>{
    if(ok){setAdding(false);setRebindAlias('');setRegChatKey('');}
   });
   return;
  }
  const row=cursorOptions.rows.find(r=>r.key===regChatKey)||{pin:regChatKey.split(':').slice(2).join(':')};
  const pin=String((row as any).pin||'');
  if(!pin){setError('Нужен существующий Cursor-чат');return;}
  void act('register_multi_agent',regAlias.trim(),pin,regRepo.trim(),regAlias.trim(),regAlias.trim()).then(ok=>{
   if(ok){setAdding(false);setRebindAlias('');setRegChatKey('');}
  });
 }
 function beginResize(e:React.PointerEvent){
  e.preventDefault();e.stopPropagation();
  (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
  resizeRef.current={x:e.screenX,y:e.screenY,w:window.innerWidth,h:window.innerHeight,direction:gripOnLeft?-1:1};
 }
 function endResize(e:React.PointerEvent){
  const start=resizeRef.current;
  resizeRef.current=null;
  if(e.type!=='pointerup'||!start)return;
  const dx=(e.screenX-start.x)*start.direction,dy=e.screenY-start.y;
  if(dx||dy)changeGeometry('resize_transfer_window',
   dx?Math.round(start.w+dx):size[0],dy?Math.round(start.h+dy):size[1]);
 }
 function goHome(){setPage('home');setAdding(false);setMenuFor('');}
 function stopProp(e:React.SyntheticEvent){e.stopPropagation();}
 async function copyText(label:string,text:string){
  try{await copyToClipboard(text||'');setFeedback(label);}catch(e){setFeedback(String(e));}
 }

 if(!fitsPanel)return <button className={'top-edge-tab edge-'+(data?.mini_side||'top')} aria-label="Развернуть пульт" onClick={()=>void act('collapse_transfer_window',false)}>Bridge</button>;

 const innerTitle=page==='tasks'?'Задачи'
  :page==='history'?'История'
  :page==='agents'?'Агенты'
  :page==='logs'?'Логи'
  :page==='chats'?'Чаты'
  :page==='context'?'Контекст'
  :page==='settings'?'Настройки'
  :page==='settings-connections'?'Подключения'
  :page==='settings-automation'?'Автоматизация'
  :page==='settings-appearance'?'Внешний вид'
  :page==='settings-context'?'Контекст'
  :page==='settings-diagnostics'?'Диагностика'
  :'Bridge';

 return <main className={'transfer-mini mini-astra page-'+page+(isolatedChats?' is-isolated':'')+(active?' is-busy':'')+(hiddenDoc?' is-hidden':'')}
  aria-label="Мини-окно автопередачи">

  <header className="mini-top" onPointerDown={e=>{
   if(e.button===0 && !(e.target as Element).closest('button'))
    void call('begin_transfer_drag').catch(err=>setError(String(err)));
  }}>
   {page==='home'
    ?<div className="mini-brand" title="Перетащите пульт — закрепится к краю"><BridgeMark/><span>Bridge</span></div>
    :<div className="mini-brand mini-page-title">
      <button type="button" className="mini-back" aria-label="Назад" onPointerDown={stopProp}
       onClick={e=>{stopProp(e);if(page.startsWith('settings-')&&page!=='settings')setPage('settings');else goHome();}}>←</button>
      <span className="mini-crumb">Пульт</span>
     </div>}
   {page==='home'
    ?<>
      <button type="button" className="mini-icon mini-context-link" onPointerDown={stopProp}
       onClick={()=>setPage('context')}>Контекст</button>
      <button type="button" className="mini-icon" aria-label="Настройки" disabled={pending}
       onPointerDown={stopProp} onClick={e=>{stopProp(e);setPage('settings');}}>⚙</button>
     </>
    :<strong className="mini-page-heading">{innerTitle}</strong>}
   {page==='history'&&<button type="button" className="mini-icon" aria-label="Обновить историю" disabled={pending}
    onPointerDown={stopProp} onClick={e=>{stopProp(e);void openHistory(history?.alias||'');}}>↻</button>}
   {page==='agents'&&<button type="button" className="mini-icon" aria-label="Добавить агента" disabled={pending}
    onPointerDown={stopProp} onClick={e=>{stopProp(e);setAdding(true);setRebindAlias('');}}>＋</button>}
  </header>
  {(hardError||feedback||(page==='home'&&(inboxIssue||inboxBlockers.length>0)))&&<div className="mini-notices" onPointerDown={stopProp}>
   {page==='home'&&inboxBlockers.length>0&&inboxBlockers.slice(0,3).map(blocker=>
    <p role="status" key={'blocker:'+blocker.id}>
     Команда №{blocker.id}{blocker.target?' для '+blocker.target:''} имеет неподтверждённый результат выполнения
     {blocker.at_ms?` · ${new Date(Number(blocker.at_ms)).toLocaleTimeString()}`:''}. Откройте историю и проверьте запись. Автоматический повтор не выполняется.
     {inboxBlockers.length>1?` Блокируют записей: ${inboxBlockers.length}.`:''}
    </p>)}
   {page==='home'&&inboxBlockers.length===0&&inboxIssue&&<p role="status">Команда №{inboxIssue.id} · {INBOX_ISSUE_LABEL[inboxIssue.reason]||`не выполнена (${inboxIssue.reason})`}</p>}
   {hardError&&<p role="alert">{hardError}</p>}
   {feedback&&<p role="status">{feedback}</p>}
   <PendingAction action={pendingAction}/>
  </div>}

  {page==='context'&&<div className="mini-page mini-context-page" onPointerDown={stopProp}>
   <ProjectContext compact call={call}/>
  </div>}
  {page==='chats'&&isolatedChats&&<div className="mini-page mini-chats-page" onPointerDown={stopProp}>
   {gptChannels.length===0
    ?<p className="mini-empty">Подключённых бесед пока нет. Откройте чат в Chrome и нажмите «Подключить этот чат» в расширении.</p>
    :<ul className="mini-chat-list" aria-label="Подключённые беседы">
      {gptChannels.map((channel:any)=>{
       const selected=channel.binding_id===selectedChannel?.binding_id;
       const pinLabel=channelShortPin(channel);
       const label=channelDisplayName(channel);
       return <li key={channel.binding_id} className="mini-chat-item">
        <div className="mini-chat-line">
        <button type="button" className={'mini-chat-row'+(selected?' is-selected':'')}
         aria-pressed={selected} disabled={pending}
         onClick={()=>void act('select_gpt_channel_view',channel.binding_id).then(ok=>{if(ok)goHome();})}>
         <span className="mini-chat-avatar" aria-hidden>{label.slice(0,1).toUpperCase()}</span>
         <span className="mini-chat-copy">
          <b>{label}</b>
          <small>{channelConnectLabel(channel)} · {channelExecLabel(channel)}</small>
         </span>
         <span className="mini-chat-flags">
          <small>Автоотправка {channel.auto_send==='on'?'вкл':'выкл'}</small>
          <small>Автовозврат {channel.auto_return==='on'?'вкл':'выкл'}</small>
         </span>
        </button>
        <button type="button" className="mini-icon" aria-label={'Меню '+pinLabel} disabled={pending}
         onClick={()=>{setChatMenu(chatMenu===channel.binding_id?'':channel.binding_id);setChatRename('');setChatDisconnect('');}}>⋮</button>
        </div>
        {chatMenu===channel.binding_id&&<div className="mini-menu mini-chat-menu" role="menu">
         <button type="button" role="menuitem" disabled={pending} onClick={()=>{
          setChatRename(channel.binding_id);setChatRenameValue(channelDisplayName(channel));setChatMenu('');setChatDisconnect('');
         }}>Переименовать</button>
         <button type="button" role="menuitem" disabled={pending} onClick={()=>{
          setChatDisconnect(channel.binding_id);setChatMenu('');setChatRename('');
         }}>Отключить</button>
        </div>}
        {chatRename===channel.binding_id&&<div className="mini-chat-edit">
         <input aria-label={'Имя беседы '+pinLabel} maxLength={40} value={chatRenameValue} disabled={pending}
          onChange={e=>setChatRenameValue(e.target.value)}/>
         <button type="button" disabled={pending||!chatRenameValue.trim()}
          onClick={()=>void act('rename_gpt_channel',channel.binding_id,chatRenameValue.trim()).then(ok=>{if(ok){setChatRename('');setChatRenameValue('');}})}>Сохранить имя</button>
        </div>}
        {chatDisconnect===channel.binding_id&&<div className="mini-chat-edit">
         <small>Отключить {label}? История останется, результаты не уйдут в другой чат.</small>
         <button type="button" disabled={pending}
          onClick={()=>void act('disconnect_gpt_channel',channel.binding_id).then(ok=>{if(ok)setChatDisconnect('');})}>Подтвердить отключение</button>
         <button type="button" disabled={pending} onClick={()=>setChatDisconnect('')}>Отмена</button>
        </div>}
       </li>;
      })}
     </ul>}
   <p className="muted mini-chat-note">Выбор меняет только отображение. Остальные беседы продолжают работать.</p>
  </div>}
  {page==='home'&&<><div className="mini-page mini-page-home" onPointerDown={stopProp}>
   {isolatedChats&&<button type="button" className={'mini-chat-switch'+(selectedChannel?' is-selected':'')}
    aria-label={'Текущая беседа '+(selectedChannel?channelShortPin(selectedChannel):'нет')}
    disabled={pending} onClick={()=>setPage('chats')}>
    <span className="mini-chat-avatar" aria-hidden>{selectedChannel?channelDisplayName(selectedChannel).slice(0,1).toUpperCase():'·'}</span>
    <span className="mini-chat-copy">
     <b>{selectedChannel?channelDisplayName(selectedChannel):'Нет беседы'}</b>
     <small>{selectedChannel?channelConnectLabel(selectedChannel)+' · '+channelExecLabel(selectedChannel):'Подключите чат в расширении'}</small>
    </span>
    <span className="mini-chevron" aria-hidden>▾</span>
   </button>}
   <section className={'mini-activity'+(active?' is-run':'')} aria-label="Текущая работа">
    {homeLanes.length>0
     ?<>
      <div className="mini-activity-body mini-activity-body-lanes">
       <ul className="mini-home-lanes" aria-label="Активные исполнители">
        {homeLanes.map(lane=><li key={lane.alias} className="mini-home-lane">
         <div className="mini-home-lane-top">
          <b className="mini-clamp" title={lane.taskTitle||lane.project}>{lane.project}</b>
          {lane.running>0&&<small className="mini-home-count">{lane.running} {lane.running===1?'операция':
           [2,3,4].includes(lane.running%10)&&![12,13,14].includes(lane.running%100)?'операции':'операций'}</small>}
          {lane.elapsed&&<span className="mini-activity-time" aria-label="Время выполнения">{lane.elapsed}</span>}
         </div>
         <small className="mini-clamp" title={lane.actionTitle||undefined}>{lane.action}</small>
        </li>)}
       </ul>
       <DotMatrix active={!hiddenDoc}/>
      </div>
      <div className="mini-activity-foot">
       <span>Выполняется</span>
       <span className="mini-activity-bar" aria-hidden/>
      </div>
     </>
     :<>
      <div className="mini-activity-top">
       <span className="mini-activity-meta">{activityWho} / {activityWhere}</span>
       {active&&<span className="mini-activity-time">{formatElapsed(elapsedMs)}</span>}
      </div>
      <div className="mini-activity-body">
       <div className="mini-activity-copy">
        <b>{workHeadline(data,active)}</b>
        <small>{workSubline(data,active)}</small>
       </div>
       <DotMatrix active={active&&!hiddenDoc}/>
      </div>
      <div className="mini-activity-foot">
       <span>{active?'Выполняется':'Ожидание'}</span>
       {active&&<span className="mini-activity-bar" aria-hidden/>}
      </div>
     </>}
   </section>

   <div className="mini-status-row mini-status-row-single" aria-label="Подключение">
    <span className={'mini-chip '+(gptOk?'ok':'warn')} title={data?.extension?.pin||''}><i/>GPT {gptOk?'онлайн':'нет'}</span>
    <span className={'mini-chip '+(cursorCliOk?'ok':'warn')} title={cursorCliDetail}><i/>CLI {cursorCliState}</span>
    <span className={'mini-chip '+(codexOk?'ok':'warn')}><i/>Codex {codexOk?'онлайн':'нет'}</span>
   </div>
   <p className="muted mini-home-target">Без target → {defaultAlias?(defaultAgent?.title||defaultAlias+' · не найден'):'Cursor'}</p>

   <RateLimits
    codex={data?.codex_rate_limits}
    cursor={data?.cursor_rate_limits}
    pending={pending||!data}
    onRefresh={()=>{void (async()=>{
     await act('refresh_codex_rate_limits');
     await act('refresh_cursor_rate_limits');
    })();}}
   />

   <div className="mini-toggle-card" aria-label="Режимы">
    <button type="button" className={'mini-switch-row '+(sendOn?'on':'')} aria-pressed={sendOn} disabled={pending||(isolatedChats&&!selectedBinding)}
     onClick={toggleSend}>
     <span>Автоотправка</span>
     <span className="mini-switch-track" aria-hidden><i/></span>
    </button>
    <button type="button" className={'mini-switch-row '+(returnOn?'on':'')} aria-pressed={returnOn} disabled={pending||(isolatedChats&&!selectedBinding)}
     title={data?.gpt_return?.detail||''}
     onClick={toggleReturn}>
     <span>Автовозврат</span>
     <span className="mini-switch-track" aria-hidden><i/></span>
    </button>
   </div>

   {returnIssue&&(returnOn||data?.gpt_return?.pending>0)&&
    <p className="muted" role="status">Автовозврат недоступен — {returnIssue}. Результаты остаются в очереди.</p>}
   <section className="mini-last" aria-label="Последняя задача">
    <span className="mini-last-label">Последняя задача</span>
    <b className="mini-clamp">{lastTitle}</b>
    <small className={lastDelivered?'ok':''}>
     {lastDelivered?'✓ ':''}{deliveryLabel(lastItem)}
    </small>
   </section>

   <section className="mini-load" aria-label="Нагрузка диспетчера">
    <span>{loadCounts.active} активн.</span>
    <span>{loadCounts.pending} в очереди</span>
   </section>

   </div>
   <nav className="mini-nav mini-nav-4 mini-home-nav" aria-label="Разделы" onPointerDown={stopProp}>
    <button type="button" disabled={pending} onClick={()=>setPage('tasks')}><span className="mini-nav-ico" aria-hidden>□</span>Задачи</button>
    <button type="button" disabled={pending} onClick={()=>void openHistory('')}><span className="mini-nav-ico" aria-hidden>◷</span>История</button>
    <button type="button" disabled={pending} onClick={()=>setPage('agents')}><span className="mini-nav-ico" aria-hidden>⌘</span>Агенты</button>
    <button type="button" disabled={pending} onClick={()=>void openLogs()}><span className="mini-nav-ico" aria-hidden>&gt;_</span>Логи</button>
   </nav>
  </>}

  {page==='tasks'&&(()=>{
   const {active:busyAgents,idle:idleAgents}=partitionTaskAgents(agents);
   const renderAgentCard=(agent:any)=>{
    const started=Number(agent.current_started_at_ms||0);
    const elapsed=agent.busy&&started>0?formatElapsed(nowMs-started):'';
    const queue=Array.isArray(agent.queue)?agent.queue:[];
    const open=activityOpen===agent.alias;
    const currentTask=String(agent.current_task_id||'');
    const snapshot=taskActivity[agent.alias]?.queriedTaskId===currentTask?taskActivity[agent.alias]:undefined;
    const historyRows=(activityHistory[agent.alias]||[]).filter(row=>!row.alias||row.alias===agent.alias);
    const latestExecution=Object.entries(snapshot?.executions||{}).sort((a,b)=>(b[1].at_ms||0)-(a[1].at_ms||0))[0];
    const currentHistory=historyRows[0];
    const lastRow=snapshot?.items?.at(-1);
    const taskId=currentTask||((latestExecution?.[1].at_ms||0)>(Number(currentHistory?.stored_at)||0)*1000
     ?latestExecution[0]:String(currentHistory?.task_id||lastRow?.task_id||''));
    const saved=historyRows.find(row=>row.task_id===taskId);
    const executionKeyForTask=snapshot?.executions?.[taskId]?.status||executionKey(saved);
    const execution=executionKeyForTask==='stopped'?'Остановлено':
     ['unconfirmed','uncertain'].includes(executionKeyForTask)?'Исход не подтверждён':
     EXEC_LABEL[executionKeyForTask]||(executionKeyForTask==='submitted'?'Передано исполнителю':
      currentTask&&(agent.busy||agent.status==='busy')?'Выполняется':'');
    const delivery=saved?.gpt_return_status==='uncertain'?'Доставка не подтверждена':deliveryStatus(saved);
    const currentTitle=agent.current_title_full||agent.current_title||'Выполняется';
    return <li className="mini-card mini-task-card" key={agent.alias}>
     <div className="mini-card-top">
      <b>{agent.title||agent.alias}</b>
      <small className={'mini-dot '+statusClass(agent.status|| (agent.busy?'busy':'available'))}>
       {agent.busy?'занят':STATUS_LABEL[agent.status]||agent.status||'—'}
      </small>
     </div>
     <div className="mini-kv"><span>Исполнитель</span><b>{agent.executor||'—'}</b></div>
     <div className="mini-kv"><span>Сейчас</span>
       <b title={agent.busy?currentTitle:undefined}>{agent.busy?(agent.current_title||currentTitle):'—'}</b>
     </div>
     {elapsed&&<div className="mini-kv"><span>Время</span><b>{elapsed}</b></div>}
    <div className="mini-actions">
      <button type="button" disabled={pending||!(agent.busy||agent.status==='busy')}
       aria-label={'Остановить '+agent.alias}
       onClick={()=>void act('stop_multi_agent',agent.alias)}>Остановить {agent.alias}</button>
      {/* B-FINAL.1: copy the event log for this task, including while it is running. */}
      <button type="button" disabled={pending}
       aria-label={'Скопировать ход событий '+agent.alias}
       title="Скопировать хронологию, время, статусы, ошибки и последнее событие"
       onClick={()=>{
        const report=buildCopyReport({
         taskId, alias:agent.alias, title:agent.current_title_full||agent.current_title||agent.title||'',
         execution, delivery, snapshot,
         startedAtMs:started,
         nowMs,
         processState:agent.busy?'занят':(agent.status?STATUS_LABEL[agent.status]||agent.status:''),
        });
        void copyText('Ход событий скопирован',report);
       }}>Скопировать ход событий</button>
    </div>
     <div className="mini-queue" aria-label={'Очередь '+agent.alias}>
      <span className="mini-section-label">Очередь</span>
      {queue.length===0
       ?<p className="mini-empty">Пусто</p>
       :queue.map((item:any)=><div className="mini-queue-row" key={item.task_id}>
        <b className="mini-clamp" title={item.title_full||item.title||item.task_id}>{item.title||item.task_id}</b>
        <button type="button" disabled={pending} aria-label={'Отменить '+String(item.title||item.task_id)}
         onClick={()=>void act('cancel_multi_agent_task',item.task_id)}>Отменить</button>
       </div>)}
     </div>
     <details className="mini-activity-fold" open={open}
      onToggle={e=>{
        if(e.target!==e.currentTarget)return;
       const next=(e.target as HTMLDetailsElement).open;
       setActivityOpen(current=>next?agent.alias:(current===agent.alias?'':current));
      }}>
      <summary>Активность</summary>
       {open&&(snapshot
        ?<TaskActivityTimeline key={taskId} snapshot={snapshot} taskId={taskId} execution={execution} delivery={delivery}/>
        :<p className="mini-empty">Загрузка…</p>)}
     </details>
    </li>;
   };
   return <div className="mini-page mini-tasks-page" onPointerDown={stopProp}>
    <label className="mini-parallel">
     <span>Параллелизм</span>
     <select aria-label="Параллелизм" disabled={pending} value={String(maxParallel)}
      onChange={e=>void act('set_max_parallel',Number(e.target.value))}>
      {[1,2,3,4].map(n=><option key={n} value={n}>{n}</option>)}
     </select>
    </label>
    <p className="muted">{loadCounts.active} активн. · {loadCounts.pending} в очереди · лимит {maxParallel}</p>
    {!agents.length&&<p className="mini-empty">Нет исполнителей. Добавьте их в «Агенты».</p>}
    {!!busyAgents.length&&<ul className="mini-task-cards" aria-label="Активные исполнители">
     {busyAgents.map(renderAgentCard)}
    </ul>}
    {!!idleAgents.length&&<details className="mini-idle-fold">
     <summary>Свободные · {idleAgents.length}</summary>
     <ul className="mini-task-cards mini-task-cards-idle" aria-label="Свободные исполнители">
      {idleAgents.map(renderAgentCard)}
     </ul>
    </details>}
   </div>;
  })()}

  {page==='history'&&<div className="mini-page mini-history-page" onPointerDown={stopProp} onClick={stopProp}>
   {(history?.inbox_uncertain||[]).map((entry:any)=><section className="mini-card" key={entry.response_id}>
    <strong>Входящая команда №{entry.id} ждёт решения</strong>
    <p>{entry.reason}</p>
    {confirmInbox===entry.response_id
     ?<div>
       <p>Закрыть запись и сохранить частичный результат?</p>
       <div className="mini-actions">
        <button type="button" className="primary" disabled={pending||active} onClick={()=>void
         act('close_uncertain_inbox_event',entry.id,entry.response_id).then(ok=>{
          if(ok)void openHistory(history?.alias||'');
         })}>Подтвердить закрытие</button>
        <button type="button" disabled={pending} onClick={()=>setConfirmInbox('')}>Отмена</button>
       </div>
      </div>
     :<button type="button" disabled={pending||active} onClick={()=>setConfirmInbox(entry.response_id)}>Закрыть без повтора</button>}
   </section>)}
   <p className="mini-section-label">Сегодня</p>
   {(history?.items||[]).length===0&&<p className="mini-empty">Записей нет</p>}
   <ul className="mini-history-list" aria-label="История задач">
    {(history?.items||[]).map((item:any)=>{
     const id=String(item.task_id||'');
     const open=expanded===id;
     const request=String(item.request_text||'');
     const answer=String(item.text||'');
     const del=deliveryStatus(item);
     return <li key={id||historyTitle(item)} className={'mini-history-card'+(open?' open':'')}>
      <button type="button" className="mini-history-head" aria-expanded={open}
       onPointerDown={stopProp}
       onClick={e=>{stopProp(e);setExpanded(open?'':id);}}>
       <span className="mini-history-meta">
        <small>{formatTime(item.stored_at)} · {item.alias||'Cursor'}{item.model&&item.model!=='unknown'?` · ${item.model}`:''}</small>
        <b>{historyTitle(item)}</b>
        <small className={'mini-dot '+statusClass(['error','refused','budget_exhausted'].includes(item.status)?'error':item.status==='busy'?'busy':'available')}>{execStatus(item)}{del?' · '+del:''}</small>
       </span>
       <span className="mini-chevron" aria-hidden>{open?'▴':'›'}</span>
      </button>
      {open&&<div className="mini-history-body" onPointerDown={stopProp} onClick={stopProp}>
       <div className="mini-block">
        <strong>Задание GPT</strong>
        <pre>{request||'—'}</pre>
        <button type="button" disabled={!request} onClick={()=>void copyText('Задание скопировано',request)}>Копировать задание</button>
       </div>
       <div className="mini-block">
        <strong>{executionKey(item)==='budget_exhausted'?'Частичный ответ':'Ответ'} {item.alias||'исполнителя'}</strong>
        <pre>{answer||'—'}</pre>
        <button type="button" disabled={!answer} onClick={()=>void copyText('Ответ скопирован',answer)}>Копировать ответ</button>
       </div>
       <button type="button" className="primary" onClick={()=>void copyText('Запись скопирована',
        ['# '+historyTitle(item),formatTime(item.stored_at),item.alias||'',item.model||'',execStatus(item),del,'','## Задание',request||'—','','## Ответ',answer||'—'].join('\n'))}>Копировать всё</button>
       <details className="mini-tech">
        <summary>Технические детали</summary>
        <button type="button" onClick={()=>void copyText('Технические детали скопированы',technicalHistory(item))}>Копировать технические детали</button>
        <p><code>task_id</code> {id||'—'}</p>
        <p><code>chat_id</code> {String(item.chat_id||'—')}</p>
        <p><code>project_id</code> {String(item.project_id||'—')}</p>
        <p><code>execution_status</code> {executionKey(item)||'—'}</p>
        {item.detail&&item.detail!=='gpt_return_queued'&&<p><code>detail</code> {String(item.detail)}</p>}
        {item.gpt_return_status&&<p><code>gpt_return_status</code> {String(item.gpt_return_status)}</p>}
        {item.gpt_return_detail&&<p><code>gpt_return_detail</code> {String(item.gpt_return_detail)}</p>}
        {item.acp_diagnostics&&<pre>{JSON.stringify(item.acp_diagnostics,null,2)}</pre>}
       </details>
       {del&&<p>{del}</p>}
       {typeof item.gpt_return_wait_s==='number'&&<p>В очереди: {item.gpt_return_wait_s} с</p>}
       {item.gpt_return_queue_position&&<p>Позиция: {item.gpt_return_queue_position} из {item.gpt_return_queue_size}</p>}
       {item.gpt_return_blocked_by&&<p>Ожидает предыдущий результат: {String(item.gpt_return_blocked_by)}</p>}
       {item.gpt_return_frame_bytes&&<p>Размер кадра: {item.gpt_return_frame_bytes} байт</p>}
       {item.gpt_return_last_attempt?.reason&&<p>Последняя попытка: {String(item.gpt_return_last_attempt.reason)}</p>}
       {canConfirmManualReturn(item)&&(confirmManual===id
        ?<div className="mini-block">
          <p>Результат уже перенесён в ChatGPT вручную? Автоматическая доставка будет запрещена, текст останется в истории.</p>
          <button type="button" disabled={pending} onClick={()=>void confirmManualReturn(id)}>Подтвердить ручной перенос</button>
          <button type="button" onClick={()=>setConfirmManual('')}>Отмена</button>
         </div>
        :<button type="button" disabled={pending} onClick={()=>setConfirmManual(id)}>Отметить перенесённым вручную</button>)}
      </div>}
     </li>;
    })}
   </ul>
  </div>}

  {page==='logs'&&<div className="mini-page mini-logs-page" onPointerDown={stopProp}>
   <p className="mini-section-label">События · Bridge</p>
   <button type="button" className="primary mini-wide" disabled={pending} onClick={()=>void copyLogs()}>Скопировать технические логи</button>
   <section className="mini-add-form" aria-label="Маршрут команды">
    <label>Маршрут команды
     <input value={captureSelector} onChange={event=>setCaptureSelector(event.target.value)}
      placeholder="ID ответа, ID задачи или #номер inbox" />
    </label>
    <button type="button" disabled={!captureSelector.trim()} onClick={()=>void copyCaptureRoute(captureSelector)}>
     Скопировать маршрут
    </button>
    <button type="button" onClick={()=>void refreshCapture()}>Обновить события захвата</button>
   </section>
   <ul className="mini-log-timeline" aria-label="Захват команд">
    {Array.from(new Map(captureEvents.slice().reverse().map(event=>[
     event.inbox_id?'#'+event.inbox_id:event.response_id||(event.document_id?'doc:'+event.document_id:''),
     event
    ])).entries()).reverse().slice(0,12).map(([selector,event])=>
     <li key={selector||'unidentified'}>
      <div>
       <small>{new Date(event.at_ms).toLocaleTimeString()}</small>
       <b>{event.reason}{event.cause?' · '+event.cause:''}</b>
       {selector&&<button type="button" onClick={()=>void copyCaptureRoute(selector)}
        aria-label={'Скопировать маршрут '+selector}>{selector.startsWith('doc:')?'Документ':selector}</button>}
      </div>
     </li>)}
   </ul>
   <ul className="mini-log-timeline" aria-label="Лента событий">
    {(history?.items||[]).length===0&&<li className="mini-empty">Пока пусто — события появятся после задач</li>}
    {(history?.items||[]).slice(0,12).map((item:any,idx:number)=>
     <li key={String(item.task_id||idx)} className={idx===0?'is-now':''}>
      <span className="mini-log-dot" aria-hidden/>
      <div>
       <small>{formatTime(item.stored_at)||'—'}</small>
       <b>{execStatus(item)}</b>
       <small>{item.alias||'Cursor'} · {historyTitle(item)}</small>
      </div>
     </li>)}
   </ul>
  </div>}

  {page==='agents'&&<div className="mini-page mini-agents-page" onPointerDown={stopProp}>
   <section className="mini-add-form mini-manual-form" aria-label="Ручная отправка">
    <label>Исполнитель
     <select value={manualAgent?manualAlias:''} disabled={pending}
      onChange={e=>{setManualAlias(e.target.value);setCursorMode('');}}>
      <option value="">Выберите исполнителя</option>
      {agents.map((a:any)=><option key={a.alias} value={a.alias}>{a.alias}</option>)}
     </select>
    </label>
    {manualAgent?.executor==='cursor_cli'&&<label>Режим CursorCLI
     <select value={cursorMode||manualAgent.cursor_mode||'agent'} disabled={pending} onChange={e=>setCursorMode(e.target.value)}>
      <option value="ask">Ask · чтение</option>
      <option value="agent">Agent · {manualAgent.cursor_acp?'ACP-сессия агента':'выбранная сессия'}</option>
      {(!manualAgent.cursor_acp||!manualAgent.acp_session_id)&&<option value="agent_new">Agent · создать отдельную ACP-сессию</option>}
     </select>
    </label>}
    <label>Задание
     <textarea rows={3} value={manualTask} disabled={pending} onChange={e=>setManualTask(e.target.value)}/>
    </label>
    <button type="button" className="primary" disabled={pending||!manualAgent||!manualTask.trim()}
     onClick={()=>void act('send_manual_agent_task',manualAlias,manualTask,
       ...(manualAgent?.executor==='cursor_cli'&&cursorMode?[cursorMode]:[])).then(ok=>{
       if(ok){setManualTask('');setCursorMode('');setFeedback('Задание поставлено в очередь');}
     })}>Отправить</button>
   </section>
   <p className="mini-section-label">Исполнители</p>
   <label>Исполнитель по умолчанию
    <select aria-label="Исполнитель по умолчанию" disabled={pending||active} value={defaultAlias}
     onChange={e=>void act('select_default_agent',e.target.value)}>
     <option value="">Cursor · выбранный чат</option>
     {defaultAlias&&!defaultAgent&&<option value={defaultAlias}>{defaultAlias} · не найден</option>}
     {agents.map((a:any)=><option key={a.alias} value={a.alias}>{a.title||a.alias} · {a.executor||'cursor'}</option>)}
    </select>
   </label>
   <p className="muted">Явный target в команде имеет приоритет. При ошибке замены не будет.</p>
   {agents.length===0&&!adding&&<p className="mini-empty">Нет зарегистрированных агентов</p>}
   <ul className="mini-agent-cards">
    {agents.map((agent:any)=>{
     const tasks=Number(agent.queue_length||0)+(agent.busy?1:0);
     const connected=agent.status==='available'||agent.status==='busy'||agent.status==='queued';
     const catalogMode=agent.cursor_acp?'agent':cursorPrefs?.mode;
     const choices=cursorPrefs&&cursorPrefs.alias===agent.alias&&catalogMode?(cursorPrefModels?.[catalogMode]||[]):[];
     const needle=modelQuery?.trim().toLowerCase()||'';
     const matchingModels=choices.filter(id=>!needle||id.toLowerCase().includes(needle)||
      cursorPrefModels?.names?.[id]?.toLowerCase().includes(needle));
     return <li key={agent.alias} className={'mini-card status-'+statusClass(agent.status)}>
      <div className="mini-card-top">
       <b>{agent.title||agent.alias}</b>
       <button type="button" className="mini-icon" aria-label={'Меню '+agent.alias} disabled={pending}
        onClick={()=>setMenuFor(menuFor===agent.alias?'':agent.alias)}>⚙</button>
      </div>
      <div className={'mini-dot '+statusClass(agent.status)}>{agent.busy?'Выполняет задачу':connected?'Подключён':(STATUS_LABEL[agent.status]||agent.status)}</div>
      <div className="mini-kv"><span>Источник</span><b>{String(agent.source||(agent.executor==='codex'?'codex':'desktop-cdp'))}{agent.unavailable_reason?` · ${agent.unavailable_reason}`:''}</b></div>
      <div className="mini-card-project">
       <b className="mini-directory-title" title={agent.repo}>{agent.repo?folderName(agent.repo):'—'}</b>
       {agent.repo&&<small className="mini-directory-path" title={agent.repo}>{agent.repo}</small>}
      </div>
      <div className="mini-kv"><span>{agent.cursor_acp?'ACP-сессия':agent.executor==='codex'?'CLI':'Чат'}</span><b>{
       agent.cursor_acp?(agent.acp_session_id||'Будет создана при первой задаче'):
        agent.executor==='codex'?'Codex · ChatGPT':(agent.chat_title||agent.chat_id||'—')}</b></div>
      <div className="mini-kv"><span>Очередь</span><b>{tasks}</b></div>
      {agent.executor==='cursor_cli'&&<div className="mini-kv"><span>Автозадания</span>
       <b>{agent.cursor_mode==='ask'?'Ask':'Agent'} · {agent.cursor_model||'Auto'}</b>
      </div>}
      {menuFor===agent.alias&&<div className="mini-menu" role="menu">
       {agent.executor==='cursor_cli'&&<button role="menuitem" disabled={pending} onClick={()=>{
        setCursorPrefs({alias:agent.alias,mode:agent.cursor_mode==='ask'?'ask':'agent',model:agent.cursor_model||'auto'});
        setModelQuery(null);setCursorPrefModels(null);setMenuFor('');
        void call('cursor_cli_preference_models').then(setCursorPrefModels).catch(()=>setCursorPrefModels({
         notes:{ask:'Каталог моделей недоступен',agent:'Каталог моделей недоступен'},
        }));
       }}>Настройки автозаданий</button>}
       {agent.executor!=='cursor_cli'&&<button role="menuitem" disabled={pending} onClick={()=>{setRebindAlias(agent.alias);setRegAlias(agent.alias);setRegRepo(agent.repo||'');setRegChatKey('');setRegExecutor(agent.executor==='codex'?'codex':'cursor');setAdding(true);setMenuFor('');}}>Изменить привязку</button>}
       <button role="menuitem" disabled={pending} onClick={()=>void openHistory(agent.alias)}>История</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('stop_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Остановить</button>
       <button role="menuitem" disabled={pending} onClick={()=>void act('unregister_multi_agent',agent.alias).then(()=>setMenuFor(''))}>Удалить</button>
      </div>}
      {cursorPrefs&&cursorPrefs.alias===agent.alias&&<section className="mini-add-form" aria-label="Настройки автозаданий CursorCLI">
       <label>Режим по умолчанию<select value={cursorPrefs.mode} disabled={pending} onChange={e=>{
        const mode=e.target.value as 'ask'|'agent';
        setModelQuery(null);
        setCursorPrefs({...cursorPrefs,mode,model:mode===(agent.cursor_mode||'agent')?agent.cursor_model||'auto':'auto'});
       }}>
        <option value="ask">Ask · чтение</option>
        <option value="agent">Agent · ACP-сессия агента</option>
       </select></label>
       <div onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setModelQuery(null);}}>
       <label>Модель по умолчанию<input value={cursorPrefs.model}
        placeholder="Поиск по названию или ID" disabled={pending}
        onFocus={()=>setModelQuery('')} onKeyDown={e=>{if(e.key==='Escape')setModelQuery(null);}}
        onChange={e=>{setModelQuery(e.target.value);setCursorPrefs({...cursorPrefs,model:e.target.value});}}/></label>
       {modelQuery!==null&&<div className="mini-directory-results mini-model-results" role="group" aria-label="Модели CursorCLI">
        {!cursorPrefModels&&<p className="mini-empty" role="status">Загружаю каталог моделей…</p>}
        {catalogMode&&cursorPrefModels?.notes?.[catalogMode]&&<p className="mini-empty">{cursorPrefModels.notes[catalogMode]}</p>}
        {cursorPrefModels&&choices.length>0&&matchingModels.length===0&&<p className="mini-empty">Модели не найдены</p>}
        <div className="mini-directory-group">
         {matchingModels.map(id=>{
          const name=cursorPrefModels?.names?.[id]||id;
          return <button type="button" key={id} title={id} aria-pressed={id===cursorPrefs.model} disabled={pending}
           onClick={e=>{
            e.currentTarget.closest('.mini-model-results')?.parentElement?.querySelector('input')?.focus();
            setCursorPrefs({...cursorPrefs,model:id});setModelQuery(null);
           }}>
           <b className="mini-directory-title">{name}</b>
           {name!==id&&<small className="mini-directory-path">{id}</small>}
          </button>;
         })}
        </div>
       </div>}
       </div>
       <div className="mini-actions">
        <button type="button" className="primary" disabled={pending||!cursorPrefs.model.trim()}
         onClick={()=>void act('set_cursor_cli_preferences',agent.alias,cursorPrefs.mode,cursorPrefs.model.trim())
          .then(ok=>{if(ok)setCursorPrefs(null);})}>Сохранить</button>
        <button type="button" disabled={pending} onClick={()=>setCursorPrefs(null)}>Отмена</button>
       </div>
      </section>}
     </li>;
    })}
   </ul>
   {!adding&&<button type="button" className="primary mini-wide" disabled={pending}
    onClick={()=>{setAdding(true);setRebindAlias('');setRegExecutor('cursor');setRegCursorMode('agent');setRegCursorModel('auto');}}>+ Добавить исполнителя</button>}
   {adding&&<section className="mini-add-form" aria-label={rebindAlias?'Изменить привязку':'Новый агент'}>
    <div className="mini-agent-head"><strong>{rebindAlias?'Привязка: '+rebindAlias:'+ Исполнитель'}</strong>
     <button type="button" className="mini-icon" onClick={()=>{setAdding(false);setRebindAlias('');}}>×</button></div>
     <p className="muted">{regExecutor==='cursor_cli'?'Для Agent сначала создайте ACP-сессию в ручной отправке.':
      regExecutor==='cursor'?'Cursor IDE использует существующий чат через Desktop CDP (:9226).':'Codex запускается через вход ChatGPT.'}</p>
     {regExecutor==='cursor'&&cursorOptions.rows.filter(r=>r.selectable||r.available||r.saved).length===0&&(
      <p className="muted" role="note">
       {String(data?.cursor_recovery?.message||desktopCdpDetail||'Список чатов Cursor IDE пуст: Desktop CDP недоступен.')}
       {' '}Рабочий путь без CDP — вкладка CursorCLI.
       {data?.cursor_recovery?.action==='offer_start'?' Можно нажать «Восстановить подключения», если Cursor полностью закрыт.':''}
       {data?.cursor_recovery?.action==='offer_restart'?' Закройте Cursor сами (Bridge его не убивает), затем «Восстановить подключения».':''}
      </p>
     )}
     {regExecutor==='cursor'&&data?.cursor_recovery?.action&&(
      <button type="button" disabled={pending} onClick={()=>void act('recover_connections')}>Восстановить подключения</button>
     )}
    <div className="mini-actions">
      <button type="button" aria-pressed={regExecutor==='cursor'} onClick={()=>setRegExecutor('cursor')}>Cursor IDE</button>
      {!rebindAlias&&<button type="button" aria-pressed={regExecutor==='cursor_cli'} onClick={()=>{
       setRegExecutor('cursor_cli');
       void call('cursor_cli_preference_models').then(setCursorPrefModels).catch(()=>{});
      }}>CursorCLI</button>}
     <button type="button" aria-pressed={regExecutor==='codex'} onClick={()=>setRegExecutor('codex')}>Codex</button>
    </div>
    <div className="mini-actions">{PRESETS.map(p=>
     <button key={p.alias} type="button" disabled={pending} onClick={()=>{setRegAlias(p.alias);setRegRepo(p.repo);}}>{p.alias}</button>)}</div>
    <label>Название<input aria-label="Alias агента" value={regAlias} disabled={pending||!!rebindAlias} onChange={e=>setRegAlias(e.target.value)}/></label>
    <label>Путь проекта<input aria-label="Путь репозитория агента" value={regRepo} disabled={pending} onChange={e=>setRegRepo(e.target.value)}/></label>
     {regExecutor==='cursor_cli'&&<>
      <button type="button" disabled={pending} onClick={()=>void chooseCliFolder().then(folder=>{if(folder)setRegRepo(folder);})}>
       Выбрать папку
      </button>
      <label>Режим CursorCLI<select value={regCursorMode} disabled={pending}
       onChange={e=>setRegCursorMode(e.target.value as 'ask'|'agent')}>
       <option value="ask">Ask</option><option value="agent">Agent</option>
      </select></label>
      <label>Модель CursorCLI<input value={regCursorModel} list="new-acp-models" disabled={pending}
       onChange={e=>setRegCursorModel(e.target.value)}/></label>
      <datalist id="new-acp-models">{cursorPrefModels?.agent?.map(id=><option key={id} value={id}/>)}</datalist>
     </>}
    {regExecutor==='cursor'&&<label>Cursor-чат<select aria-label="Cursor-чат для агента" disabled={pending} value={regChatKey} onChange={e=>setRegChatKey(e.target.value)}>
     <option value="">Выберите из списка</option>
     {cursorOptions.rows.filter(r=>r.selectable||r.available||r.saved).map(r=>
      <option key={r.key} value={r.key}>{r.label||r.title}</option>)}
    </select></label>}
     <button type="button" className="primary" disabled={pending||!regAlias.trim()||!regRepo.trim()||
      (regExecutor==='cursor'&&!regChatKey)||(regExecutor==='cursor_cli'&&!regCursorModel.trim())} onClick={registerAgent}>Сохранить</button>
   </section>}
  </div>}

  {page==='settings'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   {([
    ['settings-connections','Подключения','GPT, Codex, Cursor'],
    ['settings-automation','Автоматизация','Сохранение режимов, поведение при запуске'],
    ['settings-appearance','Внешний вид','Размер, автоскрытие'],
    ['settings-context','Контекст','Адресаты Bridge'],
    ['settings-diagnostics','Диагностика','Технические статусы и pin'],
   ] as [Page,string,string][]).map(([id,title,desc])=>
    <button key={id} type="button" className="mini-settings-row" onClick={()=>setPage(id)}>
     <span><b>{title}</b><small className="muted">{desc}</small></span>
     <span className="mini-chevron" aria-hidden>›</span>
    </button>)}
  </div>}

  {page==='settings-connections'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <div className="mini-agent-head"><strong>GPT-чат</strong></div>
   <p className="muted">Сейчас: {(data?.extension?.pin||'—').toString().slice(0,8)}… · {gptOk?'наблюдение ок':'наблюдение неактивно'}</p>
   <p className="muted">Для смены чата откройте его в Chrome и нажмите «Подключить этот чат» в расширении Bridge.</p>
   <div className="mini-agent-head"><strong>Codex</strong><span>{codexOk?'Доступен':'Недоступен'}</span></div>
   {codexAgent&&<p className="muted">CLI · {codexAgent.detail==='chatgpt_login'?'вход через ChatGPT подтверждён':String(codexAgent.detail||'статус уточняется')}</p>}
   <CodexSessionPicker agents={agents.filter((agent:any)=>agent.executor==='codex')} projects={cursorCliProjects} call={call}
    disabled={pending||active} onSelect={(alias,id)=>act('select_codex_session',alias,id)}
    onCreate={alias=>act('create_codex_session',alias)}
    onAddProject={addCodexProject} onChooseFolder={()=>void chooseCliFolder().then(path=>{if(path)addCodexProject(path);})}/>
   <section className="mini-session-picker" aria-label="Подключение CursorCLI">
    <SessionDirectory label="Проекты CursorCLI" projects value={cursorCliFolder?'':cursorCliProjectId}
     entries={cursorCliProjects} onSelect={id=>{setCursorCliProject(id);setCursorCliFolder('');}}/>
    <button type="button" disabled={pending||active} onClick={()=>void chooseCliFolder().then(path=>{if(path)setCursorCliFolder(path);})}>Выбрать папку для CursorCLI</button>
    {cursorCliFolder&&<small>{cursorCliFolder}</small>}
    <button type="button" disabled={pending||active||(!cursorCliProjectId&&!cursorCliFolder)}
     onClick={()=>void (cursorCliFolder?act('create_cursor_cli_session','',cursorCliFolder):
      act('create_cursor_cli_session',cursorCliProjectId)).then(ok=>{if(ok)setCursorCliFolder('');})}>Создать сессию CursorCLI</button>
    {!!cliSessions?.sessions?.length&&<SessionDirectory label="Сессии CursorCLI" value={cliSessions.selected_session_id||''}
     entries={cliSessions.sessions.map((row:any)=>({id:row.session_id,title:row.title||'CLI',cwd:row.cwd||'',
      updated:row.updated_at_ms,disabled:pending||active||row.selectable!==true,status:row.selectable?'':'Недоступна'}))}
     onSelect={id=>void act('select_cursor_cli_session',id)}/>}
    {!!cliSessions?.selected_session_id&&<button type="button" disabled={pending||active}
     onClick={()=>void act('select_cursor_cli_session','')}>Отключить сессию CursorCLI</button>}
   </section>
   <details className="mini-tech"><summary>Диагностика Cursor Desktop CDP</summary>
   <div className="mini-agent-head"><strong>Cursor</strong><span>{cursorOk?'Доступен':'Недоступен'}</span></div>
   <p className="muted">Источник: {String(data?.automatic_cursor?.source||'desktop-cdp')}
    {data?.automatic_cursor?.unavailable_reason?` · ${String(data.automatic_cursor.unavailable_reason)}`:''}
    {data?.automatic_cursor?.checked_at_ms?` · проверен ${new Date(Number(data.automatic_cursor.checked_at_ms)).toLocaleTimeString()}`:''}</p>
   <CursorChatPicker rows={cursorOptions.rows} value={cursorOptions.value} disabled={pending||active}
    onSelect={key=>void act('select_automatic_cursor_chat',key)}/>
   <button type="button" disabled={pending||active} onClick={()=>void (data?.automatic_cursor?.reason==='panel_not_found'?act('select_automatic_cursor_chat',data.automatic_cursor.key):act('list_automatic_cursor_chats'))}>
    {data?.automatic_cursor?.reason==='panel_not_found'?'Открыть выбранный чат':'Обновить чаты Cursor'}
   </button>
    <button type="button" disabled={pending||active||data?.cursor_recovery?.state==='desktop_cdp_unsupported'} onClick={()=>void act('recover_connections').then(ok=>{if(ok)setFeedback('Подключения проверены');})}>Восстановить подключения</button>
    {data?.cursor_recovery?.message&&<p className="muted">{String(data.cursor_recovery.message)}</p>}
   </details>
  </div>}

  {page==='settings-automation'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <section>
    <strong>Параллелизм исполнителей</strong>
    <label className="mini-parallel">
     <span>Максимум одновременно</span>
     <select aria-label="Максимальный параллелизм" disabled={pending} value={String(maxParallel)}
      onChange={e=>void act('set_max_parallel',Number(e.target.value))}>
      {[1,2,3,4].map(n=><option key={n} value={n}>{n}</option>)}
     </select>
    </label>
    <p className="muted">По умолчанию 2. Несколько lane работают параллельно; один worktree остаётся сериализован.</p>
   </section>
   <section>
    <strong>Уведомления Windows</strong>
    <label className="mini-parallel">
     <span>Показывать</span>
     <select aria-label="Режим уведомлений" disabled={pending} value={String(data?.notifications?.mode||'important')}
      onChange={e=>void act('set_notification_mode',String(e.target.value))}>
      <option value="all">Все</option>
      <option value="important">Важные</option>
      <option value="off">Выключены</option>
     </select>
    </label>
    <p className="muted">«Все» — завершение задач, подтверждённая доставка и ошибки. «Важные» — ошибки и неподтверждённые исходы.</p>
    <button type="button" disabled={testingNotification} onClick={()=>void checkNotification()}>Проверить уведомление</button>
    {notificationCheck&&<p role="status">{notificationCheck}</p>}
   </section>
   <section>
    <strong>Лимит выполнения · CursorCLI и ACP</strong>
    <ExecutionBudget label="Бюджет CursorCLI ACP" value={data?.cursor_acp_budget_s??0}
     presets={[300,600,1200,1800,3600]} disabled={pending||!data}
     save={seconds=>void act('set_cursor_acp_budget',seconds)}/>
    <details className="mini-tech"><summary>Модели CursorCLI ACP</summary>
     <button type="button" onClick={()=>void call('cursor_acp_model_catalog').then(setAcpModels).catch(err=>setError(String(err)))}>Показать каталог ACP</button>
     {acpModels&&<div>
      <small>Получен {formatTime(acpModels.observed_at_ms/1000)}</small>
      <pre>{(acpModels.models||[]).map((row:any)=>row.id).join('\n')}</pre>
     </div>}
    </details>
   </section>
   <p className="muted">Включённые режимы запоминаются между обычными запусками. Pin, черновик, STOP и claim/redeem не ослабляются.</p>
   {agents.filter((agent:any)=>agent.executor==='codex').map((agent:any)=><section key={agent.alias}>
    <strong>Лимит выполнения · {agent.alias}</strong>
    <ExecutionBudget label={`Бюджет ${agent.alias}`} value={agent.budget_s??0}
     presets={[600,1200,1800,3600]} disabled={pending}
     save={seconds=>void act('set_codex_budget',agent.alias,seconds)}/>
   </section>)}
   <button type="button" className={'mini-switch-row '+(sendOn?'on':'')} aria-pressed={sendOn} disabled={pending||(isolatedChats&&!selectedBinding)}
    onClick={toggleSend}>
    <span>Автоотправка</span><span className="mini-switch-track" aria-hidden><i/></span>
   </button>
   <button type="button" className={'mini-switch-row '+(returnOn?'on':'')} aria-pressed={returnOn} disabled={pending||(isolatedChats&&!selectedBinding)}
    onClick={toggleReturn}>
    <span>Автовозврат в GPT</span><span className="mini-switch-track" aria-hidden><i/></span>
   </button>
   <button type="button" aria-pressed={copyOn} disabled={pending} onClick={()=>void act('set_answer_auto_copy',!copyOn)}>Буфер ответа: {copyOn?'ВКЛ':'ВЫКЛ'}</button>
  </div>}

  {page==='settings-appearance'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Сохранённый размер: {size[0]}×{size[1]} · край: {data?.mini_placement||'—'}</p>
   <p className="muted">Автоскрытие: курсор ушёл с панели → свернуть к краю. Клики внутри панели скрытие не запускают.</p>
   <button type="button" disabled={pending} onClick={()=>void act('hide_transfer_window')}>Скрыть пульт сейчас</button>
  </div>}

  {page==='settings-context'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <button type="button" disabled={pending} onClick={()=>void (async()=>{try{const r=await call('copy_multi_agent_roster');await copyToClipboard(r.text||'');setFeedback('Адресаты скопированы');}catch(e){setFeedback(String(e));}})()}>Скопировать адресатов</button>
  </div>}

  {page==='settings-diagnostics'&&<div className="mini-page mini-settings-page" onPointerDown={stopProp}>
   <p className="muted">Pin: {(data?.extension?.pin||'—').toString().slice(0,12)}…</p>
   <p className="muted">Recording: {String(!!data?.extension?.recording)} · match: {String(!!data?.extension?.pin_match)}</p>
   {data?.extension?.build_check?.warning&&<p role="status">{String(data.extension.build_check.warning)}</p>}
   {data?.extension?.build_check?.state==='match'&&<p className="muted" title={data.extension.build_check.build}>
    Тестовое расширение {data.extension.build_check.version} подтверждено при подключении
   </p>}
   <p className="muted">gpt_return: {data?.gpt_return?.mode||'—'} · pending {data?.gpt_return?.pending??'—'}</p>
   <p className="muted" title={desktopCdpDetail}>Desktop CDP (:9226): {desktopCdpState}
    {data?.cursor_recovery?.state?` · ${String(data.cursor_recovery.state)}`:''}
    {data?.automatic_cursor?.source?` · ${String(data.automatic_cursor.source)}`:''}</p>
   {!!data?.cursor_recovery?.message&&<p className="muted" role="note">{String(data.cursor_recovery.message)}</p>}
   <p className="muted">CursorCLI: {cursorCliState}{cliSessions?.selected_session_id?` · ${String(cliSessions.selected_session_id).slice(0,12)}…`:''}</p>
   <button type="button" disabled={pending} onClick={()=>void copyLogs()}>Скопировать диагностику</button>
  </div>}

  <div className="mini-stop-stack" onPointerDown={stopProp}>
   {isolatedChats&&selectedChannel&&(channelStopped
    ?<button type="button" className="mini-channel-resume" disabled={pending||!selectedBinding}
      aria-label={'Возобновить чат '+channelShortPin(selectedChannel)}
      onClick={()=>void act('resume_gpt_channel',selectedBinding)}>
      Возобновить · {channelShortPin(selectedChannel)}
     </button>
    :<button type="button" className="mini-channel-stop" disabled={pending||!selectedBinding}
      aria-label={'STOP чата '+channelShortPin(selectedChannel)}
      onClick={()=>void act('stop_gpt_channel',selectedBinding)}>
      <span className="mini-stop-left"><i aria-hidden/><b>STOP чата</b></span>
      <span>{channelShortPin(selectedChannel)}</span>
     </button>)}
   <button type="button" className="mini-stop-bar" disabled={pending}
    aria-label={isolatedChats?'STOP всех':'STOP'}
    onClick={()=>void act('stop_multi_agent','')}>
    <span className="mini-stop-left"><i aria-hidden/><b>{isolatedChats?'STOP всех':'STOP'}</b></span>
    <span>{isolatedChats?'Остановить все':'Остановить'}</span>
   </button>
  </div>

  <div className={'mini-resize'+(gripOnLeft?' mini-resize-left':'')} aria-label="Изменить размер" title="Потяните угол"
   onPointerDown={beginResize} onPointerUp={endResize} onPointerCancel={endResize} onLostPointerCapture={()=>{resizeRef.current=null;}}/>
 </main>;
}
