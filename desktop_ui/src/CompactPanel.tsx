import type {ReactNode} from 'react';
import './compact.css';

const status:Record<string,string>={draft:'Задача ещё не запущена',complete:'Готово',done:'Готово',
 needs_user:'Нужно ваше решение',failed:'Ошибка',error:'Ошибка',stopped:'Остановлено',
 coordinator:'GPT готовит план',review:'GPT проверяет результат',executor:'Cursor выполняет задачу',
 host_tests:'Bridge проверяет результат',host_tests_baseline:'Bridge проверяет исходное состояние',
 awaiting_plan:'План ждёт вашего решения'};

export function CompactPanel({snap,task,selected,projects,goal,pending,prepareBlocked,gpt,cursor,children,activePhase,
 onProject,onGoal,onPrepare,onStop,onNewTask,onAdd,onConnect,onLogin,onHistory,onLogs,onReport}:
 {snap:any;task:any;selected:any;projects:any[];goal:string;pending:boolean;prepareBlocked:string;
 gpt:string;cursor:string;children:ReactNode;activePhase?:string;onProject:(id:string)=>void;onGoal:(s:string)=>void;
 onPrepare:()=>void;onStop:()=>void;onNewTask:()=>void;onAdd:()=>void;onConnect:()=>void;
 onLogin:()=>void;onHistory:()=>void;onLogs:()=>void;onReport:()=>void;}){
 const lost=snap.backend_ok===false;
 // History must never masquerade as the task currently running in the background.
 const current=task&&(!snap.busy||(task.id===snap.task_id&&!['complete','done','failed','error','stopped'].includes(task.state)))?task:null;
 const phase=activePhase||current?.phase||snap.execution_plan?.stage;
 const needsPlan=!!snap.execution_plan;
 const title=lost?'Нет связи с Bridge — состояние задачи неизвестно':needsPlan?'Нужно согласовать расширение плана':
  snap.busy?(status[phase]||snap.message||'Bridge выполняет фоновую операцию'):snap.preview?'Проверьте задачу и разрешите запуск':
  status[current?.state]||'Выберите проект и задачу';
 const gptWorking=!lost&&snap.busy&&['coordinator','review'].includes(phase);
 const cursorWorking=!lost&&snap.busy&&phase==='executor';
 const unknown=snap.blocked_send?.state==='uncertain'||(!snap.busy&&snap.blocked_send?.state==='pending');
 const loopRunning=snap.busy&&['coordinator','review','executor','host_tests','host_tests_baseline','awaiting_plan'].includes(phase);
 const goalText=snap.preview?.goal||current?.goal||(!snap.busy||loopRunning?goal:'');
 const canWrite=!!selected&&!snap.busy&&!snap.preview&&!needsPlan&&!pending&&!lost;
 const canCreate=canWrite&&!selected?.demo&&!selected?.archived;
 return <section className="compact-panel" aria-label="Компактный режим">
  <div className="compact-project"><label htmlFor="compact-project">Проект</label>
   <select id="compact-project" value={selected?.id||''} disabled={pending||snap.busy||!!snap.preview||lost}
    onChange={e=>onProject(e.target.value)}><option value="" disabled>Выберите проект</option>
    {projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>
   {!projects.length&&snap.can_add_projects&&<button disabled={pending||snap.busy||lost} onClick={onAdd}>Добавить проект</button>}
  </div>
  <div className="compact-agents" aria-label="Участники задачи">
   <article data-working={gptWorking}><strong>GPT</strong><p>{gptWorking?'Работает':gpt.replace(/^GPT:\s*/,'')}</p><small>План и проверка</small></article>
   <span className="compact-arrow" aria-hidden="true">⇄</span>
   <article data-working={cursorWorking}><strong>Cursor</strong><p>{cursorWorking?'Работает':cursor.replace(/^Cursor:\s*/,'')}</p><small>Исполнение в копии</small></article>
  </div>
  <section className="compact-task" aria-label="Активная задача"><div role="status"><h1>{title}</h1></div>
   <h2>{current?.title||goalText?.slice(0,160)||(snap.busy?'Текущая операция Bridge':'Новая задача')}</h2>
   {loopRunning&&!lost&&<p>GPT → Cursor → проверки → GPT. Передача продолжается в фоне.</p>}
   {current?.executor_count!=null&&<p className="muted">Запусков Cursor: {current.executor_count}</p>}
   {!snap.busy&&current&&<p>{current.result_summary?.done||current.reason||current.error}</p>}
   {current?.result_summary?.issues&&<p className="warning">{current.result_summary.issues}</p>}
   {unknown&&<p role="alert">Прежняя отправка не подтверждена. Автоматического повтора нет. Откройте полный вид и проверьте чат и журнал.</p>}
   {(needsPlan||current?.state==='needs_user')&&<p role="alert">Работа ждёт вашего решения. Границы разрешения автоматически не расширяются.</p>}
   {snap.busy&&<button className="stop" disabled={snap.stopping} onClick={onStop}>{snap.stopping?'Останавливаю…':'Остановить'}</button>}
   {!snap.busy&&!snap.preview&&!needsPlan&&current&&current.state!=='draft'&&<button disabled={pending||lost} onClick={onNewTask}>Новая задача</button>}
  </section>
  {!snap.busy&&!snap.preview&&!needsPlan&&<section aria-label="Подготовить компактную задачу">
   <label htmlFor="compact-goal">Что нужно сделать?</label><textarea id="compact-goal" value={goal} maxLength={10000}
    disabled={!canCreate} onChange={e=>onGoal(e.target.value)}/>
   <button className="primary" disabled={!canCreate||!goal.trim()||!!prepareBlocked} onClick={onPrepare}>Подготовить задачу</button>
   {prepareBlocked&&<p className="reason">{prepareBlocked}</p>}
   <p className="muted">Подготовка ничего не отправляет. После одного согласия Bridge сам передаёт задания и результаты в пределах разрешённой задачи.</p>
  </section>}
  {children}
  {snap.connection&&snap.gpt_status!=='connected'&&<div className="actions">
   <button disabled={pending||snap.busy||lost||snap.connection.state==='connecting'} onClick={onConnect}>
    {snap.connection.state==='connecting'?'Подключаю GPT…':'Подключить GPT'}</button>
   {['login_required','not_ready'].includes(snap.connection.state)&&<button disabled={pending||snap.busy||lost} onClick={onLogin}>Открыть GPT для входа</button>}
  </div>}
  <div className="actions compact-secondary"><button disabled={!selected} onClick={onHistory}>История задач</button>
   <button onClick={onLogs}>Логи</button><button disabled={!current} onClick={onReport}>Скопировать отчёт</button></div>
 </section>;
}
