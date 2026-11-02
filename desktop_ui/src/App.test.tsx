// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {App,copyToClipboard} from './App';
afterEach(()=>{cleanup();delete window.pywebview;});
function bridge(snapshot:any){
 const calls:any[]=[];
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async(...args:any[])=>{
   calls.push([key,...args]);
   if(key==='get_snapshot')return {ok:true,data:snapshot};
   if(key==='get_events')return {ok:true,data:[]};
   if(key==='export_text')return {ok:true,data:{text:'FULL_REPORT_AND_LOGS'}};
   if(key==='prepare_task')snapshot.preview={preview_id:'p',goal:args[1],project:'fixture',chrome_session_id:'fake',test_cmd:'python check.py',allowed_paths:['result.txt'],dirty_paths:[],omissions:[],payload:'context'};
   if(key==='confirm_start'){snapshot.preview=null;snapshot.busy=true;}
   return {ok:true,data:{}};
 })});window.pywebview={api};return calls;
}
const state=()=>({selected:'demo',projects:[{id:'demo',name:'Пример',path:'fixture'}],tasks:[],busy:false,operation_id:'op',message:'Готово',fixture:true,mode:'fixture',live_send_armed:false,readiness:'fixture',backend_ok:true,default_goal:'Записать ready в result.txt и проверить результат'});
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
 expect(screen.getByText('Добавить копию')).toBeTruthy();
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
  expect(await screen.findByText('Отчёт с журналом скопирован')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('FULL_REPORT_AND_LOGS');
  fireEvent.click(screen.getByText('Логи'));
  fireEvent.click(screen.getByText('Скопировать все логи'));
  expect(await screen.findByText('Все логи скопированы')).toBeTruthy();
  expect(calls.filter(x=>x[0]==='export_text').map(x=>x[1])).toEqual(['report','logs']);
  expect(calls.filter(x=>['prepare_task','confirm_start'].includes(x[0]))).toHaveLength(0);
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
  {gpt_status:'blocked',cursor_status:'missing',gpt:/GPT: блокировка/,cursor:/Cursor: не найден/},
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


test('task consent separates planning from Cursor approval',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,planning_ready:true,readiness:'disarmed',readiness_blockers:['live_send_disarmed']};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Подготовить контекст'));
 const plan=await screen.findByText('Разрешить и запустить');
 expect(calls.some(x=>x[0]==='request_plan')).toBe(false);
 fireEvent.click(plan);
 await waitFor(()=>expect(calls.filter(x=>x[0]==='request_plan')).toHaveLength(1));
 expect(calls.find(x=>x[0]==='request_plan')[3]).toBe(true);
 expect(calls.some(x=>x[0]==='confirm_start'||x[0]==='approve_plan')).toBe(false);
});

test('received plan requires explicit approval, targeted to operation',async()=>{
 const s:any={...state(),fixture:false,can_request_plan:true,busy:true,
 task_permission:{stage:'awaiting_plan'},execution_plan:{id:'plan1',project:'fixture',summary:'Исправить файл',steps:['Изменить','Проверить'],files:['result.txt'],test_cmd:'python check.py'}};
 const calls=bridge(s);render(<App/>);
 expect(await screen.findByText('Исправить файл')).toBeTruthy();
 expect(calls.some(x=>x[0]==='approve_plan')).toBe(false);
 fireEvent.click(screen.getByText('Одобрить план и запустить'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='approve_plan'&&x[1]==='plan1'&&x[2]==='op'&&x[3]===true)).toBe(true));
});

test('connection retry is read-only, no planning consent',async()=>{
 const s:any={...state(),fixture:false,connection:{state:'failed',message:'CDP недоступен'}};
 const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Подключить GPT'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='ensure_connection')).toBe(true));
 expect(calls.some(x=>['request_plan','approve_plan','confirm_start'].includes(x[0]))).toBe(false);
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
