// @vitest-environment jsdom
import React from 'react';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,expect,test,vi} from 'vitest';
import {ProjectContext} from './ProjectContext';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

const ORIGINAL='a0000000-0000-4000-8000-000000000066';
const CREATED='a0000000-0000-4000-8000-000000000099';
const MODEL='deepseek-v41-flash-1017[reasoning_effort=high]';

const session=(overrides:Record<string,unknown>={})=>({
 alias:'BridgeCursor',provider:'cursor_acp',session_id:ORIGINAL,project_id:'p1',project_name:'Bridge',
 active:true,observation:null,compactions:{count:7,last_at:1797577300,source:'cursor_acp_store',reliability:'confirmed'},
 model:MODEL,mode:'agent',transfer_state:'idle',transfer_available:true,previous_session_id:'',rollback_available:false,
 ...overrides,
});

function catalogue(row:Record<string,unknown>){
 return {
  handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[],
  sessions:[row],quotas:{codex:null,cursor:null},preferred_alias:'BridgeCursor',selected_session:null,
 };
}

function mounted(row=session()){
 const calls:string[][]=[];
 const call=vi.fn(async(method:string,...args:unknown[])=>{
  calls.push([method,...args.map(String)]);
  if(method==='get_context_sessions')return catalogue(row);
  if(method==='transfer_cursor_cli_acp_session')return {
   status:'activated',confirmed:true,alias:'BridgeCursor',project_id:'p1',
   previous_session_id:ORIGINAL,new_session_id:CREATED,model:MODEL,mode:'agent',
   operation_id:'op-1',reason:'',return_delivery:'queued',
  };
  if(method==='rollback_cursor_cli_acp_session')return {
   status:'rolled_back',alias:'BridgeCursor',active_session_id:ORIGINAL,reason:'',
  };
  return {handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[]};
 });
 return {call,calls};
}

test('primary transfer button calls backend without asking for a session id',async()=>{
 const {call,calls}=mounted();
 render(<ProjectContext projectId="p1" call={call}/>);
 const button=await screen.findByRole('button',{name:'Перейти в новую сессию'});
 expect((button as HTMLButtonElement).disabled).toBe(false);
 fireEvent.click(button);
 await screen.findByText(/Контекст перенесён/);
 const transfer=calls.find(([method])=>method==='transfer_cursor_cli_acp_session');
 expect(transfer?.slice(0,3)).toEqual(['transfer_cursor_cli_acp_session','BridgeCursor',ORIGINAL]);
 expect(transfer?.at(-1)).toBe('');
 expect(calls.some(([method])=>method==='multi_agent_handoff')).toBe(false);
});

test('compaction count is informational and never shown as a limit',async()=>{
 const {call}=mounted();
 render(<ProjectContext projectId="p1" call={call}/>);
 const count=await screen.findByText('7',{selector:'.context-count'});
 expect(count.textContent).toBe('7');
 expect(document.body.textContent).not.toContain('7 / 3');
 expect(document.body.textContent).not.toMatch(/Рекомендуется подготовить перенос/);
 expect(document.body.textContent).not.toMatch(/превыш/i);
 expect(document.body.textContent).toMatch(/справочно/);
});

test('shows running state, blocks a second click and keeps navigation usable',async()=>{
 const row=session();
 let release:(value:unknown)=>void=()=>{};
 const call=vi.fn((method:string,..._args:unknown[])=>{
  if(method==='get_context_sessions')return Promise.resolve(catalogue(row));
  if(method==='transfer_cursor_cli_acp_session')return new Promise(resolve=>{release=resolve;});
  return Promise.resolve({handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[]});
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 const busy=await screen.findByRole('button',{name:'Создаю новую сессию…'});
 expect((busy as HTMLButtonElement).disabled).toBe(true);
 expect((screen.getByRole('button',{name:'Подготовить перенос'}) as HTMLButtonElement).disabled).toBe(false);
 expect(screen.queryByRole('dialog')).toBeNull();
 expect(screen.getByRole('button',{name:'Обновить контекст'})).toBeTruthy();
 release({status:'activated',confirmed:true,previous_session_id:ORIGINAL,new_session_id:CREATED,
  model:MODEL,mode:'agent',return_delivery:'queued'});
 await screen.findByText(/Контекст перенесён/);
});

test('success refreshes only the transferred agent and offers rollback',async()=>{
 const {call,calls}=mounted();
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 await screen.findByText(/Контекст перенесён/);
 expect(screen.getByText(CREATED)).toBeTruthy();
 expect(calls.filter(([method])=>method==='get_context_sessions').length).toBeGreaterThan(1);
 expect(screen.getByRole('button',{name:/Вернуться к предыдущей сессии/})).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Вернуться к предыдущей сессии/}));
 expect(document.body.textContent).toMatch(/история сохраняется/i);
});

test('rollback asks for a short inline confirmation before calling the backend',async()=>{
 const {call,calls}=mounted(session({previous_session_id:ORIGINAL,rollback_available:true}));
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 await screen.findByText(/Контекст перенесён/);
 fireEvent.click(screen.getByRole('button',{name:/Вернуться к предыдущей сессии/}));
 expect(calls.some(([method])=>method==='rollback_cursor_cli_acp_session')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Подтвердить возврат'}));
 await waitFor(()=>expect(calls.some(([method])=>method==='rollback_cursor_cli_acp_session')).toBe(true));
 const rollback=calls.find(([method])=>method==='rollback_cursor_cli_acp_session');
 expect(rollback).toEqual(['rollback_cursor_cli_acp_session','BridgeCursor',CREATED]);
});

test('backend failure shows the reason and keeps the card',async()=>{
 const row=session();
 const call=vi.fn(async (method:string)=>{
  if(method==='get_context_sessions')return catalogue(row);
  if(method==='transfer_cursor_cli_acp_session')return {
   status:'failed',confirmed:false,reason:'Настройки исполнителя изменились во время переноса',
   previous_session_id:ORIGINAL,new_session_id:'',return_delivery:'not_successful',
  };
  return {handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[]};
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 const alert=await screen.findByRole('alert');
 expect(alert.textContent).toMatch(/Настройки исполнителя изменились/);
 expect(document.body.textContent).toContain(ORIGINAL);
 expect(screen.queryByText(/Контекст перенесён/)).toBeNull();
});

test('incomplete context explains what is missing and does not start',async()=>{
 const row=session();
 const call=vi.fn(async (method:string)=>{
  if(method==='get_context_sessions')return catalogue(row);
  if(method==='transfer_cursor_cli_acp_session')return {
   status:'refused',confirmed:false,reason:'Контекст переноса неполный: переключение не выполнялось',
   previous_session_id:ORIGINAL,new_session_id:'',
  };
  return {handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[]};
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 const alert=await screen.findByRole('alert');
 expect(alert.textContent).toMatch(/неполн/i);
});

test('failure keeps a retry action so the owner can refresh and try again',async()=>{
 const row=session();
 const call=vi.fn(async (method:string)=>{
  if(method==='get_context_sessions')return catalogue(row);
  if(method==='transfer_cursor_cli_acp_session')return {
   status:'failed',confirmed:false,reason:'Настройки исполнителя изменились во время переноса',
   previous_session_id:ORIGINAL,new_session_id:'',return_delivery:'not_successful',
  };
  return {handoff:'Локальная сводка',unfinished_ids:[],incomplete:false,observations:[],sources:[]};
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Перейти в новую сессию'}));
 await screen.findByRole('alert');
 expect(screen.getByRole('button',{name:'Перейти в новую сессию'})).toBeTruthy();
});

test('unsupported or busy agents explain why transfer is unavailable',async()=>{
 const codex=session({alias:'Main',provider:'codex',session_id:'one',transfer_available:false});
 const first=mounted(codex);
 render(<ProjectContext projectId="p1" call={first.call}/>);
 await screen.findByRole('heading',{name:/Codex/});
 expect(screen.queryByRole('button',{name:'Перейти в новую сессию'})).toBeNull();
 expect(document.body.textContent).toMatch(/только для CursorCLI/i);

 cleanup();
 const busy=mounted(session({transfer_state:'running',transfer_available:false}));
 render(<ProjectContext projectId="p1" call={busy.call}/>);
 await screen.findByRole('heading',{name:/CursorCLI/});
 const blocked=screen.getByRole('button',{name:/Создаю новую сессию|Перейти в новую сессию/});
 expect((blocked as HTMLButtonElement).disabled).toBe(true);
});

test('prepare handoff stays available as a secondary action',async()=>{
 const {call}=mounted();
 render(<ProjectContext projectId="p1" call={call}/>);
 expect(await screen.findByRole('button',{name:'Подготовить перенос'})).toBeTruthy();
});

test('owner notes stay optional in the details block',async()=>{
 const {call,calls}=mounted();
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByRole('button',{name:'Перейти в новую сессию'});
 fireEvent.click(screen.getByText('Добавить решения и прогресс'));
 fireEvent.change(screen.getByLabelText('Решения и прогресс'),{target:{value:'Держать M4'}});
 fireEvent.click(screen.getByRole('button',{name:'Перейти в новую сессию'}));
 await screen.findByText(/Контекст перенесён/);
 const transfer=calls.find(([method])=>method==='transfer_cursor_cli_acp_session');
 expect(transfer?.at(-1)).toBe('Держать M4');
});
