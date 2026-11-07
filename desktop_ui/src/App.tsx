import {useEffect,useRef,useState} from 'react';
type Reply={ok:boolean;data:any;error?:{message:string}};
declare global {interface Window {pywebview?:{api:Record<string,(...args:any[])=>Promise<Reply>>}}}
export async function rpc(method:string,...args:any[]){
 const api=window.pywebview?.api;if(!api)throw Error('Python bridge недоступен.');
 const r=await api[method](...args);if(!r.ok)throw Error(r.error?.message||'Ошибка');return r.data;
}
const labels:Record<string,string>={draft:'Черновик',complete:'Работа завершена',needs_user:'Нужно решение',stopped:'Остановлено',running:'Выполняется',failed:'Ошибка',done:'Готово',pending:'Не выполнялось',active:'Выполняется',blocked:'Требует внимания'};
const phases:Record<string,string>={awaiting_plan:'План ждёт вашего одобрения',coordinator:'Ожидание GPT',review:'GPT проверяет результат',executor:'Cursor выполняет задание',host_tests:'Проверка результата на компьютере',complete:'Работа завершена',stopped:'Остановлено',needs_user:'Нужно решение'};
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
 if(codes.has('cursor_agent_missing'))problems.push({text:'Исполнитель Cursor Agent CLI не найден. Установите Cursor Agent; окно редактора Cursor для этого не требуется.',action:'check'});
 if(codes.has('cursor_agent_unhealthy'))problems.push({text:'Cursor Agent CLI найден, но не отвечает. Проверьте установку agent / вход; окно редактора открывать не обязательно.',action:'check'});
 if(snap.launch_target_error)problems.unshift({text:snap.launch_target_error,action:'check'});
 if(snap.fixture===false&&!snap.live_send_armed&&!snap.can_request_plan)problems.push({text:'Отправка агентам ещё не разрешена. Просмотр контекста сам по себе не даёт разрешения на отправку.',action:'check'});
 if(!problems.length&&snap.fixture===false&&snap.readiness!=='ready'&&!snap.planning_ready)problems.push({text:'Готовность запуска ещё не подтверждена. Проверьте подключение и журнал.',action:'check'});
 return problems;
}
function modeBadge(snap:any){
 if(snap.backend_ok===false)return snap.user_projects_only?'Нет связи с приложением':'Нет связи с backend';
 if(snap.fixture!==false)return 'Тестовые агенты, без отправки';
 const r=snap.readiness;
 if(snap.task_permission?.stage==='planning')return 'GPT готовит план · Cursor ещё не запущен';
 if(snap.task_permission?.stage==='awaiting_plan')return 'План готов · нужно ваше одобрение';
 if(snap.task_permission?.stage==='execution')return 'Выполняется согласованная задача';
 if(snap.user_projects_only){if(r==='blocked')return 'Нужно проверить предыдущую отправку';return snap.planning_ready?'Готов к новой задаче':'Подключение требует внимания';}
 if(r==='ready'&&snap.live_send_armed)return 'Реальный режим · Live Send готов';
 if(r==='blocked')return 'Реальный режим · блокировка (uncertain/pending)';
 if(r==='disarmed'||!snap.live_send_armed)return 'Отправка агентам не разрешена';
 return 'Реальный режим · не готов';
}
function gptLabel(snap:any){
 if(snap.backend_ok===false)return 'GPT: нет связи';
 if(snap.fixture!==false)return 'GPT: тестовый режим';
 const s=snap.gpt_status;
 if(s==='connected'||snap.connection?.state==='connected')return 'GPT: подключён';
 if(s==='cdp_ok_pin_pending')return snap.user_projects_only?'GPT: нужно подключение':'GPT: CDP есть, pin не готов';
 return 'GPT: не подключён';
}
function cursorLabel(snap:any){
 if(snap.backend_ok===false)return 'Cursor: нет связи';
 if(snap.fixture!==false)return 'Cursor: тестовый режим';
 const s=snap.cursor_status;
 if(s==='working')return 'Cursor: работает';
 if(s==='needs_attention')return 'Cursor: требуется внимание';
 if(s==='available')return 'Cursor: доступен';
 return 'Cursor: не найден';
}
function connectionTone(label:string){
 if(label.includes('подключён')||label.includes('доступен')||label.includes('работает'))return 'ok';
 if(label.includes('нет связи')||label.includes('требуется внимание'))return 'bad';
 if(label.includes('тестовый'))return 'test';
 return 'warn';
}
function needsGptConnect(snap:any){
 if(snap.fixture!==false||!snap.connection)return false;
 if(snap.gpt_status==='connected'||snap.connection.state==='connected')return false;
 return true;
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
    'connection: '+(snap.connection?.state||'—'),
    'connection_detail: '+(snap.connection?.message||'—'),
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
 if(snap.can_request_plan)return '«Разрешить и запустить» — одно разрешение на эту задачу, чат, рабочую копию и разрешённые файлы. GPT составляет план, а Bridge сам проверяет границы: обычный план выполняется без второй остановки, включая проверки и небольшие исправления. Крупное изменение, расширение действий или опасная операция снова потребуют решения. До остановки, 60 минут и 6 запусков. Просмотр контекста ничего не отправляет.';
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
 const dirtyGoal=useRef(false),transportFailed=useRef(false);
 const [snap,setSnap]=useState<any>(null),[goal,setGoal]=useState('');
 const [events,setEvents]=useState<any[]>([]),[error,setError]=useState(''),[loadedTask,setTask]=useState<any>(null),[view,setView]=useState<string|null>(null);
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
    connected=true;if(transportFailed.current){setError('');transportFailed.current=false;}setSnap({...s,backend_ok:true});
    if(!goalInit.current&&typeof s.default_goal==='string'&&s.default_goal){goalInit.current=true;setGoal(s.default_goal);}
    // Show the first snapshot without blocking on the event journal.
    const rows=await rpc('get_events',cursor.current);
    const id=viewed.current||s.task_id;
    const t=id?await rpc('get_task',id).catch(()=>null):null;
    if(live){setTask(t);if(rows.length){cursor.current=rows.at(-1).seq;setEvents(old=>[...old,...rows].slice(-2000));}}
   }catch(e){if(live){transportFailed.current=true;setError(String(e));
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
 async function keepDraft(){
  if(dirtyGoal.current&&goal.trim()&&!view&&!snap.preview){const result=await act('add_task',snap.selected,goal);if(!result)return false;}
  dirtyGoal.current=false;return true;
 }
 async function newTask(){
  if(dirtyGoal.current&&!await keepDraft())return;
  goalInit.current=true;setView(null);setTask(null);setGoal('');setDraftMode(!snap.user_projects_only);setCopied('');setMenu(false);
  if(snap.user_projects_only)await act('begin_task',snap.selected);
 }
 async function switchProject(p:any){
  if(!await keepDraft())return;
  const result=await act('select_project',p.id);
  if(result){goalInit.current=true;setGoal('');setDraftMode(false);setView(null);setTask(null);setMenu(false);}
 }
 async function prepareCurrent(){
  if(snap.user_projects_only){
   const draft=await act('add_task',snap.selected,goal);
   if(!draft?.task_id)return;
   dirtyGoal.current=false;
   await act('prepare_task',snap.selected,goal,draft.task_id);
  }else await act('prepare_task',snap.selected,goal);
 }
 async function browseProject(){const result=await act('choose_project_folder');if(result?.path)setAddPath(result.path);}

 async function addDraft(){const result=await act('add_task',snap.selected,goal);if(result?.task_id){dirtyGoal.current=false;setView(result.task_id);setDraftMode(false);}}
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
 const task=loadedTask&&(view||(loadedTask.project_id||loadedTask.project)===(selected?.project_id||selected?.path))?loadedTask:null;
 const projectTasks=snap.tasks.filter((t:any)=>(t.project_id||t.project)===(selected?.project_id||selected?.path));
 const activeProjects=snap.projects.filter((p:any)=>!p.archived&&(!snap.user_projects_only||!p.demo));
 const archivedProjects=snap.projects.filter((p:any)=>p.archived);
 const demoProjects=snap.user_projects_only?snap.projects.filter((p:any)=>p.demo):[];
 const rows=view?task?.history||[]:events.filter(e=>e.operation_id===snap.operation_id);
 const preview=snap.preview;
 const real=snap.fixture===false;
 const issues=launchIssues(snap,selected,preview);
 const canLaunch=(!preview||preview.project===selected?.path)&&(!real||(snap.backend_ok!==false&&snap.live_send_armed&&snap.readiness==='ready'));
 const scopedFlow=real&&snap.can_request_plan;
 const canPlan=scopedFlow&&snap.planning_ready&&!snap.launch_target_error&&preview?.project===selected?.path&&snap.backend_ok!==false;
 const canProceed=scopedFlow?canPlan:canLaunch;
 const asideHint=real?'Изменения в рабочей копии. Оригинал сохранён.':'Изолированные примеры R1';
 return <><header><strong>{real?'Bridge · основной':'Bridge'}</strong><span className="fixture">{modeBadge(snap)}</span><button className="mobile" onClick={()=>setMenu(!menu)}>Проекты и история</button></header>
 <div className="layout"><aside className={menu?'open':''}><h2>Мои проекты</h2><button disabled={snap.busy||pending||!!preview||!selected||selected.demo||selected.archived} onClick={()=>void newTask()}>+ Новая задача</button><p className="muted">{asideHint}</p>
 {activeProjects.map((p:any)=><button key={p.id} className={'project '+(p.id===snap.selected?'selected':'')} disabled={snap.busy||pending} onClick={()=>void switchProject(p)}><b>{p.name}</b><small>{p.source_origin?'Рабочая копия':'Локальный проект'}</small></button>)}
 {!activeProjects.length&&<p className="muted">Добавьте существующий проект, чтобы создать задачу.</p>}
 {archivedProjects.length>0&&<details><summary>Архив проектов ({archivedProjects.length})</summary>{archivedProjects.map((p:any)=><div key={p.id}><p>{p.name}</p><button disabled={snap.busy||pending} onClick={()=>void act('archive_project',p.id,false)}>Восстановить проект</button></div>)}</details>}
 {demoProjects.length>0&&<details className="demo-projects"><summary>Демонстрационные тесты</summary><p className="muted">Только история. Обычные задачи здесь не запускаются.</p>{demoProjects.map((p:any)=><div key={p.id}><small>{p.name}</small>{snap.tasks.filter((t:any)=>t.project===p.path).map((t:any)=><button className="history" key={t.id} onClick={()=>setView(t.id)}>{t.title||t.goal}</button>)}</div>)}</details>}
 {snap.can_add_projects&&<section className="add-project"><h2>Добавить проект</h2><label htmlFor="add-path">Папка существующего проекта</label><input id="add-path" value={addPath} disabled={snap.busy||pending} placeholder="C:\\path\\to\\project" onChange={e=>setAddPath(e.target.value)}/><button disabled={snap.busy||pending} onClick={()=>void browseProject()}>Выбрать папку</button><button disabled={snap.busy||pending||!addPath.trim()||!!preview} onClick={()=>{const path=addPath.trim();setAddPath('');void act('add_local_project',path);}}>Добавить копию</button><p className="muted">Выберите папку с кодом или локальный Git-клон. Bridge создаст отдельную рабочую копию и прочитает инструкции проекта. Отправок при добавлении нет.</p></section>}
 <h2 className="history-title">История задач</h2>{projectTasks.filter((t:any)=>!t.archived).map((t:any)=><button className="history" aria-current={view===t.id} key={t.id} onClick={()=>{setView(t.id);if(!snap.busy)void act('focus_task',t.id);setMenu(false);}}><span title={t.goal}>{t.title||t.goal}</span><small>{labels[t.state]||t.state}</small></button>)}
 {!projectTasks.filter((t:any)=>!t.archived).length&&<p className="muted">Задачи выбранного проекта появятся здесь.</p>}
 {projectTasks.some((t:any)=>t.archived)&&<details><summary>Архив задач</summary>{projectTasks.filter((t:any)=>t.archived).map((t:any)=><button className="history" key={t.id} onClick={()=>setView(t.id)}>{t.title||t.goal}</button>)}</details>}</aside>
 <main><div className="heading"><div><h1>{selected?.name||'Выберите проект'}</h1>{selected&&<><p className="muted">{selected.source_origin?'Работа в отдельной копии · оригинал сохранён':selected.path}</p><details><summary>Папки и инструкции проекта</summary><p>Рабочая копия: {selected.path}</p>{selected.source_origin&&<p>Оригинал: {selected.source_origin}</p>}<p>{selected.profile?.stack?.join(' · ')}</p><p>Контекст: {selected.profile?.context_files?.join(', ')||'Файлы проекта'}</p><p>Cursor: новая сессия на задачу. История редактора не переносится.</p>{selected.accepted_version&&<p>Следующая задача продолжит принятую рабочую версию. Оригинал не изменён.</p>}{selected.profile?.source_has_uncommitted&&!selected.accepted_version&&<p className="warning">В оригинале есть незакоммиченные изменения. Код рабочей копии взят из последнего коммита; локальные инструкции учтены отдельно.</p>}</details></>}</div><div className="actions"><button disabled={copying} onClick={()=>void copyExport('report')}>Скопировать отчёт</button><button onClick={()=>setLogs(true)}>Логи</button></div></div>
 {error&&<p className="error" role="alert">{error}</p>}
 {copied&&<p role="status">{copied}</p>}
 {selected&&<div className="project-tools"><button disabled={pending||snap.busy||!!preview} onClick={()=>void act('archive_project',selected.id,true)}>Убрать проект в архив</button></div>}
 <ConnectionStatus snap={snap}/>
 {snap.connection&&<div className="actions"><p role="status">{snap.connection.state==='connected'||snap.gpt_status==='connected'?(snap.user_projects_only?'GPT подключён. Браузер работает в фоне.':'GPT подключён.'):snap.user_projects_only?(snap.connection.state==='failed'?'Не удалось подключить браузер GPT. Повторите подключение; подробности доступны в журнале.':snap.connection.message):snap.connection.message}</p>{needsGptConnect(snap)&&<button disabled={pending||snap.busy||snap.connection.state==='connecting'} onClick={()=>void act('ensure_connection')}>{snap.connection.state==='connecting'?'Подключаю GPT…':'Подключить GPT'}</button>}{['login_required','not_ready'].includes(snap.connection.state)&&<button disabled={pending||snap.busy} onClick={()=>void act('open_gpt_login')}>Открыть GPT для входа</button>}</div>}
 {selected&&<details><summary>Проверки и область изменений</summary><p className="muted">Проверка: <code>{selected.test_cmd||'—'}</code> · пути: {(selected.allowed_paths||[]).slice(0,8).join(', ')||'—'}{(selected.allowed_paths||[]).length>8?'…':''}</p></details>}
 {!selected&&<section className="empty-state"><h2>Сначала выберите проект</h2><p>Подключите папку существующего проекта слева. Затем создайте задачу внутри него.</p></section>}
 {selected&&!snap.busy&&!preview&&!view&&<section><p className="task-project">Новая задача для <b>{selected.name}</b></p><label htmlFor="goal">Что нужно сделать?</label><textarea id="goal" disabled={pending} value={goal} maxLength={10000} onChange={e=>{goalInit.current=true;setGoal(e.target.value);dirtyGoal.current=true;}}/><div className="actions"><button className="primary" disabled={pending||!goal.trim()||!snap.selected} onClick={()=>{confirmId.current='';if(draftMode){void addDraft();}else{void prepareCurrent();}}}>{draftMode?'Добавить задачу':scopedFlow?'Подготовить контекст':'Начать работу'}</button>{snap.user_projects_only&&<button disabled={pending||!goal.trim()} onClick={()=>void addDraft()}>Сохранить черновик</button>}<span className="muted">Сначала подготовка и ваше подтверждение.</span></div></section>}
 {preview&&<section className="consent" aria-label="Подтверждение запуска"><h2>{canProceed?scopedFlow?'Контекст готов. Разрешите отправку задачи':'Проверьте запуск':'Контекст готов — запуск пока заблокирован'}</h2><p>{preview.goal}</p><div className="preview-project"><small>Изменения будут в проекте</small><h2>{preview.project_name||selected?.name}</h2><p>{preview.project}</p></div><p>Что сделать: {preview.goal}</p>{preview.test_cmd.includes('bridge_host_check')&&<p className="warning">Доступна только базовая проверка кода. Функциональные тесты проекта не найдены; это ограничение проверки результата.</p>}<p>После разрешения GPT составит план. Обычные действия внутри этой копии и разрешённых файлов продолжатся сами. Если план крупный, шире разрешения или опасный, понадобится ещё одно решение.</p><details><summary>Контекст, проверки и ограничения</summary><p><b>Чат:</b> {preview.chrome_session_id} {real?'(выбранный pin)':'(тестовый)'}</p><p><b>Проверка:</b> <code>{preview.test_cmd}</code></p><p><b>Разрешённые файлы:</b> {preview.allowed_paths.join(', ')}</p><p><b>Защищённые изменения:</b> {preview.dirty_paths.join(', ')||'Нет'}</p></details><p>{consentNote(snap)}</p>
 {snap.blocked_send?.state==='uncertain'&&<div role="alert"><p>Прежняя отправка в этот чат не подтверждена. Разрешение новой задачи не снимает эту блокировку.</p><details><summary>Подробности прежней попытки</summary><pre>{snap.blocked_send.detail}</pre></details><button disabled={pending||snap.busy} onClick={()=>{if(window.confirm('Вы лично проверили выбранный чат ChatGPT? Завершить старую попытку без повтора и без отметки об успешной доставке?'))void act('finish_checked_send',snap.blocked_send.digest,true);}}>Чат проверен — завершить старую попытку</button></div>}
 {!canProceed&&<div aria-label="Причины блокировки запуска"><ul>{issues.map((i,n)=><li key={n}>{i.text}</li>)}</ul><div className="actions"><button disabled={pending} onClick={()=>void act(snap.connection?'ensure_connection':'get_snapshot')}>Проверить условия запуска</button>{issues.some(i=>i.action==='logs')&&<button onClick={()=>setLogs(true)}>Открыть журнал</button>}</div></div>}
 <details><summary>Пропуски контекста ({(preview.omissions||[]).length})</summary><pre>{(preview.omissions||[]).map((o:any)=>`${o.path}: ${o.reason}`).join('\n')||'Нет'}</pre></details><details><summary>Точный контекст</summary><pre>{preview.payload}</pre></details>
 <div className="actions"><button className="primary" disabled={pending||!canProceed} onClick={()=>{confirmId.current ||= crypto.randomUUID();if(scopedFlow){void act('request_plan',preview.preview_id,confirmId.current,true);}else{void act('confirm_start',preview.preview_id,confirmId.current);}}}>{scopedFlow?'Разрешить и запустить':canLaunch?'Подтвердить и запустить':!snap.live_send_armed?'Нет разрешения на отправку':'Устраните причины блокировки'}</button><button disabled={pending} onClick={()=>void act('stop_task',snap.operation_id)}>Отмена</button></div></section>}
 {snap.execution_plan&&<section className="consent" aria-label="План GPT"><h2>План GPT</h2><p><b>Проект:</b> {snap.execution_plan.project}</p><p>{snap.execution_plan.summary}</p>{snap.execution_plan.purpose&&<p><b>Зачем:</b> {snap.execution_plan.purpose}</p>}{snap.execution_plan.expected_result&&<p><b>Ожидаемый результат:</b> {snap.execution_plan.expected_result}</p>}{snap.execution_plan.risks?.length>0&&<div><b>Возможные сложности:</b><ul>{snap.execution_plan.risks.map((r:string,i:number)=><li key={i}>{r}</li>)}</ul></div>}<ol>{snap.execution_plan.steps.map((s:string,i:number)=><li key={i}>{s}</li>)}</ol><p><b>Изменяемые файлы:</b> {snap.execution_plan.files.join(', ')}</p><p><b>Проверка:</b> <code>{snap.execution_plan.test_cmd}</code></p><details><summary>Техническое задание</summary><pre>{snap.execution_plan.instruction||'Подробная инструкция отсутствует в сохранённом плане.'}</pre></details>{snap.execution_plan.owner_reason&&<p role="alert">{snap.execution_plan.owner_reason}</p>}<p>Этот план выходит за текущее разрешение. Одно решение ниже относится только к нему. Остановить отзывает разрешение целиком.</p><div className="actions"><button className="primary" disabled={pending||snap.stopping} onClick={()=>void act('approve_plan',snap.execution_plan.id,snap.operation_id,true)}>Одобрить план и запустить</button><button disabled={pending||snap.stopping} onClick={()=>void act('stop_task',snap.operation_id)}>Отклонить и остановить</button></div></section>}
 <section className="work"><div className="heading"><h2>Текущая работа</h2>{snap.busy&&<button className="stop" disabled={snap.stopping} onClick={()=>{void rpc('stop_task',snap.operation_id).catch(e=>setError(String(e)));}}>{snap.stopping?'Останавливаю…':'Остановить'}</button>}</div>
 {view&&<button onClick={()=>setView(null)}>Вернуться к текущей задаче</button>}<p role="status">{view?labels[task?.state]||'Загрузка задачи…':snap.message}</p>
 {task&&<><h3>{labels[task.state]||task.state}</h3><p>{task.title}</p>{view&&<p>{task.goal}</p>}
 <div className="actions">{task.state==='draft'&&!task.archived&&(task.project_id||task.project)===(selected?.project_id||selected?.path)&&!preview&&<button className="primary" disabled={snap.busy||pending} onClick={()=>{setView(null);void act('prepare_task',snap.selected,task.goal,task.id);}}>Подготовить запуск</button>}
 {task.accepted_for_next_tasks?<span>✓ Принято для следующих задач</span>:task.can_accept_result&&<button disabled={snap.busy||pending||!!preview} onClick={()=>{if(window.confirm('Принять этот результат как основу следующих задач? Оригинальный проект не изменится.'))void act('accept_task_result',task.id,true);}}>Принять для следующих задач</button>}
 <button disabled={snap.busy||pending} onClick={()=>void act('archive_task',task.id,!task.archived)}>{task.archived?'Восстановить задачу':'В архив'}</button><button disabled={snap.busy||pending||!['draft','complete','done','needs_user','stopped','failed','error'].includes(task.state)} onClick={()=>void removeTask()}>Удалить задачу</button></div><p>{task.result_summary?.done||task.reason||task.error}</p><ul className="stages">{task.stages.map((s:any)=><li key={s.id} data-status={s.status}><span>{s.title}</span><b>{labels[s.status]}</b></li>)}</ul></>}
 <details><summary>Подробная активность агентов</summary><ol className="timeline">{rows.map((e:any,i:number)=><li key={e.seq||i}><small>{e.timestamp?new Date(e.timestamp).toLocaleTimeString():e.ts} {e.source||''}</small><div>{phases[e.summary]||e.summary||e.event}{e.outcome?' · '+(labels[e.outcome]||e.outcome):''}</div>{e.detail&&<p>{e.detail}</p>}</li>)}</ol></details>
 {!rows.length&&!task&&<p className="muted">Этапы появятся после начала работы. Активность не имитируется.</p>}
 {task?.reports?.length>0&&<section aria-label="Итоговый отчёт"><h2>Результат</h2>{task.result_summary&&<><p><b>Что сделано:</b> {task.result_summary.done}</p><p><b>Что проверено:</b> {task.result_summary.checked}</p><p><b>Проблемы:</b> {task.result_summary.issues||'Не отмечены'}</p><p><b>Где результат:</b> {task.result_summary.result_path}</p>{task.result_summary.source_origin&&<p><b>Оригинал:</b> {task.result_summary.source_origin}</p>}<p><b>Готово к переносу в оригинал:</b> {task.result_summary.ready_to_promote?'Да':'Нет'}{task.result_summary.promote_note?' — '+task.result_summary.promote_note:''}</p></>}{task.reports.map((r:any,i:number)=><details key={i}><summary>{r.kind}</summary><pre>{r.text}</pre></details>)}</section>}</section></main></div>
 {logs&&<dialog open aria-label="Технические логи"><div className="heading"><h2>Технические логи</h2><button disabled={copying} onClick={()=>void copyExport('logs')}>Скопировать все логи</button><button autoFocus onClick={()=>setLogs(false)}>Закрыть</button></div><input aria-label="Поиск в логах" placeholder="Поиск" value={filter} onChange={e=>setFilter(e.target.value)}/><pre>{events.filter(e=>JSON.stringify(e).toLowerCase().includes(filter.toLowerCase())).map(e=>JSON.stringify(e)).join('\n')}</pre><p className="muted">Последние 2000 событий. Полный журнал сохранён в папке данных.</p></dialog>}</>;
}
