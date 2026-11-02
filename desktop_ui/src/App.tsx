import {useEffect,useRef,useState} from 'react';
type Reply={ok:boolean;data:any;error?:{message:string}};
declare global {interface Window {pywebview?:{api:Record<string,(...args:any[])=>Promise<Reply>>}}}
export async function rpc(method:string,...args:any[]){
 const api=window.pywebview?.api;if(!api)throw Error('Python bridge недоступен.');
 const r=await api[method](...args);if(!r.ok)throw Error(r.error?.message||'Ошибка');return r.data;
}
const labels:Record<string,string>={draft:'Черновик',complete:'Работа завершена',needs_user:'Нужно решение',stopped:'Остановлено',running:'Выполняется',failed:'Ошибка',done:'Готово',pending:'Не выполнялось',active:'Выполняется',blocked:'Требует внимания'};
const phases:Record<string,string>={coordinator:'Ожидание GPT',review:'GPT проверяет результат',executor:'Cursor выполняет задание',host_tests:'Проверка результата на компьютере',complete:'Работа завершена',stopped:'Остановлено',needs_user:'Нужно решение'};
const FIXTURE_GOAL='Записать ready в result.txt и проверить результат';
function launchIssues(snap:any,selected:any,preview:any){
 const problems:{text:string,action:string}[]=[];
 if(preview&&preview.project!==selected?.path)problems.push({text:'Выбран другой проект. Отмените этот запуск и подготовьте контекст для выбранного проекта.',action:'check'});
 if(snap.backend_ok===false)problems.push({text:'Нет связи с приложением. Проверьте подключение; если оно не восстановится, переоткройте Bridge.',action:'check'});
 const codes=new Set<string>(snap.readiness_blockers||[]);
 if(snap.readiness==='blocked'||codes.has('r2_sessions_blocked')||codes.has('legacy_sessions_blocked'))problems.push({text:'Результат предыдущей отправки не подтверждён. Проверьте журнал; повтор заблокирован.',action:'logs'});
 if([...codes].some(c=>/cdp_down|pin_missing|pin_not_open|chat_not_open|chat_probe_failed|chat_not_authorized/.test(c)))problems.push({text:'Выбранный чат GPT не проверен. Нажмите «Подключить GPT»: Bridge запустит отдельный Chrome в фоне. Если потребуется вход, сообщит об этом.',action:'check'});
 if(codes.has('composer_not_empty'))problems.push({text:'В чате GPT есть черновик. Сохраните или уберите его самостоятельно, затем проверьте подключение.',action:'check'});
 if(codes.has('chat_generating'))problems.push({text:'GPT ещё отвечает. Дождитесь окончания ответа и проверьте подключение.',action:'check'});
 if(codes.has('draft_unreadable'))problems.push({text:'Не удалось проверить поле ввода GPT. Проверьте выбранный чат и подключение.',action:'check'});
 if(codes.has('readiness_probe_error')||codes.has('readiness_probe_missing'))problems.push({text:'Не удалось проверить готовность приложения. Повторите проверку и посмотрите журнал.',action:'logs'});
 if(codes.has('cursor_agent_missing'))problems.push({text:'Исполнитель Cursor не найден. Проверьте установку и вход в Cursor, затем повторите проверку.',action:'check'});
 if(snap.launch_target_error)problems.unshift({text:snap.launch_target_error,action:'check'});
 if(snap.fixture===false&&!snap.live_send_armed&&!snap.can_request_plan)problems.push({text:'Отправка агентам ещё не разрешена. Просмотр контекста сам по себе не даёт разрешения на отправку.',action:'check'});
 if(!problems.length&&snap.fixture===false&&snap.readiness!=='ready'&&!snap.planning_ready)problems.push({text:'Готовность запуска ещё не подтверждена. Проверьте подключение и журнал.',action:'check'});
 return problems;
}
function modeBadge(snap:any){
 if(snap.backend_ok===false)return 'Нет связи с backend';
 if(snap.fixture!==false)return 'Тестовые агенты, без отправки';
 const r=snap.readiness;
 if(snap.task_permission?.stage==='planning')return 'GPT готовит план · Cursor ещё не запущен';
 if(snap.task_permission?.stage==='awaiting_plan')return 'План готов · нужно ваше одобрение';
 if(snap.task_permission?.stage==='execution')return 'Выполняется согласованная задача';
 if(r==='ready'&&snap.live_send_armed)return 'Реальный режим · Live Send готов';
 if(r==='blocked')return 'Реальный режим · блокировка (uncertain/pending)';
 if(r==='disarmed'||!snap.live_send_armed)return 'Отправка агентам не разрешена';
 return 'Реальный режим · не готов';
}
function gptLabel(snap:any){
 if(snap.backend_ok===false)return 'GPT: нет связи';
 if(snap.fixture!==false)return 'GPT: тестовый режим';
 const s=snap.gpt_status;
 if(s==='connected')return 'GPT: подключён';
 if(s==='blocked')return 'GPT: блокировка';
 if(s==='cdp_ok_pin_pending')return 'GPT: CDP есть, pin не готов';
 return 'GPT: не подключён';
}
function cursorLabel(snap:any){
 if(snap.backend_ok===false)return 'Cursor: нет связи';
 if(snap.fixture!==false)return 'Cursor: тестовый режим';
 return snap.cursor_status==='available'?'Cursor: доступен':'Cursor: не найден';
}
function connectionTone(label:string){
 if(label.includes('подключён')||label.includes('доступен'))return 'ok';
 if(label.includes('блокировка')||label.includes('нет связи'))return 'bad';
 if(label.includes('тестовый'))return 'test';
 return 'warn';
}
function ConnectionStatus({snap}:{snap:any}){
 const gpt=gptLabel(snap), cursor=cursorLabel(snap);
 const detail=snap.readiness_detail||{};
 const chat=detail.chat||{};
 const cdp=detail.cdp||{};
 return <section className="connection-status" aria-label="Статус подключения">
  <div className="connection-row">
   <span className={'pill tone-'+connectionTone(gpt)} role="status">{gpt}</span>
   <span className={'pill tone-'+connectionTone(cursor)} role="status">{cursor}</span>
  </div>
  {snap.fixture===false&&snap.backend_ok!==false&&snap.gpt_status==='connected'&&<p className="muted">Подключение фоновое — Chrome открывать не нужно.</p>}
  <details className="connection-tech">
   <summary>Технические детали подключения</summary>
   <pre>{[
    'readiness: '+(snap.readiness||'—'),
    'live_send_armed: '+String(snap.live_send_armed),
    'blockers: '+((snap.readiness_blockers||[]).join(', ')||'—'),
    'gpt_status: '+(snap.gpt_status||'—'),
    'cursor_status: '+(snap.cursor_status||'—'),
    'cdp_ok: '+String(cdp.cdp_ok ?? '—'),
    'pin_open: '+String(detail.pin_open ?? '—'),
    'chat.authorized: '+String(chat.authorized ?? '—'),
    'draft_chars: '+String(chat.draft_chars ?? '—'),
   ].join('\n')}</pre>
  </details>
 </section>;
}
function consentNote(snap:any){
 if(snap.can_request_plan)return '«Разрешить и запустить» разрешает отправить эту задачу в выбранный чат GPT и начать подготовку плана. Это ещё не одобрение плана изменений: Cursor дождётся его отдельно. Разрешение действует только для этого проекта до завершения или остановки; до 60 минут и 6 запусков.';
 if(snap.fixture!==false)return 'До 60 минут и 6 запусков. Меняется только одноразовый пример. Реальных отправок нет.';
 if(snap.readiness==='ready'&&snap.live_send_armed)return 'До 60 минут и 6 запусков. Disposable hello. Live Send разрешён отдельным owner arm.';
 if(snap.readiness==='blocked')return 'Запуск заблокирован legacy uncertain/pending. Preview можно смотреть; Send запрещён.';
 return 'До 60 минут и 6 запусков. Disposable hello. Live Send DISARMED — подтверждение preview ≠ разрешение на отправку.';
}
export async function copyToClipboard(text:string){
 if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(text);return;}catch{/* WebView may deny browser clipboard. */}}
 const area=document.createElement('textarea');area.value=text;area.style.position='fixed';area.style.opacity='0';
 const focused=document.activeElement as HTMLElement|null;
 document.body.appendChild(area);
 try{area.select();if(!document.execCommand('copy'))throw Error('Не удалось скопировать. Буфер обмена недоступен.');}
 finally{area.remove();focused?.focus();}
}
export function App(){
 const [snap,setSnap]=useState<any>(null),[goal,setGoal]=useState(FIXTURE_GOAL);
 const [events,setEvents]=useState<any[]>([]),[error,setError]=useState(''),[task,setTask]=useState<any>(null),[view,setView]=useState<string|null>(null);
 const [draftMode,setDraftMode]=useState(false);
 const [copied,setCopied]=useState(''),[copying,setCopying]=useState(false);
 const [logs,setLogs]=useState(false),[filter,setFilter]=useState(''),[pending,setPending]=useState(false),[menu,setMenu]=useState(false);
 const [addPath,setAddPath]=useState('');
 const cursor=useRef(0),viewed=useRef<string|null>(null),doing=useRef(false),confirmId=useRef(''),goalInit=useRef(false);
 viewed.current=view;
 useEffect(()=>{
  let live=true,inflight=false,connected=false;
  let timer:ReturnType<typeof setTimeout>|undefined;
  const started=Date.now();
  async function poll(){
   if(!live||inflight)return;
   inflight=true;
   try{
    const api=window.pywebview?.api;
    if(!api||typeof api.get_snapshot!=='function'){
     if(connected||Date.now()-started>10000)throw Error('Не удалось подключить приложение. Переоткройте Bridge.');
     return;
    }
    const s=await rpc('get_snapshot');
    if(!live)return;
    connected=true;setError('');setSnap({...s,backend_ok:true});
    if(!goalInit.current&&typeof s.default_goal==='string'&&s.default_goal){goalInit.current=true;setGoal(s.default_goal);}
    // Show the first snapshot without blocking on the event journal.
    const rows=await rpc('get_events',cursor.current);
    const id=viewed.current||s.task_id;
    const t=id?await rpc('get_task',id).catch(()=>null):null;
    if(live){setTask(t);if(rows.length){cursor.current=rows.at(-1).seq;setEvents(old=>[...old,...rows].slice(-2000));}}
   }catch(e){if(live){setError(String(e));
    setSnap((old:any)=>old?{...old,backend_ok:false,readiness:'not_ready',live_send_armed:false,readiness_blockers:['backend_unreachable']}:null);
   }}finally{inflight=false;if(live)timer=setTimeout(poll,500);}
  }
  function ready(){clearTimeout(timer);void poll();}
  window.addEventListener('pywebviewready',ready);
  void poll();
  return()=>{live=false;clearTimeout(timer);window.removeEventListener('pywebviewready',ready);};
 },[]);
 useEffect(()=>{if(snap?.backend_ok===true)void rpc('ui_ready').catch(()=>{});},[snap?.backend_ok]);
 useEffect(()=>{function key(e:KeyboardEvent){if(e.key==='Escape'){setLogs(false);setMenu(false);}}window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);},[]);
 async function act(method:string,...args:any[]){if(doing.current)return;doing.current=true;setPending(true);setError('');try{const result=await rpc(method,...args);setSnap(await rpc('get_snapshot'));return result;}catch(e){setError(String(e));}finally{doing.current=false;setPending(false);}}
 function newTask(){goalInit.current=true;setView(null);setTask(null);setGoal('');setDraftMode(true);setCopied('');setMenu(false);}
 async function addDraft(){const result=await act('add_task',snap.selected,goal);if(result?.task_id){setView(result.task_id);setDraftMode(false);}}
 async function removeTask(){if(!task||!window.confirm('Удалить эту задачу из истории? Файлы проекта останутся.'))return;
  const result=await act('delete_task',task.id,true);if(result){setView(null);setTask(null);}}
 async function copyExport(kind:'report'|'logs'){
  setCopying(true);setCopied('');setError('');
  try{const result=await rpc('export_text',kind,kind==='report'?(view||snap?.task_id||null):null);
   await copyToClipboard(result.text);setCopied(kind==='report'?'Отчёт с журналом скопирован':'Все логи скопированы');
  }catch(e){setError(String(e));}finally{setCopying(false);}
 }
 if(!snap)return <main><h1>Bridge</h1><p>Запускаю Bridge…</p>{error&&<p role="alert">{error}</p>}</main>;
 const selected=snap.projects.find((p:any)=>p.id===snap.selected);
 const rows=view?task?.history||[]:events.filter(e=>e.operation_id===snap.operation_id);
 const preview=snap.preview;
 const real=snap.fixture===false;
 const issues=launchIssues(snap,selected,preview);
 const canLaunch=(!preview||preview.project===selected?.path)&&(!real||(snap.backend_ok!==false&&snap.live_send_armed&&snap.readiness==='ready'));
 const scopedFlow=real&&snap.can_request_plan;
 const canPlan=scopedFlow&&snap.planning_ready&&!snap.launch_target_error&&preview?.project===selected?.path&&snap.backend_ok!==false;
 const canProceed=scopedFlow?canPlan:canLaunch;
 const asideHint=real?'Hello + disposable-копии (оригинал не трогаем)':'Изолированные примеры R1';
 return <><header><strong>{real?'Bridge · основной':'Bridge'}</strong><span className="fixture">{modeBadge(snap)}</span><button className="mobile" onClick={()=>setMenu(!menu)}>Проекты и история</button></header>
 <div className="layout"><aside className={menu?'open':''}><h2>Мои проекты</h2><button disabled={snap.busy||pending||!!preview} onClick={newTask}>+ Новая задача</button><p className="muted">{asideHint}</p>
 {snap.projects.map((p:any)=><button key={p.id} className={'project '+(p.id===snap.selected?'selected':'')} disabled={snap.busy||pending} onClick={()=>{goalInit.current=true;setGoal(p.last_goal||'');setDraftMode(false);setView(null);void act('select_project',p.id);setMenu(false);}}>{p.name}{p.kind==='disposable_copy'?' · копия':p.kind==='hello'?' · hello':''}</button>)}
 {snap.can_add_projects&&<section className="add-project"><label htmlFor="add-path">Добавить локальный проект</label><input id="add-path" value={addPath} disabled={snap.busy||pending} placeholder="C:\\path\\to\\project" onChange={e=>setAddPath(e.target.value)}/><button disabled={snap.busy||pending||!addPath.trim()||!!preview} onClick={()=>{const path=addPath.trim();setAddPath('');void act('add_local_project',path);}}>Добавить копию</button><p className="muted">Создаётся disposable-копия в sandbox. Рабочий оригинал не изменяется. Live Send не включается.</p></section>}
 <h2 className="history-title">История задач</h2>{snap.tasks.filter((t:any)=>t.project===selected?.path).map((t:any)=><button className="history" aria-current={view===t.id} key={t.id} onClick={()=>{setView(t.id);setMenu(false);}}><span title={t.goal}>{t.title||t.goal}</span><small>{labels[t.state]||t.state}</small></button>)}
 {!snap.tasks.length&&<p className="muted">Здесь появятся результаты запусков.</p>}</aside>
 <main><div className="heading"><div><h1>{selected?.name||'Выберите проект'}</h1><p className="path">{selected?.path}</p>{selected?.source_origin&&<p className="muted">Оригинал (только чтение): {selected.source_origin}</p>}</div><div className="actions"><button disabled={copying} onClick={()=>void copyExport('report')}>Скопировать отчёт</button><button onClick={()=>setLogs(true)}>Логи</button></div></div>
 {error&&<p className="error" role="alert">{error}</p>}
 {copied&&<p role="status">{copied}</p>}
 <ConnectionStatus snap={snap}/>
 {snap.connection&&<div className="actions"><p role="status">{snap.connection.message}</p><button disabled={pending||snap.busy||snap.connection.state==='connecting'} onClick={()=>void act('ensure_connection')}>{snap.connection.state==='connecting'?'Подключаю GPT…':'Подключить GPT'}</button></div>}
 {selected&&<p className="muted">Проверка: <code>{selected.test_cmd||'—'}</code> · пути: {(selected.allowed_paths||[]).slice(0,8).join(', ')||'—'}{(selected.allowed_paths||[]).length>8?'…':''}</p>}
 {!snap.busy&&!preview&&!view&&<section><label htmlFor="goal">Что нужно сделать?</label><textarea id="goal" value={goal} maxLength={10000} onChange={e=>{goalInit.current=true;setGoal(e.target.value);}}/><div className="actions"><button className="primary" disabled={pending||!goal.trim()||!snap.selected} onClick={()=>{confirmId.current='';if(draftMode){void addDraft();}else{void act('prepare_task',snap.selected,goal);}}}>{draftMode?'Добавить задачу':scopedFlow?'Подготовить контекст':'Начать работу'}</button><span className="muted">Сначала подготовка и ваше подтверждение.</span></div></section>}
 {preview&&<section className="consent" aria-label="Подтверждение запуска"><h2>{canProceed?scopedFlow?'Контекст готов. Разрешите отправку задачи':'Проверьте запуск':'Контекст готов — запуск пока заблокирован'}</h2><p>{preview.goal}</p><p><b>Проект запуска:</b> {preview.project}</p><p><b>Чат:</b> {preview.chrome_session_id} {real?'(выбранный pin)':'(тестовый)'}</p><p><b>Проверка:</b> <code>{preview.test_cmd}</code></p><p><b>Разрешённые файлы:</b> {preview.allowed_paths.join(', ')}</p><p><b>Защищённые изменения:</b> {preview.dirty_paths.join(', ')||'Нет'}</p><p>{consentNote(snap)}</p>
 {!canProceed&&<div aria-label="Причины блокировки запуска"><ul>{issues.map((i,n)=><li key={n}>{i.text}</li>)}</ul><div className="actions"><button disabled={pending} onClick={()=>void act(snap.connection?'ensure_connection':'get_snapshot')}>Проверить условия запуска</button>{issues.some(i=>i.action==='logs')&&<button onClick={()=>setLogs(true)}>Открыть журнал</button>}</div></div>}
 <details><summary>Пропуски контекста ({preview.omissions.length})</summary><pre>{preview.omissions.map((o:any)=>`${o.path}: ${o.reason}`).join('\n')||'Нет'}</pre></details><details><summary>Точный контекст</summary><pre>{preview.payload}</pre></details>
 <div className="actions"><button className="primary" disabled={pending||!canProceed} onClick={()=>{confirmId.current ||= crypto.randomUUID();if(scopedFlow){void act('request_plan',preview.preview_id,confirmId.current,true);}else{void act('confirm_start',preview.preview_id,confirmId.current);}}}>{scopedFlow?'Разрешить и запустить':canLaunch?'Подтвердить и запустить':!snap.live_send_armed?'Нет разрешения на отправку':'Устраните причины блокировки'}</button><button disabled={pending} onClick={()=>void act('stop_task',snap.operation_id)}>Отмена</button></div></section>}
 {snap.execution_plan&&<section className="consent" aria-label="План GPT"><h2>План GPT</h2><p><b>Проект:</b> {snap.execution_plan.project}</p><p>{snap.execution_plan.summary}</p><ol>{snap.execution_plan.steps.map((s:string,i:number)=><li key={i}>{s}</li>)}</ol><p><b>Изменяемые файлы:</b> {snap.execution_plan.files.join(', ')}</p><p><b>Проверка:</b> <code>{snap.execution_plan.test_cmd}</code></p><p>После одобрения небольшие действия в этих пределах выполняются автоматически. Крупное изменение плана потребует нового решения.</p><div className="actions"><button className="primary" disabled={pending||snap.stopping} onClick={()=>void act('approve_plan',snap.execution_plan.id,snap.operation_id,true)}>Одобрить план и запустить</button><button disabled={pending||snap.stopping} onClick={()=>void act('stop_task',snap.operation_id)}>Отклонить и остановить</button></div></section>}
 <section className="work"><div className="heading"><h2>Ход работы</h2>{snap.busy&&<button className="stop" disabled={snap.stopping} onClick={()=>{void rpc('stop_task',snap.operation_id).catch(e=>setError(String(e)));}}>{snap.stopping?'Останавливаю…':'Остановить'}</button>}</div>
 {view&&<button onClick={()=>setView(null)}>Вернуться к текущей задаче</button>}<p role="status">{view?labels[task?.state]||'Загрузка задачи…':snap.message}</p>
 {task&&<><h3>{labels[task.state]||task.state}</h3><p>{task.title}</p>{view&&<p>{task.goal}</p>}
 <div className="actions">{task.state==='draft'&&!preview&&<button className="primary" disabled={snap.busy||pending} onClick={()=>{setView(null);void act('prepare_task',snap.selected,task.goal,task.id);}}>Подготовить запуск</button>}
 <button disabled={snap.busy||pending||!['draft','complete','done','needs_user','stopped','failed','error'].includes(task.state)} onClick={()=>void removeTask()}>Удалить задачу</button></div><p>{task.reason||task.error}</p><ul className="stages">{task.stages.map((s:any)=><li key={s.id} data-status={s.status}><span>{s.title}</span><b>{labels[s.status]}</b></li>)}</ul></>}
 <ol className="timeline">{rows.map((e:any,i:number)=><li key={e.seq||i}><small>{e.timestamp?new Date(e.timestamp).toLocaleTimeString():e.ts} {e.source||''}</small><div>{phases[e.summary]||e.summary||e.event}{e.outcome?' · '+(labels[e.outcome]||e.outcome):''}</div>{e.detail&&<p>{e.detail}</p>}</li>)}</ol>
 {!rows.length&&!task&&<p className="muted">Этапы появятся после начала работы. Активность не имитируется.</p>}
 {task?.reports?.length>0&&<section aria-label="Итоговый отчёт"><h2>Отчёт</h2>{task.reports.map((r:any,i:number)=><details key={i} open><summary>{r.kind}</summary><pre>{r.text}</pre></details>)}</section>}</section></main></div>
 {logs&&<dialog open aria-label="Технические логи"><div className="heading"><h2>Технические логи</h2><button disabled={copying} onClick={()=>void copyExport('logs')}>Скопировать все логи</button><button autoFocus onClick={()=>setLogs(false)}>Закрыть</button></div><input aria-label="Поиск в логах" placeholder="Поиск" value={filter} onChange={e=>setFilter(e.target.value)}/><pre>{events.filter(e=>JSON.stringify(e).toLowerCase().includes(filter.toLowerCase())).map(e=>JSON.stringify(e)).join('\n')}</pre><p className="muted">Последние 2000 событий. Полный журнал сохранён в папке данных.</p></dialog>}</>;
}
