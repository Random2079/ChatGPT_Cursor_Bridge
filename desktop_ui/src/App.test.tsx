// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor,within} from '@testing-library/react';
import {App,copyToClipboard} from './App';
afterEach(()=>{cleanup();delete window.pywebview;localStorage.removeItem('bridge.compact');});
function bridge(snapshot:any){
 const calls:any[]=[];
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async(...args:any[])=>{
   calls.push([key,...args]);
   if(key==='get_snapshot')return {ok:true,data:snapshot};
   if(key==='get_events')return {ok:true,data:[]};
   if(key==='select_project'){snapshot.selected=args[0];snapshot.preview=null;}
   if(key==='choose_project_folder')return {ok:true,data:{path:'C:\\ExistingProject'}};
   if(key==='add_task')return {ok:true,data:{task_id:'saved-draft'}};
   if(key==='get_task')return {ok:true,data:{id:args[0],state:'draft',goal:'Saved task',project:'fixture',stages:[],reports:[]}};
   if(key==='archive_project'){const p=snapshot.projects.find((p:any)=>p.id===args[0]);p.archived=args[1];if(args[1])snapshot.selected='';}

   if(key==='copy_auto_transfer_diagnostics')return {ok:true,data:{text:'TRANSFER_REPORT'}};
   if(key==='export_text')return {ok:true,data:{text:'FULL_REPORT_AND_LOGS'}};
   if(key==='prepare_task')snapshot.preview={preview_id:'p',goal:args[1],project:'fixture',chrome_session_id:'fake',test_cmd:'python check.py',allowed_paths:['result.txt'],dirty_paths:[],omissions:[],payload:'context'};
   if(key==='confirm_start'){snapshot.preview=null;snapshot.busy=true;}
   return {ok:true,data:{}};
 })});window.pywebview={api};return calls;
}
const state=()=>({selected:'demo',projects:[{id:'demo',name:'Пример',path:'fixture'}],tasks:[],busy:false,operation_id:'op',message:'Готово',fixture:true,mode:'fixture',live_send_armed:false,readiness:'fixture',backend_ok:true,default_goal:'Записать ready в result.txt и проверить результат'});

test('auto transfer is a real chat entry, opening it never starts another workflow',async()=>{
 const calls=bridge(state());render(<App/>);
 const button=await screen.findByText('Автопередача');
 expect(calls.some(c=>c[0]==='get_auto_transfer_live_state')).toBe(false);
 fireEvent.click(button);
 expect(await screen.findByRole('dialog',{name:'Автопередача'})).toBeTruthy();
 await waitFor(()=>expect(calls.some(c=>c[0]==='get_auto_transfer_live_state')).toBe(true));
 expect(screen.queryByText(/Учебный прототип/)).toBeNull();
 expect(calls.some(c=>['prepare_task','request_plan','request_analysis','start_auto_transfer'].includes(c[0]))).toBe(false);
});

test('native mini entry opens one host view, never mounts another observer in the big window',async()=>{
 const calls=bridge({...state(),mini_window_available:true});render(<App/>);
 fireEvent.click(await screen.findByText('Автопередача'));
 await waitFor(()=>expect(calls.some(c=>c[0]==='open_transfer_window')).toBe(true));
 expect(screen.queryByRole('dialog',{name:'Автопередача'})).toBeNull();
 expect(calls.some(c=>['get_auto_transfer_live_state','list_auto_transfer_chats','start_acp_pair_live'].includes(c[0]))).toBe(false);
});

test('mini chat picker request opens existing selector backed by shared cache',async()=>{
 const calls=bridge({...state(),mini_window_available:true,transfer_selector_request:1});render(<App/>);
 await screen.findByRole('dialog',{name:'Автопередача'});
 await waitFor(()=>expect(calls.some(c=>c[0]==='get_transfer_window_state')).toBe(true));
 expect(calls.some(c=>c[0]==='get_auto_transfer_live_state')).toBe(false);
 expect(calls.some(c=>c[0].startsWith('start_'))).toBe(false);
});

test('compact workflow uses the same preparation and one host grant, never auto-starts on view change',async()=>{
 const s={...state(),fixture:false,mode:'real',can_request_plan:true,planning_ready:true,readiness:'disarmed'};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Компактно'));
 expect(screen.getByLabelText('Компактный режим')).toBeTruthy();
 expect(calls.some(c=>['request_plan','confirm_start','prepare_task'].includes(c[0]))).toBe(false);
 fireEvent.click(screen.getByText('Подготовить задачу'));
 const consent=await screen.findByLabelText('Подтверждение запуска');
 expect(within(consent).getByText(/fake/)).toBeTruthy();
 expect(within(consent).getByText('result.txt')).toBeTruthy();
 expect(calls.some(c=>c[0]==='request_plan')).toBe(false);
 const button=within(consent).getByText('Разрешить и запустить');fireEvent.click(button);fireEvent.click(button);
 await waitFor(()=>expect(calls.filter(c=>c[0]==='request_plan')).toHaveLength(1));
 expect(calls.find(c=>c[0]==='request_plan')?.slice(1)).toEqual(['p',expect.any(String),true]);
 expect(calls.some(c=>['confirm_start','request_analysis','execute','send'].includes(c[0]))).toBe(false);
});

test('compact preference is local; remount and toggle do not restart a running operation',async()=>{
 const s={...state(),busy:true};const calls=bridge(s);const first=render(<App/>);
 fireEvent.click(await screen.findByText('Компактно'));
 expect(localStorage.getItem('bridge.compact')).toBe('on');first.unmount();render(<App/>);
 expect(await screen.findByLabelText('Компактный режим')).toBeTruthy();
 fireEvent.click(screen.getByText('Остановить'));
 await waitFor(()=>expect(calls.some(c=>c[0]==='stop_task'&&c[1]==='op')).toBe(true));
 expect(calls.some(c=>['prepare_task','request_plan','confirm_start'].includes(c[0]))).toBe(false);
});

test('compact history and technical logs keep using the existing separate dialogs',async()=>{
 bridge(state());render(<App/>);fireEvent.click(await screen.findByText('Компактно'));
 expect(screen.queryByRole('dialog')).toBeNull();
 fireEvent.click(screen.getByText('История задач'));expect(screen.getByRole('dialog',{name:'История задач'})).toBeTruthy();
 fireEvent.keyDown(window,{key:'Escape'});fireEvent.click(screen.getByText('Логи'));
 expect(screen.getByRole('dialog',{name:'Технические логи'})).toBeTruthy();
});

test('compact view keeps uncertain launch disabled with the existing journal explanation',async()=>{
 const s={...state(),fixture:false,mode:'real',can_request_plan:true,planning_ready:false,readiness:'blocked',
  readiness_blockers:['r2_sessions_blocked'],blocked_send:{state:'uncertain',digest:'old',detail:'No replay'}};
 const calls=bridge(s);render(<App/>);fireEvent.click(await screen.findByText('Компактно'));
 fireEvent.click(screen.getByText('Подготовить задачу'));
 const button=await screen.findByText('Разрешить и запустить') as HTMLButtonElement;
 expect(button.disabled).toBe(true);expect(screen.getByText(/Автоматического повтора нет/)).toBeTruthy();
 expect(calls.some(c=>['request_plan','finish_checked_send','confirm_start'].includes(c[0]))).toBe(false);
});

test('compact preparation errors remain visible without dispatch',async()=>{
 const s=state();const calls:any[]=[];
 window.pywebview={api:{get_snapshot:async()=>({ok:true,data:s}),get_events:async()=>({ok:true,data:[]}),
  prepare_task:async()=>{calls.push('prepare');return {ok:false,data:null,error:{message:'Неверный контекст'}};}}};
 render(<App/>);fireEvent.click(await screen.findByText('Компактно'));fireEvent.click(screen.getByText('Подготовить задачу'));
 expect(await screen.findByText(/Неверный контекст/)).toBeTruthy();expect(calls).toEqual(['prepare']);
});

test('completed task review uses dedicated local RPC, not agent start or selected project launch',async()=>{
 const snapshot={...state(),fixture:false,mode:'real',task_id:'result-task',readiness:'disarmed'};
 const calls:any[]=[];
 const task={id:'result-task',project:'fixture',state:'complete',title:'Completed app',goal:'Review',stages:[],reports:[],
  result_app:{available:true,status:'idle',token:'exact-result-token',project:'C:/sandbox/projects/task-copy',message:'Откроется копия'}};
 window.pywebview={api:{
  get_snapshot:async()=>({ok:true,data:snapshot}),get_events:async()=>({ok:true,data:[]}),
  get_task:async()=>({ok:true,data:task}),
  open_result_app:async(...args:any[])=>{calls.push(['open_result_app',...args]);return {ok:true,data:{}};},
 }};
 render(<App/>);
 const button=await screen.findByText('Открыть результат');
 expect(calls).toHaveLength(0);
 fireEvent.click(button);
 await waitFor(()=>expect(calls).toEqual([['open_result_app','result-task','exact-result-token']]));
});
test('preparation and explicit confirmation are separate; no auto start',async()=>{
 const calls=bridge(state());render(<App/>);
 fireEvent.click(await screen.findByText('Начать работу'));
 const confirm=await screen.findByText('Подтвердить и запустить');
 expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(0);
 fireEvent.click(confirm);fireEvent.click(confirm);
 await waitFor(()=>expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(1));
 expect(await screen.findByText('Остановить')).toBeTruthy();
});
test('Stop targets current operation; logs remain separate',async()=>{
 const s={...state(),busy:true};const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Остановить'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='stop_task'&&x[1]==='op')).toBe(true));
 expect(screen.queryByRole('dialog')).toBeNull();
 fireEvent.click(screen.getByText('Логи'));expect(screen.getByRole('dialog')).toBeTruthy();
 fireEvent.keyDown(window,{key:'Escape'});expect(screen.queryByRole('dialog')).toBeNull();
});
test('text is escaped, not executable HTML',async()=>{
 const s={...state(),message:'<img src=x onerror=alert(1)>'};bridge(s);render(<App/>);
 expect(await screen.findByText(s.message)).toBeTruthy();expect(document.querySelector('img')).toBeNull();
});
test('real disarmed: no fixture slogans; launch disabled',async()=>{
 const s={...state(),fixture:false,mode:'real',live_send_armed:false,readiness:'disarmed',readiness_blockers:['live_send_disarmed'],default_goal:'Disposable hello only.',sandbox:true};
 bridge(s);render(<App/>);
 expect(await screen.findByText('Отправка агентам не разрешена')).toBeTruthy();
 expect(screen.queryByText('Тестовые агенты, без отправки')).toBeNull();
 fireEvent.click(await screen.findByText('Начать работу'));
 expect(await screen.findByText(/Live Send DISARMED/)).toBeTruthy();
 expect(screen.queryByText('Реальных отправок нет')).toBeNull();
 expect((screen.getByText('Нет разрешения на отправку') as HTMLButtonElement).disabled).toBe(true);
});
test('real ready: confirm enabled only when armed+ready',async()=>{
 const s={...state(),fixture:false,mode:'real',live_send_armed:true,readiness:'ready',readiness_blockers:[],default_goal:'Disposable hello only.',sandbox:true};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText('Реальный режим · Live Send готов')).toBeTruthy();
 fireEvent.click(await screen.findByText('Начать работу'));
 const btn=await screen.findByText('Подтвердить и запустить') as HTMLButtonElement;
 expect(btn.disabled).toBe(false);
 fireEvent.click(btn);
 await waitFor(()=>expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(1));
});
test('backend loss clears stale ready',async()=>{
 const s={...state(),fixture:false,mode:'real',live_send_armed:true,readiness:'ready',backend_ok:true,default_goal:'hi'};
 let fail=false;
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async()=>{
  if(key==='get_snapshot'){
   if(fail)throw Error('backend down');
   return {ok:true,data:s};
  }
  if(key==='get_events')return {ok:true,data:[]};
  return {ok:true,data:{}};
 })});
 window.pywebview={api};
 render(<App/>);
 expect(await screen.findByText('Реальный режим · Live Send готов')).toBeTruthy();
 fail=true;
 await waitFor(()=>expect(screen.getByText('Нет связи с backend')).toBeTruthy(),{timeout:2000});
 expect(screen.queryByText('Реальный режим · Live Send готов')).toBeNull();
});


test('missing bridge object clears previously ready status',async()=>{
 const s={...state(),fixture:false,mode:'real',live_send_armed:true,readiness:'ready'};
 bridge(s);render(<App/>);
 expect(await screen.findByText('Реальный режим · Live Send готов')).toBeTruthy();
 delete window.pywebview;
 await waitFor(()=>expect(screen.getByText('Нет связи с backend')).toBeTruthy(),{timeout:2000});
 expect(screen.queryByText('Реальный режим · Live Send готов')).toBeNull();
});


test('real disarmed displays verified Chrome and Stop only cancels current preparation',async()=>{
 const s={...state(),fixture:false,mode:'real',busy:true,readiness:'disarmed',live_send_armed:false,
   gpt_status:'connected',cursor_status:'available',can_add_projects:true,
   readiness_detail:{chat:{authorized:true,draft_chars:0}},message:'Собираю контекст. Отправок нет.'};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText(/GPT: подключён/)).toBeTruthy();
 expect(screen.getByText(/Cursor: доступен/)).toBeTruthy();
 expect(screen.getByText('Технические детали подключения')).toBeTruthy();
 expect((screen.getByText('+ Добавить проект') as HTMLButtonElement).disabled).toBe(true);
 expect(screen.getByText(/Сейчас выполняется задача. Добавить проект можно после/)).toBeTruthy();
 expect(screen.getByText('Отправка агентам не разрешена')).toBeTruthy();
 fireEvent.click(screen.getByText('Остановить'));
 await waitFor(()=>expect(calls.filter(x=>x[0]==='stop_task')).toHaveLength(1));
 expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(0);
});


test('report and full logs copy with one click without starting a task',async()=>{
 const writeText=vi.fn().mockResolvedValue(undefined);
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
 try{
  const calls=bridge(state());render(<App/>);
  fireEvent.click(await screen.findByText('Скопировать отчёт'));
  expect(await screen.findByText('Скопировано')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('TRANSFER_REPORT');
  expect(calls.filter(x=>x[0]==='copy_auto_transfer_diagnostics')).toHaveLength(1);
  fireEvent.click(screen.getByText('Отчёт по задаче'));
  expect(await screen.findByText('Отчёт с журналом скопирован')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('FULL_REPORT_AND_LOGS');
  fireEvent.click(screen.getByText('Логи'));
  fireEvent.click(screen.getByText('Скопировать все логи'));
  expect(await screen.findByText('Все логи скопированы')).toBeTruthy();
  expect(calls.filter(x=>x[0]==='export_text').map(x=>x[1])).toEqual(['report','logs']);
  expect(calls.filter(x=>['prepare_task','confirm_start'].includes(x[0]))).toHaveLength(0);
 }finally{delete (navigator as any).clipboard;}
});

test('copy answer button copies the agent answer with confirmation',async()=>{
 const writeText=vi.fn().mockResolvedValue(undefined);
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
 try{
  const calls=bridge(state());render(<App/>);
  fireEvent.click(await screen.findByText('Копировать ответ'));
  expect(await screen.findByText('Ответ скопирован ✓')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('FULL_REPORT_AND_LOGS');
  expect(calls.filter(x=>x[0]==='export_text').map(x=>x[1])).toEqual(['answer']);
 }finally{delete (navigator as any).clipboard;}
});

test('clipboard denied fallback restores focus and reports failure',async()=>{
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:vi.fn().mockRejectedValue(Error('denied'))}});
 const command=vi.fn().mockReturnValue(false);
 Object.defineProperty(document,'execCommand',{configurable:true,value:command});
 const input=document.createElement('input');document.body.appendChild(input);input.focus();
 try{
  await expect(copyToClipboard('report')).rejects.toThrow('Буфер обмена недоступен');
  expect(command).toHaveBeenCalledWith('copy');
  expect(document.activeElement).toBe(input);
  expect(document.querySelector('textarea')).toBeNull();
 }finally{input.remove();delete (navigator as any).clipboard;delete (document as any).execCommand;}
});


test('new task clears editor and adds a draft without prepare or confirm',async()=>{
 const calls=bridge(state());render(<App/>);
 fireEvent.click(await screen.findByText('+ Новая задача'));
 const field=screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement;
 expect(field.value).toBe('');
 fireEvent.change(field,{target:{value:'Исправить поиск новостей'}});
 fireEvent.click(screen.getByText('Добавить задачу'));
 await waitFor(()=>expect(calls.filter(x=>x[0]==='add_task')).toHaveLength(1));
 expect(calls.some(x=>['prepare_task','confirm_start'].includes(x[0]))).toBe(false);
});

test('history uses short title, full goal remains in tooltip',async()=>{
 const s={...state(),tasks:[{id:'old',title:'Проверка связки GPT → Cursor',goal:'VERY_LONG_MACHINE_PROTOCOL',state:'complete',project:'fixture'}]};
 bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('История задач (1)'));
 expect(await screen.findByText('Проверка связки GPT → Cursor')).toBeTruthy();
 expect(screen.queryByText('VERY_LONG_MACHINE_PROTOCOL')).toBeNull();
 expect(screen.getByTitle('VERY_LONG_MACHINE_PROTOCOL')).toBeTruthy();
});


test('late WebView injection waits without a false error and ready event opens projects',async()=>{
 delete window.pywebview;render(<App/>);
 expect(screen.getByText('Запускаю Bridge…')).toBeTruthy();
 expect(screen.queryByRole('alert')).toBeNull();
 await new Promise(resolve=>setTimeout(resolve,50));
 expect(screen.queryByRole('alert')).toBeNull();
 const calls=bridge(state());fireEvent(window,new Event('pywebviewready'));
 expect(await screen.findByText('Начать работу')).toBeTruthy();
 expect(screen.queryByRole('alert')).toBeNull();
 expect(calls.some(x=>['prepare_task','confirm_start'].includes(x[0]))).toBe(false);
});

test('first snapshot opens projects without waiting for event log',async()=>{
 let release:any;const delayed=new Promise(resolve=>{release=resolve;});
 const api:any={get_snapshot:vi.fn(async()=>({ok:true,data:state()})),get_events:vi.fn(()=>delayed)};
 window.pywebview={api};render(<App/>);
 expect(await screen.findByText('Начать работу')).toBeTruthy();
 expect(screen.queryByText('Запускаю Bridge…')).toBeNull();
 release({ok:true,data:[]});
});


test('host window is notified only after the first real backend snapshot',async()=>{
 delete window.pywebview;render(<App/>);
 const calls=bridge(state());
 expect(calls.filter(x=>x[0]==='ui_ready')).toHaveLength(0);
 fireEvent(window,new Event('pywebviewready'));
 expect(await screen.findByText('Начать работу')).toBeTruthy();
 await waitFor(()=>expect(calls.filter(x=>x[0]==='ui_ready')).toHaveLength(1));
 expect(calls.findIndex(x=>x[0]==='ui_ready')).toBeGreaterThan(calls.findIndex(x=>x[0]==='get_snapshot'));
 expect(calls.some(x=>x[0]==='confirm_start')).toBe(false);
});


test('connection statuses are human-readable and tech details stay collapsed',async()=>{
 const cases=[
  {gpt_status:'connected',cursor_status:'available',gpt:/GPT: подключён/,cursor:/Cursor: доступен/},
  {gpt_status:'cdp_ok_pin_pending',cursor_status:'missing',gpt:/GPT: CDP есть, pin не готов/,cursor:/Cursor: не найден/},
  {gpt_status:'disconnected',cursor_status:'needs_attention',gpt:/GPT: не подключён/,cursor:/Cursor: требуется внимание/},
  {gpt_status:'disconnected',cursor_status:'working',gpt:/GPT: не подключён/,cursor:/Cursor: работает/},
  {gpt_status:'disconnected',cursor_status:'missing',gpt:/GPT: не подключён/,cursor:/Cursor: не найден/},
 ];
 for(const c of cases){
  cleanup();
  const s={...state(),fixture:false,mode:'real',live_send_armed:false,readiness:'disarmed',
   gpt_status:c.gpt_status,cursor_status:c.cursor_status,readiness_blockers:['live_send_disarmed'],
   readiness_detail:{chat:{authorized:true,draft_chars:0},cdp:{cdp_ok:true},pin_open:false}};
  bridge(s);render(<App/>);
  expect(await screen.findByText(c.gpt)).toBeTruthy();
  expect(screen.getByText(c.cursor)).toBeTruthy();
  const row=document.querySelector('.connection-row');
  expect(row?.textContent||'').not.toMatch(/readiness|blockers|cdp_ok|gpt_status/);
  const details=screen.getByText('Технические детали подключения').closest('details') as HTMLDetailsElement;
  expect(details.open).toBe(false);
  fireEvent.click(screen.getByText('Технические детали подключения'));
  expect(details.open).toBe(true);
  expect(screen.getByText(/live_send_armed:/)).toBeTruthy();
 }
});

test('fixture mode labels statuses as test mode',async()=>{
 bridge(state());render(<App/>);
 expect(await screen.findByText(/GPT: тестовый режим/)).toBeTruthy();
 expect(screen.getByText(/Cursor: тестовый режим/)).toBeTruthy();
});

test('backend loss clears connected labels',async()=>{
 const s={...state(),fixture:false,mode:'real',live_send_armed:true,readiness:'ready',
  gpt_status:'connected',cursor_status:'available',backend_ok:true,default_goal:'hi'};
 let fail=false;
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async()=>{
  if(key==='get_snapshot'){
   if(fail)throw Error('backend down');
   return {ok:true,data:s};
  }
  if(key==='get_events')return {ok:true,data:[]};
  return {ok:true,data:{}};
 })});
 window.pywebview={api};
 render(<App/>);
 expect(await screen.findByText(/GPT: подключён/)).toBeTruthy();
 fail=true;
 await waitFor(()=>expect(screen.getByText(/GPT: нет связи/)).toBeTruthy(),{timeout:2000});
 expect(screen.getByText(/Cursor: нет связи/)).toBeTruthy();
 expect(screen.queryByText(/GPT: подключён/)).toBeNull();
});


test('blocked preview explains permission and refresh never authorizes or sends',async()=>{
 const s={...state(),fixture:false,readiness:'disarmed',live_send_armed:false,readiness_blockers:['live_send_disarmed']};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Начать работу'));
 expect(await screen.findByText(/Просмотр контекста сам по себе/)).toBeTruthy();
 fireEvent.click(screen.getByText('Проверить условия запуска'));
 await waitFor(()=>expect(calls.filter(x=>x[0]==='get_snapshot').length).toBeGreaterThan(1));
 expect(calls.some(x=>['confirm_start','arm_live_send','authorize_task'].includes(x[0]))).toBe(false);
});

test('wrong-project preview cannot start even when armed',async()=>{
 const s={...state(),fixture:false,readiness:'ready',live_send_armed:true,
 preview:{preview_id:'old-hello',project:'old-hello',goal:'old',allowed_paths:[],dirty_paths:[],omissions:[],payload:'',test_cmd:'python check.py'}};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText(/Выбран другой проект/)).toBeTruthy();
 expect((screen.getByText('Устраните причины блокировки') as HTMLButtonElement).disabled).toBe(true);
 expect(calls.some(x=>x[0]==='confirm_start')).toBe(false);
});

test('uncertain shows real journal action instead of only disarmed',async()=>{
 const s={...state(),fixture:false,readiness:'blocked',live_send_armed:false,readiness_blockers:['legacy_sessions_blocked','live_send_disarmed']};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Начать работу'));
 expect(await screen.findByText(/Результат предыдущей отправки/)).toBeTruthy();
 fireEvent.click(screen.getByText('Открыть журнал'));
 expect(await screen.findByText('Скопировать все логи')).toBeTruthy();
 expect(calls.some(x=>x[0]==='confirm_start')).toBe(false);
});


test('one grant is the existing permission control and does not add a second stop',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,planning_ready:true,readiness:'disarmed',readiness_blockers:['live_send_disarmed']};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Подготовить контекст'));
 const plan=await screen.findByText('Разрешить и запустить');
 expect(await screen.findByText(/одно разрешение/i)).toBeTruthy();
 expect(screen.queryByText('Одобрить план и запустить')).toBeNull();
 expect(screen.getByText('Отмена')).toBeTruthy();
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
 fireEvent.click(plan);
 await waitFor(()=>expect(calls.filter(x=>x[0]==='request_plan')).toHaveLength(1));
 expect(calls.find(x=>x[0]==='request_plan')[3]).toBe(true);
 expect(calls.some(x=>x[0]==='confirm_start'||x[0]==='approve_plan')).toBe(false);
});

test('a plan outside the grant reuses the existing decision and Stop',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,busy:true,
 task_permission:{stage:'awaiting_plan'},execution_plan:{id:'plan1',project:'fixture',summary:'Исправить файл',steps:['Изменить','Проверить'],files:['result.txt'],test_cmd:'python check.py',owner_reason:'Крупное изменение плана. Нужно новое решение владельца.'}};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText('Исправить файл')).toBeTruthy();
 expect(screen.getByRole('alert').textContent).toMatch(/Крупное изменение/);
 expect(screen.getByText('Остановить')).toBeTruthy();
 expect(calls.some(x=>x[0]==='approve_plan')).toBe(false);
 fireEvent.click(screen.getByText('Одобрить план и запустить'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='approve_plan'&&x[1]==='plan1'&&x[2]==='op'&&x[3]===true)).toBe(true));
});

test('connection retry is read-only, no planning consent',async()=>{
 const s:any={...state(),fixture:false,gpt_status:'disconnected',connection:{state:'failed',message:'CDP недоступен'}};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Подключить GPT'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='ensure_connection')).toBe(true));
 expect(calls.some(x=>['request_plan','approve_plan','confirm_start'].includes(x[0]))).toBe(false);
});

test('connected GPT hides connect button and keeps journal block separate',async()=>{
 const s:any={...state(),fixture:false,gpt_status:'connected',cursor_status:'available',
  readiness:'blocked',live_send_armed:false,
  readiness_blockers:['legacy_sessions_blocked','live_send_disarmed'],
  connection:{state:'connected',message:'GPT подключён в фоне. Отправок не было.'}};
 bridge(s);render(<App/>);
 expect(await screen.findByText('GPT: подключён')).toBeTruthy();
 expect(screen.getByText('GPT подключён.')).toBeTruthy();
 expect(screen.queryByText('Подключить GPT')).toBeNull();
 expect(screen.getByText(/блокировка \(uncertain\/pending\)/)).toBeTruthy();
});


test('disarmed alone allows explicit consent; an additional blocker does not',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,planning_ready:false,readiness:'blocked',readiness_blockers:['live_send_disarmed','legacy_sessions_blocked']};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Подготовить контекст'));
 const start=await screen.findByText('Разрешить и запустить') as HTMLButtonElement;
 expect(start.disabled).toBe(true);
 expect(screen.getByText(/Результат предыдущей отправки не подтверждён/)).toBeTruthy();
 expect(screen.getByText('Открыть журнал')).toBeTruthy();
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
});


test('product home does not silently select or edit a demo hello',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,selected:'',default_goal:'',
 projects:[{id:'hello',name:'hello_old',path:'hello',demo:true}],tasks:[],can_add_projects:true};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText('Подключите проект')).toBeTruthy();
 expect((screen.getByText('+ Новая задача') as HTMLButtonElement).disabled).toBe(true);
 expect(screen.queryByLabelText('Что нужно сделать?')).toBeNull();
 expect(screen.getByText('Демонстрационные тесты')).toBeTruthy();
 fireEvent.click(screen.getAllByText('+ Добавить проект')[0]);
 await waitFor(()=>expect(calls.some(x=>x[0]==='choose_project_folder')).toBe(true));
 expect(calls.some(x=>['prepare_task','request_plan'].includes(x[0]))).toBe(false);
});

test('switching projects saves typed draft to original project and clears new editor',async()=>{
 const s:any={...state(),user_projects_only:true,default_goal:'',projects:[
 {id:'demo',name:'Project A',path:'fixture'},{id:'B',name:'Project B',path:'second'}]};
 const calls=bridge(s);render(<App/>);
 const field=await screen.findByLabelText('Что нужно сделать?');
 fireEvent.change(field,{target:{value:'Task only for A'}});
 fireEvent.click(screen.getByRole('button',{name:/Project B/}));
 await waitFor(()=>expect(calls.some(x=>x[0]==='select_project'&&x[1]==='B')).toBe(true));
 expect(calls.some(x=>x[0]==='add_task'&&x[1]==='demo'&&x[2]==='Task only for A')).toBe(true);
 await waitFor(()=>expect((screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement).value).toBe(''));
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
});

test('archive projects hides only the entry and offers restore',async()=>{
 const s:any={...state(),user_projects_only:true,default_goal:''};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Убрать проект в архив'));
 expect(await screen.findByText('Восстановить проект')).toBeTruthy();
 expect(calls.some(x=>x[0]==='archive_project'&&x[1]==='demo'&&x[2]===true)).toBe(true);
 expect(calls.some(x=>x[0]==='delete_project')).toBe(false);
});

test('product preview names exact project and preserves saved task before preparation',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,can_request_plan:true,planning_ready:true,
 default_goal:'',readiness:'disarmed',readiness_blockers:['live_send_disarmed']};
 const calls=bridge(s);render(<App/>);
 fireEvent.change(await screen.findByLabelText('Что нужно сделать?'),{target:{value:'Fix selected project'}});
 fireEvent.click(screen.getByText('Подготовить контекст'));
 expect(await screen.findByText('Изменения будут в проекте')).toBeTruthy();
 expect(calls.find(x=>x[0]==='prepare_task').slice(1)).toEqual(['demo','Fix selected project','saved-draft']);
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
});


test('new product task stays clean and can prepare without a forced save step',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,can_request_plan:true,planning_ready:true,default_goal:''};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('+ Новая задача'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='begin_task'&&x[1]==='demo')).toBe(true));
 expect(await screen.findByText('Подготовить контекст')).toBeTruthy();
 expect(screen.getByText('Сохранить черновик')).toBeTruthy();
 expect((screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement).value).toBe('');
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
});


test('action error stays readable across healthy background polls',async()=>{
 const s:any={...state(),can_add_projects:true};
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async()=>{
  if(key==='get_snapshot')return {ok:true,data:s};
  if(key==='get_events')return {ok:true,data:[]};
  if(key==='choose_project_folder')return {ok:false,error:{message:'Папка недоступна'}};
  return {ok:true,data:{}};
 })});window.pywebview={api};render(<App/>);
 fireEvent.click(await screen.findByText('+ Добавить проект'));
 expect(await screen.findByRole('alert')).toBeTruthy();
 await new Promise(resolve=>setTimeout(resolve,650));
 expect(screen.getByRole('alert').textContent).toContain('Папка недоступна');
});


test('editor waits for new-task RPC and keeps text entered afterwards',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,can_request_plan:true,planning_ready:true,default_goal:''};
 let finish:any;
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async()=>{
  if(key==='get_snapshot')return {ok:true,data:s};
  if(key==='get_events')return {ok:true,data:[]};
  if(key==='begin_task')return await new Promise(resolve=>{finish=()=>resolve({ok:true,data:{}});});
  return {ok:true,data:{}};
 })});window.pywebview={api};render(<App/>);
 fireEvent.click(await screen.findByText('+ Новая задача'));
 await waitFor(()=>expect(finish).toBeTruthy());
 expect((screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement).disabled).toBe(true);
 finish();
 await waitFor(()=>expect((screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement).disabled).toBe(false));
 fireEvent.change(screen.getByLabelText('Что нужно сделать?'),{target:{value:'Keep this new task'}});
 await new Promise(resolve=>setTimeout(resolve,650));
 expect((screen.getByLabelText('Что нужно сделать?') as HTMLTextAreaElement).value).toBe('Keep this new task');
});


test('login window is an explicit user action without task permission',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,connection:{state:'login_required',message:'Войдите в GPT'}};
 const calls=bridge(s);render(<App/>);
 const open=await screen.findByText('Открыть GPT для входа');
 expect(calls.some(x=>x[0]==='open_gpt_login')).toBe(false);
 fireEvent.click(open);
 await waitFor(()=>expect(calls.some(x=>x[0]==='open_gpt_login')).toBe(true));
 expect(calls.some(x=>x[0]==='request_plan'||x[0]==='confirm_start')).toBe(false);
});

test('tasks from another work copy stay under one logical project and focus is remembered',async()=>{
 const s:any={...state(),projects:[{id:'demo',name:'Проект',path:'copy-a',project_id:'original'}],
  tasks:[{id:'task-b',title:'Задача из второй копии',goal:'Fix B',state:'draft',project:'copy-b',project_id:'original'}]};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('История задач (1)'));
 fireEvent.click(await screen.findByText('Задача из второй копии'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='focus_task'&&x[1]==='task-b')).toBe(true));
});

test('manual review retires only old attempt and never starts or sends',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,planning_ready:false,readiness:'blocked',
 readiness_blockers:['r2_sessions_blocked'],blocked_send:{state:'uncertain',digest:'old',detail:'TXT attach not confirmed'},
 preview:{preview_id:'p',project:'fixture',goal:'New task',test_cmd:'python check.py',allowed_paths:[],dirty_paths:[],omissions:[],payload:'context'}};
 const calls=bridge(s);vi.spyOn(window,'confirm').mockReturnValue(false);render(<App/>);
 const button=await screen.findByText('Чат проверен — завершить старую попытку');
 fireEvent.click(button);
 expect(calls.some(x=>x[0]==='finish_checked_send')).toBe(false);
 vi.mocked(window.confirm).mockReturnValue(true);fireEvent.click(button);
 await waitFor(()=>expect(calls.some(x=>x[0]==='finish_checked_send'&&x[1]==='old'&&x[2]===true)).toBe(true));
 expect(calls.some(x=>['request_plan','confirm_start'].includes(x[0]))).toBe(false);
 vi.mocked(window.confirm).mockRestore();
});

test('accepting a result is explicit and only stores an internal base, never sends',async()=>{
 const s:any={...state(),task_id:'finished'};
 const accepted=vi.fn(async()=>({ok:true,data:{operation_id:'accept'}}));
 window.pywebview={api:{
  get_snapshot:vi.fn(async()=>({ok:true,data:s})),
  get_events:vi.fn(async()=>({ok:true,data:[]})),
  get_task:vi.fn(async()=>({ok:true,data:{id:'finished',state:'complete',project:'fixture',
    title:'Done',goal:'Goal',can_accept_result:true,stages:[],reports:[]}})),
  ui_ready:vi.fn(async()=>({ok:true,data:{}})),accept_task_result:accepted}};
 vi.spyOn(window,'confirm').mockReturnValue(false);render(<App/>);
 const button=await screen.findByText('Принять для следующих задач');
 expect(accepted).not.toHaveBeenCalled();
 fireEvent.click(button);expect(accepted).not.toHaveBeenCalled();
 vi.mocked(window.confirm).mockReturnValue(true);fireEvent.click(button);
 await waitFor(()=>expect(accepted).toHaveBeenCalledWith('finished',true));
 vi.mocked(window.confirm).mockRestore();
});

function addBridge(s:any,folder='C:\\Work\\NewApp'){
 const calls:any[]=[];
 window.pywebview={api:new Proxy({},{get:(_,key:string)=>vi.fn(async(...args:any[])=>{
  calls.push([key,...args]);
  if(key==='get_snapshot')return {ok:true,data:s};
  if(key==='get_events')return {ok:true,data:[]};
  if(key==='choose_project_folder')return {ok:true,data:{path:folder}};
  if(key==='add_local_project'){Object.assign(s,{busy:true,operation_id:'add-op',message:'Готовлю disposable-копию проекта.'});return {ok:true,data:{operation_id:'add-op'}};}
  return {ok:true,data:{}};
 })}) as any};
 return calls;
}
const home=()=>({...state(),fixture:false,user_projects_only:true,can_add_projects:true,selected:'',default_goal:'',
 projects:[{id:'hello',name:'hello',path:'hello',demo:true}],tasks:[]});

test('one click adds a Windows folder as a separate project and reports success',async()=>{
 const s:any=home();const calls=addBridge(s);render(<App/>);
 expect(await screen.findByText('Подключите проект')).toBeTruthy();
 fireEvent.click(screen.getAllByText('+ Добавить проект')[0]);
 await waitFor(()=>expect(calls.some(x=>x[0]==='add_local_project'&&x[1]==='C:\\Work\\NewApp')).toBe(true));
 expect(await screen.findByText(/Создаю рабочую копию: C:\\Work\\NewApp/)).toBeTruthy();
 Object.assign(s,{busy:false,selected:'new',message:'Подключён проект «NewApp».',
  projects:[...s.projects,{id:'new',name:'NewApp',path:'copy',source_origin:'C:\\Work\\NewApp'}]});
 expect(await screen.findByText(/Проект «NewApp» подключён и выбран/)).toBeTruthy();
 expect(screen.getByLabelText('Что нужно сделать?')).toBeTruthy();
 expect((screen.getByText('+ Новая задача') as HTMLButtonElement).disabled).toBe(false);
 expect(calls.filter(x=>x[0]==='add_local_project')).toHaveLength(1);
 expect(calls.some(x=>['prepare_task','request_plan','confirm_start'].includes(x[0]))).toBe(false);
});

test('failed copy and empty manual path are explained next to the add button',async()=>{
 const s:any=home();const calls=addBridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Указать путь вручную'));
 fireEvent.click(screen.getByText('Добавить по пути'));
 expect((await screen.findByRole('alert')).textContent).toContain('Укажите путь к папке проекта');
 expect(calls.some(x=>x[0]==='add_local_project')).toBe(false);
 fireEvent.change(screen.getByLabelText('Путь к папке проекта'),{target:{value:'C:\\Missing'}});
 fireEvent.click(screen.getByText('Добавить по пути'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='add_local_project'&&x[1]==='C:\\Missing')).toBe(true));
 Object.assign(s,{busy:false,message:'Нужна существующая локальная папка проекта'});
 await waitFor(()=>expect(screen.getByRole('alert').textContent).toContain('Нужна существующая локальная папка проекта'));
 expect((screen.getAllByText('+ Добавить проект')[0] as HTMLButtonElement).disabled).toBe(false);
});

test('prepared launch blocks adding with a visible reason and a cancel action',async()=>{
 const s:any={...state(),fixture:false,user_projects_only:true,can_add_projects:true,can_request_plan:true,
  preview:{preview_id:'p',project:'fixture',goal:'Old',test_cmd:'python check.py',allowed_paths:[],dirty_paths:[],omissions:[],payload:'ctx'}};
 const calls=bridge(s);render(<App/>);
 const add=await screen.findByText('+ Добавить проект') as HTMLButtonElement;
 expect(add.disabled).toBe(true);
 expect(screen.getByText(/Подготовлен запуск задачи/)).toBeTruthy();
 expect(screen.getByText(/«\+ Новая задача»: Сначала разрешите или отмените/)).toBeTruthy();
 fireEvent.click(screen.getByText('Отменить подготовленный запуск'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='stop_task'&&x[1]==='op')).toBe(true));
 expect(calls.some(x=>['request_plan','confirm_start','add_local_project'].includes(x[0]))).toBe(false);
});

test('task history opens separately and the task opens on the main screen',async()=>{
 const s={...state(),tasks:[{id:'t1',title:'Старая задача',goal:'G',state:'complete',project:'fixture'}]};
 const calls=bridge(s);render(<App/>);
 await screen.findByText('Начать работу');
 expect(screen.queryByText('Старая задача')).toBeNull();
 expect(screen.getByRole('list',{name:'Шаги'}).textContent).toContain('Задача');
 fireEvent.click(screen.getByText('История задач (1)'));
 fireEvent.click(within(screen.getByRole('dialog',{name:'История задач'})).getByText('Старая задача'));
 expect(screen.queryByRole('dialog')).toBeNull();
 await waitFor(()=>expect(calls.some(x=>x[0]==='focus_task'&&x[1]==='t1')).toBe(true));
 expect(calls.some(x=>['prepare_task','confirm_start'].includes(x[0]))).toBe(false);
});
