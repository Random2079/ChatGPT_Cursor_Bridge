// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {TransferMini} from './TransferMini';

test('shows why return is unavailable and distinguishes owner-confirmed manual delivery',async()=>{
 const item={task_id:'manual-result',status:'answered',title:'Ручной перенос',
  gpt_return_status:'archived',gpt_return_detail:'manually_delivered'};
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'?{items:[item]}:
  method==='get_transfer_window_state'?{...state(),
   gpt_return:{armed:true,pending:1,relay_health:'discovery_restore_failed'}}:{});
 render(<TransferMini call={call}/>);
 expect(await screen.findByText(/Автовозврат недоступен.*не удалось восстановить файл/)).toBeTruthy();
 expect(await screen.findByText('Результат перенесён вручную')).toBeTruthy();
 expect(screen.queryByText('Ответ доставлен')).toBeNull();
});

test('shows why a captured command was not routed',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'
  ?{...state(),extension:{...state().extension,last_issue:{id:128,reason:'recipient_not_selected',state:'captured'}}}
  :{items:[]});
 render(<TransferMini call={call}/>);
 expect(await screen.findByText(/Команда №128.*выберите исполнителя/i)).toBeTruthy();
});
afterEach(()=>{cleanup();vi.useRealTimers();Object.defineProperty(window,'innerWidth',{configurable:true,value:1024});Object.defineProperty(window,'innerHeight',{configurable:true,value:768});});

function setView(width:number,height:number){
 Object.defineProperty(window,'innerWidth',{configurable:true,value:width});
 Object.defineProperty(window,'innerHeight',{configurable:true,value:height});
 window.dispatchEvent(new Event('resize'));
}

const state=()=>({state:'watching',transfer_source:'extension',extension:{installed:true,recording:true,pin_match:true,captured:0},
 cursor_transport:'cdp',automatic_send:{mode:'disarmed',detail:'Автоотправка выключена'},
 multi_agents:{agents:[]},mini_size:[450,560]});

test('mini header opens context without a selected project and restores the inspected session on remount',async()=>{
 let selection:string|null=null;
 const session=(alias:string,provider:string)=>({alias,provider,session_id:alias,active:true,
  project_id:'p',project_name:'Bridge',observation:null,compactions:null});
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='set_context_view_selection')selection=args[1];
  if(method==='get_context_sessions')return {
   selected_session:selection,preferred_alias:'Dev',sessions:[session('Codex','codex'),session('Dev','cursor_acp')],
   quotas:{codex:null,cursor:null}};
  return method==='get_transfer_window_state'?state():{items:[]};
 });
 const open=()=>{
  const header=screen.getByRole('banner');
  expect(within(header).getByRole('button',{name:'Настройки'})).toBeTruthy();
  fireEvent.click(within(header).getByRole('button',{name:'Контекст'}));
 };
 const view=render(<TransferMini call={call}/>);
 open();
 expect(await screen.findByRole('heading',{name:'CursorCLI · Dev'})).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Codex/}));
 expect(await screen.findByRole('heading',{name:'Codex'})).toBeTruthy();
 expect(screen.getByRole('button',{name:/STOP/})).toBeTruthy();
 expect(document.querySelector('.mini-context-page')).toBeTruthy();
 fireEvent.click(within(screen.getByRole('banner')).getByRole('button',{name:'Назад'}));
 expect(within(screen.getByRole('banner')).getByRole('button',{name:'Контекст'})).toBeTruthy();
 view.unmount();
 render(<TransferMini call={call}/>);
 open();
 expect(await screen.findByRole('heading',{name:'Codex'})).toBeTruthy();
 expect(call).not.toHaveBeenCalledWith('multi_agent_handoff',expect.anything());
});

test('mini context prepares a handoff from the registered session project without a selected window project',async()=>{
 const session={alias:'BridgeCursor',provider:'cursor_acp',session_id:'live',active:true,
  project_id:'bridge-repo',project_name:'ChatGPT_Cursor_Bridge',observation:null,compactions:null};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='get_context_sessions')return {preferred_alias:'BridgeCursor',sessions:[session],quotas:{codex:null,cursor:null}};
  if(method==='multi_agent_handoff')return {project_id:args[0],handoff:'Локальная сводка BridgeCursor',
   unfinished_ids:[],incomplete:false,observations:[],sessions:[session],quotas:{codex:null,cursor:null}};
  return method==='get_transfer_window_state'?state():{items:[]};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(within(screen.getByRole('banner')).getByRole('button',{name:'Контекст'}));
 expect(await screen.findByRole('heading',{name:'CursorCLI · BridgeCursor'})).toBeTruthy();
 expect(screen.queryByText('Сводка доступна для проектов, открытых в Bridge.')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Подготовить перенос'}));
 expect(await screen.findByText(/Локальная сводка BridgeCursor/)).toBeTruthy();
 expect(call).toHaveBeenCalledWith('multi_agent_handoff','bridge-repo');
});

test('home shows queued return and technical history uses the final return reason',async()=>{
 const rows={items:[{task_id:'reply',status:'answered',detail:'gpt_return_queued',
  gpt_return_status:'not_attempted',gpt_return_detail:'insert_trusted_edit_changed',title:'CLI answer'}]};
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'
  ?rows:{...state(),gpt_return:{pending:2,sending:0}});
 render(<TransferMini call={call}/>);
 await screen.findByText('Ожидает доставки в GPT');
 expect(screen.getByText('В очереди: 2')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'История'}));
 fireEvent.click(await screen.findByRole('button',{name:/CLI answer/}));
 expect(screen.getByText('gpt_return_status')).toBeTruthy();
 expect(screen.getByText('insert_trusted_edit_changed')).toBeTruthy();
 expect(screen.queryByText('gpt_return_queued')).toBeNull();
});

test('Logs exports technical return diagnostics to the clipboard',async()=>{
 const previous=Object.getOwnPropertyDescriptor(navigator,'clipboard');
 const writeText=vi.fn(async()=>{});
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
 try{
  const call=vi.fn(async(method:string)=>method==='copy_auto_transfer_diagnostics'
   ?{text:'return_ack wait_ms=50'}:method==='list_multi_agent_history'?{items:[]}:state());
  render(<TransferMini call={call}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Логи'}));
  fireEvent.click(await screen.findByRole('button',{name:'Скопировать технические логи'}));
  await waitFor(()=>expect(writeText).toHaveBeenCalledWith('return_ack wait_ms=50'));
  expect(await screen.findByText('Логи скопированы')).toBeTruthy();
 }finally{
  if(previous)Object.defineProperty(navigator,'clipboard',previous);
  else Reflect.deleteProperty(navigator,'clipboard');
 }
});

test('Logs copies the route of a refusal with no task in history',async()=>{
 const previous=Object.getOwnPropertyDescriptor(navigator,'clipboard');
 const writeText=vi.fn(async()=>{});
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
 const route={events:[{response_id:'fallback-turn-0',at_ms:1760000000000,
  reason:'no_streaming_seen'}],inbox:[],tasks:{},returns:[]};
 try{
  const call=vi.fn(async(method:string)=>method==='get_capture_route'?route:
   method==='list_multi_agent_history'?{items:[]}:state());
  render(<TransferMini call={call}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Логи'}));
  fireEvent.click(await screen.findByRole('button',{name:'Скопировать маршрут fallback-turn-0'}));
  await waitFor(()=>expect(writeText).toHaveBeenCalledWith(JSON.stringify(route,null,2)));
  expect(call).toHaveBeenCalledWith('get_capture_route','fallback-turn-0');
 }finally{
  if(previous)Object.defineProperty(navigator,'clipboard',previous);
  else Reflect.deleteProperty(navigator,'clipboard');
 }
});

test('diagnostics warns when the loaded extension differs from the verified package',async()=>{
 const warning='Загруженное расширение не совпадает с тестовой сборкой Bridge.';
 const call=vi.fn(async()=>({...state(),extension:{...state().extension,
  build_check:{state:'mismatch',warning}}}));
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(await screen.findByRole('button',{name:/^Диагностика/}));
 expect(await screen.findByText(warning)).toBeTruthy();
});

test('notification test reports the result from Windows without changing the saved mode',async()=>{
 const message='Windows подтвердила показ тестового уведомления.';
 const call=vi.fn(async(method:string)=>method==='test_notification'?{status:'shown',message}:
  {...state(),notifications:{mode:'off'}});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(await screen.findByRole('button',{name:/^Автоматизация/}));
 fireEvent.click(await screen.findByRole('button',{name:'Проверить уведомление'}));
 expect(await screen.findByText(message)).toBeTruthy();
 expect((screen.getByRole('combobox',{name:'Режим уведомлений'}) as HTMLSelectElement).value).toBe('off');
 expect(call.mock.calls.filter(([method])=>method==='test_notification')).toHaveLength(1);
 expect(call.mock.calls.some(([method])=>method==='set_notification_mode')).toBe(false);
});

test('history copies technical identifiers, both statuses and the entire delivery reason',async()=>{
 const previous=Object.getOwnPropertyDescriptor(navigator,'clipboard');
 const writeText=vi.fn(async()=>{});
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
 const reason='send_receipt_timeout\n'+'diagnostic '.repeat(30)+'end';
 try{
  const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'?{items:[{
   task_id:'task-1',alias:'CursorCLI example',executor:'cursor_cli',model:'model-1',session_id:'session-1',
   status:'answered',gpt_return_status:'uncertain',gpt_return_detail:reason,title:'Example result',
  }]}:state());
  render(<TransferMini call={call}/>);
  fireEvent.click(screen.getByRole('button',{name:'История'}));
  fireEvent.click(await screen.findByRole('button',{name:/Example result/}));
  const summary=screen.getByText('Технические детали',{selector:'summary'});
  (summary.parentElement as HTMLDetailsElement).open=true;
  fireEvent.click(screen.getByRole('button',{name:'Копировать технические детали'}));
  await waitFor(()=>expect(writeText).toHaveBeenCalledTimes(1));
  const copied=String((writeText.mock.calls as unknown[][])[0][0]);
  for(const field of ['task-1','CursorCLI example','model-1','session-1','completed','uncertain',reason]){
   expect(copied).toContain(field);
  }
 }finally{
  if(previous)Object.defineProperty(navigator,'clipboard',previous);
  else Reflect.deleteProperty(navigator,'clipboard');
 }
});

test('a completed legacy manual task cannot claim delivery to GPT',async()=>{
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'?{items:[{
  task_id:'manual',status:'sent',delivery:'sent',text:'Local answer',title:'Manual task',
 }]}:state());
 render(<TransferMini call={call}/>);
 await screen.findByText('Возврат в GPT не ставился в очередь');
 expect(screen.queryByText(/Ответ доставлен/)).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'История'}));
 const row=await screen.findByRole('button',{name:/Manual task/});
 expect(row.textContent).toContain('Выполнено · Возврат в GPT не ставился в очередь');
});

function openDirectory(label:string){
 const summary=screen.getByText(label,{selector:'summary'});
 (summary.parentElement as HTMLDetailsElement).open=true;
 return within(screen.getByRole('group',{name:label}));
}

test('Rate limits show Codex and Cursor remaining percent with local reset clocks',async()=>{
 vi.useFakeTimers({shouldAdvanceTime:true});
 const now=new Date();
 const sameDay=new Date(now.getFullYear(),now.getMonth(),now.getDate(),now.getHours()+1,5,0,0);
 const nextWeek=new Date(now.getFullYear(),now.getMonth(),now.getDate()+5,14,30,0,0);
 const billingEnd=new Date(now.getFullYear(),now.getMonth()+1,6,12,0,0,0);
 const updatedAt=Math.floor(now.getTime()/1000)-90;
 const pad=(n:number)=>String(n).padStart(2,'0');
 const primaryLabel=`Сброс ${pad(sameDay.getHours())}:${pad(sameDay.getMinutes())}`;
 const weeklyLabel=`Сброс ${pad(nextWeek.getDate())}.${pad(nextWeek.getMonth()+1)} в ${pad(nextWeek.getHours())}:${pad(nextWeek.getMinutes())}`;
 const billingLabel=`Сброс ${pad(billingEnd.getDate())}.${pad(billingEnd.getMonth()+1)} в ${pad(billingEnd.getHours())}:${pad(billingEnd.getMinutes())}`;
 const call=vi.fn(async(method:string)=>{
  if(method==='refresh_codex_rate_limits'||method==='refresh_cursor_rate_limits')return {};
  if(method==='list_multi_agent_history')return {items:[]};
  return {...state(),
   codex_rate_limits:{
    windows:[
     {period:'primary',remaining_percent:73,duration_minutes:300,resets_at:Math.floor(sameDay.getTime()/1000)},
     {period:'secondary',remaining_percent:0,duration_minutes:10080,resets_at:Math.floor(nextWeek.getTime()/1000)},
    ],
    refreshing:false,stale:true,updated_at:updatedAt,
   },
   cursor_rate_limits:{
    windows:[
     {period:'auto',remaining_percent:75.3,resets_at:Math.floor(billingEnd.getTime()/1000)},
     {period:'api',remaining_percent:100,resets_at:Math.floor(billingEnd.getTime()/1000)},
    ],
    total_remaining_percent:77.5,
    refreshing:false,stale:false,updated_at:updatedAt,error:null,
   },
  };
 });
 render(<TransferMini call={call}/>);
 const limits=within(await screen.findByRole('region',{name:'Лимиты'}));
 expect(await limits.findByText('Codex — 5 часов')).toBeTruthy();
 expect(limits.getByText('Codex — 7 дней')).toBeTruthy();
 expect(limits.getByText('Cursor — Auto')).toBeTruthy();
 expect(limits.getByText('Cursor — API')).toBeTruthy();
 expect(limits.getByText('73%')).toBeTruthy();
 expect(limits.getByText('0%')).toBeTruthy();
 expect(limits.getByText('75,3%')).toBeTruthy();
 expect(limits.getByText('100%')).toBeTruthy();
 expect(limits.getByRole('meter',{name:'Codex — 5 часов · осталось'}).getAttribute('value')).toBe('73');
 expect(limits.getByRole('meter',{name:'Cursor — Auto · осталось'}).getAttribute('value')).toBe('75.3');
 expect(limits.getByText(/Устарел/i)).toBeTruthy();
 expect(limits.getByText(/Обновлено/i)).toBeTruthy();
 expect(limits.getByText(primaryLabel).getAttribute('datetime')).toBe(sameDay.toISOString());
 expect(limits.getByText(weeklyLabel).getAttribute('datetime')).toBe(nextWeek.toISOString());
 expect(limits.getAllByText(billingLabel)[0].getAttribute('datetime')).toBe(billingEnd.toISOString());
 const details=limits.getByText('Общий лимит Cursor',{selector:'summary'}).parentElement as HTMLDetailsElement;
 details.open=true;
 expect(within(details).getByText(/77,5%/)).toBeTruthy();
 expect(limits.queryByText(/Сброс через/)).toBeNull();
 expect(limits.queryByText(/\d+ ч \d+ мин/)).toBeNull();
});

test('Codex five-hour reset shows date when it falls on another day',async()=>{
 const now=new Date();
 const otherDay=new Date(now.getFullYear(),now.getMonth(),now.getDate()+1,3,12,0,0);
 const pad=(n:number)=>String(n).padStart(2,'0');
 const label=`Сброс ${pad(otherDay.getDate())}.${pad(otherDay.getMonth()+1)} ${pad(otherDay.getHours())}:${pad(otherDay.getMinutes())}`;
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {items:[]};
  return {...state(),codex_rate_limits:{
   windows:[{period:'primary',remaining_percent:40,duration_minutes:300,resets_at:Math.floor(otherDay.getTime()/1000)}],
   refreshing:false,stale:false,updated_at:Math.floor(now.getTime()/1000),
  }};
 });
 render(<TransferMini call={call}/>);
 const limits=within(await screen.findByRole('region',{name:'Лимиты'}));
 expect(await limits.findByText(label)).toBeTruthy();
 expect(limits.queryByText(/Сброс через/)).toBeNull();
});

test('Rate limits manual refresh clears to Нет данных and hits both providers',async()=>{
 const reset=Math.floor(Date.now()/1000)+3600;
 let codexWindows=[
  {period:'primary',remaining_percent:73,duration_minutes:300,resets_at:reset},
  {period:'secondary',remaining_percent:0,duration_minutes:10080,resets_at:reset},
 ];
 let cursorWindows=[
  {period:'auto',remaining_percent:80,resets_at:reset},
  {period:'api',remaining_percent:90,resets_at:reset},
 ];
 const call=vi.fn(async(method:string)=>{
  if(method==='refresh_codex_rate_limits'){codexWindows=[];return {};}
  if(method==='refresh_cursor_rate_limits'){cursorWindows=[];return {};}
  if(method==='list_multi_agent_history')return {items:[]};
  return {...state(),
   codex_rate_limits:{windows:codexWindows,refreshing:false,stale:false,updated_at:reset-10},
   cursor_rate_limits:{windows:cursorWindows,total_remaining_percent:null,refreshing:false,stale:false,updated_at:reset-10,error:null},
  };
 });
 render(<TransferMini call={call}/>);
 const limits=within(screen.getByRole('region',{name:'Лимиты'}));
 expect(await limits.findByText('73%')).toBeTruthy();
 fireEvent.click(limits.getByRole('button',{name:'Обновить лимиты'}));
 await limits.findByText('Нет данных');
 expect(limits.queryAllByRole('meter')).toHaveLength(0);
 expect(call).toHaveBeenCalledWith('refresh_codex_rate_limits');
 expect(call).toHaveBeenCalledWith('refresh_cursor_rate_limits');
});

test('Rate limits request refresh when panel opens with stale Codex or Cursor data',async()=>{
 const reset=Math.floor(Date.now()/1000)+600;
 const call=vi.fn(async(method:string)=>{
  if(method==='refresh_codex_rate_limits'||method==='refresh_cursor_rate_limits')return {};
  if(method==='list_multi_agent_history')return {items:[]};
  return {...state(),
   codex_rate_limits:{
    windows:[{period:'primary',remaining_percent:12,duration_minutes:300,resets_at:reset}],
    refreshing:false,stale:true,updated_at:Math.floor(Date.now()/1000)-120,
   },
   cursor_rate_limits:{
    windows:[{period:'auto',remaining_percent:null,resets_at:null},{period:'api',remaining_percent:null,resets_at:null}],
    total_remaining_percent:null,refreshing:false,stale:true,updated_at:null,error:'no_auth',
   },
  };
 });
 render(<TransferMini call={call}/>);
 await screen.findByText('12%');
 expect(await screen.findAllByText('Нет данных')).not.toHaveLength(0);
 await waitFor(()=>expect(call).toHaveBeenCalledWith('refresh_codex_rate_limits'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('refresh_cursor_rate_limits'));
});

test.each([
 ['pending','Ожидает возврата в GPT · причина не подтверждена'],
 ['not_attempted','Возврат не отправлен'],
])('a %s GPT return is not shown as delivered',async(returnStatus,label)=>{
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'
  ?{items:[{task_id:'reply',status:'answered',delivery:'sent',gpt_return_status:returnStatus,title:'CLI answer'}]}
  :state());
 render(<TransferMini call={call}/>);
 await screen.findByText(label);
 expect(screen.queryByText(/Ответ доставлен/)).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'История'}));
 await screen.findByText('Ответ получен · '+label);
});

test('history shows oversize refusal and can confirm a manual return',async()=>{
 const item={task_id:'huge',status:'answered',title:'Большой ответ',text:'полный текст',
  gpt_return_status:'not_attempted',gpt_return_detail:'return_payload_too_large',
  gpt_return_frame_bytes:140000,gpt_return_wait_s:12};
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'?{items:[item]}
  :method==='confirm_manual_gpt_return'?{ok:true,status:'archived',detail:'manually_delivered'}:state());
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'История'}));
 fireEvent.click(await screen.findByRole('button',{name:/Большой ответ/}));
 expect(await screen.findByText('Ответ превышает допустимый размер')).toBeTruthy();
 expect(screen.getByText('Размер кадра: 140000 байт')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Отметить перенесённым вручную'}));
 fireEvent.click(screen.getByRole('button',{name:'Подтвердить ручной перенос'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('confirm_manual_gpt_return','huge',true));
});

test('manual send uses the selected agent and clears only an accepted draft',async()=>{
 let reject=true;
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return {...state(),multi_agents:{agents:[{alias:'CursorCLI'}]}};
  if(method==='send_manual_agent_task'&&reject)throw new Error('Исполнитель недоступен');
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 const form=within(screen.getByRole('region',{name:'Ручная отправка'}));
 const send=form.getByRole('button',{name:'Отправить'}) as HTMLButtonElement;
 const draft=form.getByLabelText('Задание') as HTMLTextAreaElement;
 fireEvent.change(draft,{target:{value:'Тестовое задание'}});
 expect(send.disabled).toBe(true);
 fireEvent.change(form.getByLabelText('Исполнитель'),{target:{value:'CursorCLI'}});
 fireEvent.click(send);
 await screen.findByText(/Исполнитель недоступен/);
 expect(draft.value).toBe('Тестовое задание');
 reject=false;
 fireEvent.click(send);
 await waitFor(()=>expect(draft.value).toBe(''));
 expect(call).toHaveBeenCalledWith('send_manual_agent_task','CursorCLI','Тестовое задание');
 expect(call.mock.calls.some(([method])=>method.startsWith('arm_'))).toBe(false);
});

test('manual CursorCLI leaves the saved mode to the backend and supports explicit Ask',async()=>{
 const call=vi.fn(async()=>({...state(),multi_agents:{agents:[{alias:'CursorCLI',executor:'cursor_cli',
  cursor_mode:'agent',cursor_model:'auto'}]}}));
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 const form=within(screen.getByRole('region',{name:'Ручная отправка'}));
 fireEvent.change(form.getByLabelText('Исполнитель'),{target:{value:'CursorCLI'}});
 const mode=form.getByLabelText('Режим CursorCLI') as HTMLSelectElement;
 expect(mode.value).toBe('agent');
 fireEvent.change(form.getByLabelText('Задание'),{target:{value:'Default run'}});
 fireEvent.click(form.getByRole('button',{name:'Отправить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('send_manual_agent_task','CursorCLI','Default run'));
 await waitFor(()=>expect((form.getByLabelText('Задание') as HTMLTextAreaElement).value).toBe(''));
 fireEvent.change(mode,{target:{value:'ask'}});
 fireEvent.change(form.getByLabelText('Задание'),{target:{value:'Read only'}});
 fireEvent.click(form.getByRole('button',{name:'Отправить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('send_manual_agent_task','CursorCLI','Read only','ask'));
});

test('CursorCLI card saves the mode and model for automatic tasks',async()=>{
 const cursor={alias:'CursorCLI',executor:'cursor_cli',cursor_mode:'ask',cursor_model:''};
 const view=()=>({...state(),multi_agents:{agents:[{...cursor}]}});
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='cursor_cli_preference_models')return {ask:['auto'],agent:['fixture[fast]','other[]'],
   names:{'fixture[fast]':'Быстрая модель'}};
  if(method==='set_cursor_cli_preferences'){
   cursor.cursor_mode=args[1];cursor.cursor_model=args[2];
  }
  return view();
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 fireEvent.click(screen.getByRole('button',{name:'Меню CursorCLI'}));
 fireEvent.click(screen.getByRole('menuitem',{name:'Настройки автозаданий'}));
 const form=within(screen.getByRole('region',{name:'Настройки автозаданий CursorCLI'}));
 fireEvent.change(form.getByLabelText('Режим по умолчанию'),{target:{value:'agent'}});
 expect((form.getByLabelText('Модель по умолчанию') as HTMLInputElement).value).toBe('auto');
 fireEvent.focus(form.getByLabelText('Модель по умолчанию'));
 fireEvent.change(form.getByLabelText('Модель по умолчанию'),{target:{value:'быстрая'}});
 const match=await form.findByRole('button',{name:/Быстрая модель/});
 expect(form.queryByRole('button',{name:'other[]'})).toBeNull();
 fireEvent.click(match);
 fireEvent.click(form.getByRole('button',{name:'Сохранить'}));
 expect(await screen.findByText('Agent · fixture[fast]')).toBeTruthy();
 expect(call).toHaveBeenCalledWith('set_cursor_cli_preferences','CursorCLI','agent','fixture[fast]');
 expect(call.mock.calls.some(([method])=>method.startsWith('send_')||method.startsWith('arm_'))).toBe(false);
});

test('shows live Codex separately and selects the default without hiding Cursor failure',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity')return {items:[{kind:'command',detail:'Работа над интерфейсом',at_ms:1}]};
  return method==='get_transfer_window_state'?{...state(),automatic_cursor:{available:false},
   multi_agents:{default_alias:'Codex',agents:[{alias:'Codex',executor:'codex',status:'busy',busy:true,
    repo:'C:\\Dev\\DS\\Portfolio_News',current_title:'Работа над интерфейсом',current_task_id:'t1'}]}}:{};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByText('Codex онлайн')).toBeTruthy();
 const activity=screen.getByLabelText('Текущая работа');
 expect(within(activity).getByText('Portfolio_News')).toBeTruthy();
 expect(within(activity).getByTitle('Работа над интерфейсом').textContent).toBe('Portfolio_News');
 expect(screen.getByText(/Без target → Codex/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Агенты'}));
 expect((screen.getByLabelText('Исполнитель по умолчанию') as HTMLSelectElement).value).toBe('Codex');
});

test('Codex catalog previews another project and saves only an explicit, free selection',async()=>{
 const bridgeRepo='C:/Dev/DS/ChatGPT_Cursor_Bridge';
 const searchRepo='C:/Dev/DS/Search_JF';
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_codex_sessions')return {sessions:[
   {id:'search-session',title:'Разбор вакансий',cwd:searchRepo,updated_at:Math.floor(Date.now()/1000),writer:'free',project_matches:args[0]==='Search'},
   {id:'locked-session',title:'Занятый чат',cwd:searchRepo,updated_at:null,writer:'busy',project_matches:args[0]==='Search'},
  ]};
  return method==='get_transfer_window_state'?{...state(),multi_agents:{agents:[
   {alias:'Codex',repo:bridgeRepo,executor:'codex',status:'available',session:{active:'old-session'}},
   {alias:'Search',repo:searchRepo,executor:'codex',status:'available'},
  ]}}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Подключения/}));
 const list=openDirectory('Сессии Codex');
 const option=await list.findByRole('button',{name:/Разбор вакансий/});
 expect(list.getByRole('button',{name:/Сохранённая сессия/}).getAttribute('aria-pressed')).toBe('true');
 fireEvent.click(option);
 expect(screen.queryByRole('button',{name:'Выбрать сессию Codex'})).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Перейти к проекту сессии'}));
 await screen.findByRole('button',{name:'Выбрать сессию Codex'});
 fireEvent.click(list.getByRole('button',{name:/Занятый чат/}));
 expect((screen.getByRole('button',{name:'Выбрать сессию Codex'}) as HTMLButtonElement).disabled).toBe(true);
 const listCount=()=>call.mock.calls.filter(([method])=>method==='list_codex_sessions').length;
 const before=listCount();
 fireEvent.click(screen.getByRole('button',{name:'Обновить список Codex'}));
 await waitFor(()=>expect(listCount()).toBeGreaterThan(before));
 fireEvent.click(await list.findByRole('button',{name:/Разбор вакансий/}));
 expect(call.mock.calls.some(([method])=>method==='select_codex_session')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Выбрать сессию Codex'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('select_codex_session','Search','search-session'));
});

test('Cursor CLI catalog opens during unrelated activity and leaves selection blocked',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?{
  ...state(),multi_agents:{agents:[{alias:'Codex',busy:true}]},
  cursor_cli_sessions:{sessions:[{session_id:'test-cli-id',title:'Project CLI',selectable:true}]},
 }:{});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Подключения/}));
 await screen.findByText('Сессии CursorCLI',{selector:'summary'});
 expect((openDirectory('Сессии CursorCLI').getByRole('button',{name:/Project CLI/}) as HTMLButtonElement).disabled).toBe(true);
});

test('session creation uses the explicitly chosen project without sending a task',async()=>{
 const call=vi.fn(async(method:string,..._args:any[])=>method==='get_transfer_window_state'?{
  ...state(),multi_agents:{agents:[{alias:'Codex',repo:'C:/Bridge',executor:'codex'},
   {alias:'CodexDemo',repo:'C:/Demo',executor:'codex'}]},
  cursor_cli_sessions:{projects:[{id:'bridge',cwd:'C:/Bridge',title:'Bridge'},{id:'demo',cwd:'C:/Demo',title:'Demo'}]},
 }:{});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Подключения/}));
 fireEvent.click(openDirectory('Проекты Codex').getByRole('button',{name:/CodexDemo/}));
 fireEvent.click(openDirectory('Проекты CursorCLI').getByRole('button',{name:/Demo/}));
 expect(call.mock.calls.some(([method])=>method.startsWith('create_'))).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Создать сессию Codex'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('create_codex_session','CodexDemo'));
 await waitFor(()=>expect((screen.getByRole('button',{name:'Создать сессию CursorCLI'}) as HTMLButtonElement).disabled).toBe(false));
 fireEvent.click(screen.getByRole('button',{name:'Создать сессию CursorCLI'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('create_cursor_cli_session','demo'));
 expect(call.mock.calls.some(([method])=>method.startsWith('send_'))).toBe(false);
});

test('session directory filters age and test folders, searches and accepts an explicit folder',async()=>{
 const now=Date.now();
 const call=vi.fn(async(method:string,..._args:any[])=>{
  if(method==='choose_cli_project_folder')return {path:'C:/NewFolder'};
  if(method==='get_transfer_window_state')return {...state(),cursor_cli_sessions:{sessions:[
   {session_id:'old',title:'Old session',cwd:'C:/Project',updated_at_ms:now-40*86400000,selectable:true},
   {session_id:'older-recent',title:'Earlier session',cwd:'C:/Project',updated_at_ms:now-100000,selectable:true},
   {session_id:'recent',title:'Latest session',cwd:'C:/Project',updated_at_ms:now,selectable:true},
   {session_id:'test',title:'Fixture session',cwd:'C:/Temp/Bridge-Cursor-CLI-fixture',updated_at_ms:now,selectable:true},
  ]}};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Подключения/}));
 const list=openDirectory('Сессии CursorCLI');
 expect(list.getAllByRole('button').map(button=>button.textContent?.split(' session')[0])).toEqual(['Latest','Earlier']);
 fireEvent.click(screen.getByLabelText('Показать старые и тестовые'));
 expect(list.getByRole('button',{name:/Old session/})).toBeTruthy();
 expect(list.getByRole('button',{name:/Fixture session/})).toBeTruthy();
 fireEvent.change(screen.getByRole('searchbox',{name:'Поиск · Сессии CursorCLI'}),{target:{value:'earlier'}});
 expect(list.getAllByRole('button')).toHaveLength(1);
 fireEvent.click(screen.getByRole('button',{name:'Выбрать папку для CursorCLI'}));
 await screen.findByText('C:/NewFolder');
 fireEvent.click(screen.getByRole('button',{name:'Создать сессию CursorCLI'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('create_cursor_cli_session','','C:/NewFolder'));
});

test('reveal immediately refreshes shared state without waiting for the one second timer',async()=>{
 let collapsed=true;
 const call=vi.fn(async(method:string)=>{
  if(method==='collapse_transfer_window')collapsed=false;
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),mini_collapsed:collapsed}:{};
 });
 setView(28,100);
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Развернуть пульт'}));
 setView(330,420);
 await screen.findByLabelText('Мини-окно автопередачи');
 expect(call.mock.calls.filter(c=>c[0]==='get_transfer_window_state').length).toBeGreaterThanOrEqual(2);
 expect(call.mock.calls.some(c=>c[0].startsWith('start_')||c[0]==='auto_connect_auto_transfer_chats')).toBe(false);
});

test('a delayed pre-action snapshot cannot undo a successful reveal',async()=>{
 vi.useFakeTimers();let reads=0;let resolveOld!:(value:any)=>void;
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method!=='get_transfer_window_state')return {};
  reads++;
  if(reads===2)return new Promise(resolve=>{resolveOld=resolve;});
  return {...state(),mini_collapsed:reads===1};
 });
 setView(28,100);
 render(<TransferMini call={call}/>);
 await act(async()=>{});
 await act(async()=>{await vi.advanceTimersByTimeAsync(1000);});
 fireEvent.click(screen.getByRole('button',{name:'Развернуть пульт'}));
 await act(async()=>{});
 expect(screen.getByLabelText('Мини-окно автопередачи')).toBeTruthy();
 await act(async()=>resolveOld({...state(),mini_collapsed:true}));
 expect(screen.queryByRole('button',{name:'Развернуть пульт'})).toBeNull();
});

test('compact connection chips and auto-return toggle arm',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='arm_gpt_return')return {gpt_return:{armed:true,mode:'on',detail:'Автовозврат в GPT включён'}};
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='get_transfer_window_state')return state();
  return {};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByLabelText('Подключение')).toBeTruthy();
 const toggle=screen.getByRole('button',{name:/Автовозврат/}) as HTMLButtonElement;
 expect(toggle.getAttribute('aria-pressed')).toBe('false');
 fireEvent.click(toggle);
 await waitFor(()=>expect(screen.getByRole('button',{name:/Автовозврат/}).getAttribute('aria-pressed')).toBe('true'));
 expect(call.mock.calls.some(c=>c[0]==='arm_gpt_return')).toBe(true);
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats'||String(c[0]).startsWith('start_'))).toBe(false);
});

test('default cursor chat controls live in settings connections',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),automatic_cursor_chats:[{key:'cursor-chat:wb:cur-a',title:'First',status:'Открыт',available:true}],automatic_cursor:{key:'',detail:'Чат Cursor не выбран'}}:{};
 });
 render(<TransferMini call={call}/>);
 expect(screen.queryByRole('button',{name:'Чат Cursor для автоотправки'})).toBeNull();
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(await screen.findByRole('button',{name:/Подключения/}));
 const diagnostic=screen.getByText('Диагностика Cursor Desktop CDP').parentElement as HTMLDetailsElement;
 expect(diagnostic.open).toBe(false);
 diagnostic.open=true;
 fireEvent.click(await screen.findByRole('button',{name:'Чат Cursor для автоотправки'}));
 fireEvent.click(within(screen.getByRole('listbox',{name:'Чаты Cursor'})).getByRole('option',{name:/First/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('select_automatic_cursor_chat','cursor-chat:wb:cur-a'));
 fireEvent.click(screen.getByRole('button',{name:'Обновить чаты Cursor'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_automatic_cursor_chats'));
});

test('settings directs GPT chat selection to the extension',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return {...state(),extension:{recording:true,pin_match:true,pin:'0000c003-0000-4000-8000-00000000c003'}};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(await screen.findByRole('button',{name:/Подключения/}));
 expect(screen.getByText(/Подключить этот чат/)).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Показать GPT-чаты'})).toBeNull();
 expect(screen.getByText(/0000c003/)).toBeTruthy();
});

test('missing default chat refresh stays in settings',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),automatic_cursor:{key:'cursor-chat:old:gone',pin:'gone',title:'Bridge_test_1',available:false,reason:'not_in_window',status:'нет в текущем окне',detail:'Этого чата нет в текущем окне Cursor.'}}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(await screen.findByRole('button',{name:/Подключения/}));
 (screen.getByText('Диагностика Cursor Desktop CDP').parentElement as HTMLDetailsElement).open=true;
 expect(screen.getAllByText(/нет в текущем окне/).length).toBeGreaterThan(0);
 fireEvent.click(screen.getByText('Обновить чаты Cursor'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_automatic_cursor_chats'));
 expect(call.mock.calls.some(c=>c[0]==='select_automatic_cursor_chat')).toBe(false);
});

test('arm stays on when the shared snapshot is still disarmed',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='arm_automatic_send'
  ?{automatic_send:{mode:'on',detail:'Автоотправка включена'}}
  :state();
 });
 render(<TransferMini call={call}/>);
 const toggle=await screen.findByRole('button',{name:/Автоотправка/});
 expect(toggle.getAttribute('aria-pressed')).toBe('false');
 fireEvent.click(toggle);
 await waitFor(()=>expect(screen.getByRole('button',{name:/Автоотправка/}).getAttribute('aria-pressed')).toBe('true'));
});

test('agent list shows status and queue, menu can stop and delete',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),multi_agents:{agents:[{alias:'Bridge',title:'Bridge',chat_id:'15a1',status:'busy',busy:true,queue_length:2}]}}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 const card=screen.getByRole('button',{name:'Меню Bridge'}).closest('.mini-card') as HTMLElement;
 expect(within(card).getByText('Bridge')).toBeTruthy();
 expect(screen.getByText('Выполняет задачу')).toBeTruthy();
 expect(within(card).getByText('Очередь')).toBeTruthy();
 expect(within(card).getByText('3')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Меню Bridge'}));
 fireEvent.click(screen.getByRole('menuitem',{name:'Остановить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_multi_agent','Bridge'));
});

test('home treats busy multi-agent as active activity card',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity')return {items:[]};
  return method==='get_transfer_window_state'?{
   ...state(),
   state:'watching',
   multi_agents:{agents:[{alias:'Bridge Test',title:'Bridge test',repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge',
    chat_id:'15a1',status:'busy',busy:true,current_task_id:'t1',current_started_at_ms:Date.now()-12000,queue_length:1}]},
  }:{};
 });
 render(<TransferMini call={call}/>);
 const root=await screen.findByLabelText('Мини-окно автопередачи');
 expect(root.className).toContain('is-busy');
 const activity=screen.getByLabelText('Текущая работа');
 expect(activity.className).toContain('is-run');
 expect(within(activity).getByText('ChatGPT_Cursor_Bridge')).toBeTruthy();
 expect(within(activity).getByText('Ожидание событий')).toBeTruthy();
 expect(activity.querySelector('.mini-matrix.is-active')).toBeTruthy();
 expect(activity.querySelector('.mini-activity-bar')).toBeTruthy();
});

test('home idle keeps the waiting card without fabricated progress',async()=>{
 const call=vi.fn(async(method:string)=>method==='list_multi_agent_history'?{alias:null,items:[]}:
  method==='get_transfer_window_state'?{...state(),multi_agents:{agents:[]}}:{});
 render(<TransferMini call={call}/>);
 const activity=await screen.findByLabelText('Текущая работа');
 expect(activity.className).not.toContain('is-run');
 expect(within(activity).getByText('Ожидание задачи')).toBeTruthy();
 expect(within(activity).getByText('Нет активной передачи')).toBeTruthy();
 expect(within(activity).queryByText('Ожидание событий')).toBeNull();
 expect(activity.querySelector('.mini-activity-bar')).toBeNull();
});

test('home lists every busy executor and refreshes task activity',async()=>{
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity'){
   if(args[0]==='Codex')return {active_operations:[{kind:'command',task_id:'t1',state:'in_progress',command:'npm test --run TransferMini',at_ms:2}]};
   return {items:[]};
  }
  return method==='get_transfer_window_state'?{...state(),multi_agents:{max_parallel:2,agents:[
   {alias:'Codex',executor:'codex',status:'busy',busy:true,repo:'C:\\Dev\\DS\\Portfolio_News',
    current_task_id:'t1',current_started_at_ms:Date.now()-90000,queue:[]},
   {alias:'CLI',executor:'cursor_cli',status:'busy',busy:true,repo:'C:\\Dev\\DS\\SubRipper',
    current_task_id:'t2',current_started_at_ms:Date.now()-4000,queue:[]},
   {alias:'Idle',executor:'codex',status:'available',busy:false,repo:'C:\\Dev\\Idle',queue:[]},
  ]}}:{};
 });
 render(<TransferMini call={call}/>);
 const activity=await screen.findByLabelText('Текущая работа');
 expect(within(activity).getByText('Portfolio_News')).toBeTruthy();
 expect(within(activity).getByText('SubRipper')).toBeTruthy();
 expect(within(activity).queryByText('Idle')).toBeNull();
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_task_activity','Codex','t1',40));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_task_activity','CLI','t2',40));
 expect(await within(activity).findByText(/npm test/)).toBeTruthy();
 expect(within(activity).getByText('Ожидание событий')).toBeTruthy();
 expect(within(activity).queryByText(/%/)).toBeNull();
});

test('home names the actual running operation and retains the full tooltip',async()=>{
 const title='Проверить синхронизацию параллельных операций и порядок подтверждения доставки после завершения';
 const file='desktop_ui/src/very-long-folder-name-for-the-operation/TransferMini.test.tsx';
 const started=Date.now()-3_605_500;
 const ops=[
  {task_id:'task',alias:'Codex',kind:'command',operation_id:'shell',state:'in_progress',command:'git status',at_ms:3},
  {task_id:'task',alias:'Codex',kind:'file_read',operation_id:'file',state:'in_progress',paths:[file],at_ms:4},
 ];
 const view={...state(),multi_agents:{agents:[{alias:'Codex',repo:'C:/Dev/Bridge',busy:true,status:'busy',
  current_task_id:'task',current_title:'Короткое название',current_title_full:title,current_started_at_ms:started}]}};
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?view:
  method==='list_task_activity'?{task_id:'task',items:[...ops,
   {kind:'message',task_id:'task',detail:'Позднее сообщение',at_ms:5}],active_operations:ops}:{items:[]});
 render(<TransferMini call={call}/>);
 const activity=await screen.findByLabelText('Текущая работа');
 expect(await within(activity).findByText('Чтение файла · TransferMini.test.tsx')).toBeTruthy();
 expect(within(activity).getByTitle(title)).toBeTruthy();
 expect(within(activity).getByTitle('Чтение файла · '+file)).toBeTruthy();
 expect(within(activity).getByText('2 операции')).toBeTruthy();
 expect(within(activity).getByText(/^1:00:0[56]$/)).toBeTruthy();
 expect(within(activity).queryByText('Позднее сообщение')).toBeNull();
});

test('Tasks shows plan, grouped actions, terminal details and delivery independently',async()=>{
 const rows=[
  {task_id:'stopped',alias:'Codex',kind:'command',operation_id:'a',state:'cancelled',command:'git diff',first_at_ms:1000,at_ms:2200},
  {task_id:'stopped',alias:'Codex',kind:'command',operation_id:'b',state:'unconfirmed',command:'npm run build',first_at_ms:1100,at_ms:2400},
  {task_id:'stopped',alias:'Codex',kind:'file_read',operation_id:'c',state:'completed',paths:['docs/overview.md'],at_ms:3200},
  {task_id:'stopped',alias:'Codex',kind:'agent_thought_chunk',detail:'Приватный поток',at_ms:3300},
 ];
 const task={task_id:'stopped',alias:'Codex',title:'Проверка',execution_status:'stopped',gpt_return_status:'uncertain',stored_at:9};
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?{...state(),
  multi_agents:{agents:[{alias:'Codex',status:'available',busy:false,queue:[]}]}}:
  method==='list_task_activity'?{items:rows,active_operations:[],executions:{stopped:{status:'stopped',at_ms:4000}},
   plans:[{task_id:'stopped',kind:'plan',steps:[{text:'Сверить изменения',state:'completed'},
    {text:'Проверить сборку',state:'in_progress'}]}]}:{items:[task]});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Задачи'}));
 fireEvent.click(await screen.findByText(/Свободные · 1/));
 fireEvent.click(screen.getByText('Активность'));
 expect(await screen.findByText('Сверить изменения')).toBeTruthy();
 expect(screen.getByText('Проверить сборку')).toBeTruthy();
 expect(screen.getByText('Команды · 2')).toBeTruthy();
 expect(within(screen.getByTitle('Команда · git diff')).getByText('Отменено')).toBeTruthy();
 expect(within(screen.getByTitle('Команда · npm run build')).getByText('Исход не подтверждён')).toBeTruthy();
 expect(screen.getByText('Остановлено')).toBeTruthy();
 expect(screen.getByText('Доставка не подтверждена')).toBeTruthy();
 expect(screen.queryByText('Приватный поток')).toBeNull();
 const operation=screen.getByTitle('Команда · git diff');
 fireEvent.click(operation);
 expect(within(operation.parentElement!).getByText('Результат')).toBeTruthy();
 expect(screen.getByText('docs/overview.md',{selector:'code'})).toBeTruthy();
});

test('plus agent registers an existing chat with real preset paths',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='get_transfer_window_state')return {...state(),automatic_cursor_chats:[{key:'cursor-chat:wb:15a1',pin:'15a1',title:'Bridge test',status:'Открыт',available:true,selectable:true}]};
  if(method==='register_multi_agent')return {multi_agents:{agents:[{alias:'Bridge',title:'Bridge',chat_id:'15a1',status:'available',queue_length:0}]}};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 fireEvent.click(screen.getByRole('button',{name:'+ Добавить исполнителя'}));
 fireEvent.click(screen.getByRole('button',{name:'SubRipper'}));
 expect((screen.getByLabelText('Путь репозитория агента') as HTMLInputElement).value).toContain('YouTube_Translator');
 fireEvent.click(screen.getByRole('button',{name:'Bridge'}));
 fireEvent.change(screen.getByLabelText('Cursor-чат для агента'),{target:{value:'cursor-chat:wb:15a1'}});
 fireEvent.click(screen.getByRole('button',{name:'Сохранить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('register_multi_agent','Bridge','15a1','C:\\Dev\\DS\\ChatGPT_Cursor_Bridge','Bridge','Bridge'));
});

test('Codex executor registers through ChatGPT CLI without Cursor chat',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='get_transfer_window_state')return state();
  if(method==='register_codex_agent')return {multi_agents:{agents:[{alias:'Codex',executor:'codex',repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge',status:'available'}]}};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 fireEvent.click(screen.getByRole('button',{name:'+ Добавить исполнителя'}));
 fireEvent.click(screen.getByRole('button',{name:'Codex'}));
 fireEvent.change(screen.getByLabelText('Alias агента'),{target:{value:'Codex'}});
 fireEvent.change(screen.getByLabelText('Путь репозитория агента'),{target:{value:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge'}});
 expect(screen.queryByLabelText('Cursor-чат для агента')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Сохранить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('register_codex_agent','Codex','C:\\Dev\\DS\\ChatGPT_Cursor_Bridge','Codex','Codex'));
});

test('Cursor IDE add-form explains empty chat list from Desktop CDP diagnosis',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{
   ...state(),
   automatic_cursor_chats:[],
   automatic_cursor:{status:'Desktop CDP не поддержан',available:false,reason:'desktop_cdp_unsupported',detail:'CDP down'},
   cursor_recovery:{
    state:'desktop_cdp_unsupported',
    action:null,
    message:'Процесс запущен без рабочего Desktop CDP (:9226). Рабочая альтернатива — CursorCLI/ACP.',
   },
  }:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 fireEvent.click(screen.getByRole('button',{name:'+ Добавить исполнителя'}));
 fireEvent.click(screen.getByRole('button',{name:'Cursor IDE'}));
 const note=await screen.findByRole('note');
 expect(note.textContent||'').toMatch(/Desktop CDP/);
 expect(note.textContent||'').toMatch(/CursorCLI/);
 expect(screen.getByLabelText('Cursor-чат для агента').querySelectorAll('option')).toHaveLength(1);
 expect(screen.queryByRole('button',{name:'Восстановить подключения'})).toBeNull();
});

test('CursorCLI adds a named ACP agent from a folder without any IDE chat',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return state();
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='cursor_cli_preference_models')return {agent:['auto','fast[]']};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Агенты'}));
 fireEvent.click(screen.getByRole('button',{name:'+ Добавить исполнителя'}));
 fireEvent.click(screen.getByRole('button',{name:'CursorCLI'}));
 fireEvent.change(screen.getByLabelText('Alias агента'),{target:{value:'Portfolio'}});
 fireEvent.change(screen.getByLabelText('Путь репозитория агента'),{target:{value:'C:/Dev/Portfolio'}});
 fireEvent.change(screen.getByLabelText('Режим CursorCLI'),{target:{value:'agent'}});
 fireEvent.change(screen.getByLabelText('Модель CursorCLI'),{target:{value:'fast[]'}});
 expect(screen.queryByLabelText('Cursor-чат для агента')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Сохранить'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith(
  'register_cursor_cli_agent','Portfolio','C:/Dev/Portfolio','fast[]','agent'));
});

test('history requires confirmation to close the exact uncertain incoming event',async()=>{
 let closed=false;
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return state();
  if(method==='list_multi_agent_history')return {items:[],inbox_uncertain:closed?[]:[{id:82,response_id:'r82',reason:'Execution budget exceeded'}]};
  if(method==='close_uncertain_inbox_event')closed=true;
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'История'}));
 fireEvent.click(await screen.findByRole('button',{name:'Закрыть без повтора'}));
 expect(call.mock.calls.some(([method])=>method==='close_uncertain_inbox_event')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Подтвердить закрытие'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('close_uncertain_inbox_event',82,'r82'));
 await waitFor(()=>expect(screen.queryByText('Execution budget exceeded')).toBeNull());
});

test('ACP automation shows a persistent budget and exact IDs from the backend catalogue',async()=>{
 let budget=1800;
 const id='deepseek-v41-flash-1017[reasoning_effort=high]';
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='set_cursor_acp_budget')budget=args[0];
  if(method==='cursor_acp_model_catalog')return {observed_at_ms:1700000000000,models:[{id}]};
  if(method==='get_transfer_window_state')return {...state(),cursor_acp_budget_s:budget};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Автоматизация/}));
 const controls=within(await screen.findByRole('group',{name:'Бюджет CursorCLI ACP'}));
 expect(controls.getByRole('button',{name:'30 мин'}).getAttribute('aria-pressed')).toBe('true');
 fireEvent.change(controls.getByRole('textbox',{name:'Свой лимит, секунды'}),{target:{value:'7201'}});
 fireEvent.click(controls.getByRole('button',{name:'Сохранить лимит'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_cursor_acp_budget',7201));
 await waitFor(()=>expect(controls.getByRole('textbox').getAttribute('placeholder')).toBe('7201 с'));
 fireEvent.click(controls.getByRole('button',{name:'Без ограничения'}));
 await waitFor(()=>expect(controls.getByRole('button',{name:'Без ограничения'}).getAttribute('aria-pressed')).toBe('true'));
 fireEvent.click(controls.getByRole('button',{name:'5 мин'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_cursor_acp_budget',300));
 await waitFor(()=>expect(controls.getByRole('button',{name:'5 мин'}).getAttribute('aria-pressed')).toBe('true'));
 const summary=screen.getByText('Модели CursorCLI ACP',{selector:'summary'});
 (summary.parentElement as HTMLDetailsElement).open=true;
 fireEvent.click(screen.getByRole('button',{name:'Показать каталог ACP'}));
 expect(await screen.findByText(id)).toBeTruthy();
});

test('automation saves the Codex budget for a specific executor',async()=>{
 let seconds=600;
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='set_codex_budget')seconds=args[1];
  if(method==='get_transfer_window_state')return {...state(),multi_agents:{agents:[
   {alias:'Codex',executor:'codex',budget_s:seconds}, {alias:'CursorCLI',executor:'cursor_cli'},
  ]}};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Автоматизация/}));
 const choices=within(await screen.findByRole('group',{name:'Бюджет Codex'}));
 expect(choices.getByRole('button',{name:'10 мин'}).getAttribute('aria-pressed')).toBe('true');
 expect(screen.queryByRole('group',{name:'Бюджет CursorCLI'})).toBeNull();
 fireEvent.click(choices.getByRole('button',{name:'30 мин'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_codex_budget','Codex',1800));
 await waitFor(()=>expect(choices.getByRole('button',{name:'30 мин'}).getAttribute('aria-pressed')).toBe('true'));
});

test('history is a separate page and expanding a row does not hide it',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return state();
  if(method==='list_multi_agent_history')return {alias:null,items:[{task_id:'abc',alias:'Bridge',status:'sent',title:'Проверка обратного канала',request_text:'Верни OK',text:'OK',stored_at:1730000000,model:'reported-model'}]};
  if(method==='copy_auto_transfer_diagnostics')return {text:'LOG'};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'История'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_multi_agent_history','',30));
 expect(await screen.findByText('Проверка обратного канала')).toBeTruthy();
 expect(screen.getByText(/Bridge · reported-model/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Проверка обратного канала/}));
 expect(screen.getByText('Задание GPT')).toBeTruthy();
 expect(screen.getByText('Верни OK')).toBeTruthy();
 expect(screen.getByLabelText('История задач')).toBeTruthy();
 expect(screen.queryByLabelText('Подключение')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Назад'}));
 fireEvent.click(screen.getByRole('button',{name:/STOP/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_multi_agent',''));
});

test('secondary pages expand, keep one size between pages, and restore the compact Home',async()=>{
 const call=vi.fn(async(method:string,..._args:any[])=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?state():{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_transfer_window_expanded',true));
 fireEvent.click(screen.getByRole('button',{name:/Подключения/}));
 fireEvent.click(screen.getByRole('button',{name:'Назад'}));
 fireEvent.click(screen.getByRole('button',{name:'Назад'}));
 fireEvent.click(screen.getByRole('button',{name:'История'}));
 await screen.findByText('История',{selector:'.mini-page-heading'});
 fireEvent.click(screen.getByRole('button',{name:'Назад'}));
 await waitFor(()=>expect(call.mock.calls.filter(([method])=>method==='set_transfer_window_expanded'))
  .toEqual([['set_transfer_window_expanded',true],
   ['set_transfer_window_expanded',false],['set_transfer_window_expanded',true],['set_transfer_window_expanded',false]]));
});

test('expanded right-docked resize persists the dragged size once on release',async()=>{
 setView(680,680);
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),mini_side:'right'}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 const handle=screen.getByLabelText('Изменить размер');
 await waitFor(()=>expect(handle.classList.contains('mini-resize-left')).toBe(true));
 fireEvent(handle,new MouseEvent('pointerdown',{bubbles:true,screenX:500,screenY:680}));
 fireEvent(handle,new MouseEvent('pointerup',{bubbles:true,screenX:430,screenY:720}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('resize_transfer_window',750,720));
});

test('a large window shows the controls even when the snapshot still says collapsed',async()=>{
 setView(330,420);
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),mini_collapsed:true}:{};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByLabelText('Мини-окно автопередачи')).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Развернуть пульт'})).toBeNull();
 expect(screen.getByRole('button',{name:/Автоотправка/})).toBeTruthy();
});

test('a tab-sized window shows only the handle and an unmeasured one keeps the panel',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),mini_collapsed:false}:{};
 });
 setView(28,100);
 const tab=render(<TransferMini call={call}/>);
 expect(await screen.findByRole('button',{name:'Развернуть пульт'})).toBeTruthy();
 expect(screen.queryByLabelText('Мини-окно автопередачи')).toBeNull();
 tab.unmount();
 setView(0,0);
 render(<TransferMini call={call}/>);
 expect(await screen.findByLabelText('Мини-окно автопередачи')).toBeTruthy();
});

test('home has no close button and settings pages do not stack overlays',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?state():{};
 });
 render(<TransferMini call={call}/>);
 expect(screen.queryByRole('button',{name:'Скрыть мини-окно'})).toBeNull();
 expect((await screen.findByLabelText('Мини-окно автопередачи')).className).toContain('mini-astra');
 expect(screen.getByRole('button',{name:/STOP/})).toBeTruthy();
 fireEvent.click(await screen.findByRole('button',{name:'Настройки'}));
 expect(screen.getByText('Автоматизация')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Автоматизация/}));
 expect(screen.getByText(/запоминаются между обычными запусками/)).toBeTruthy();
 expect(screen.queryByLabelText('Подключение')).toBeNull();
});

test('logs page shows timeline and keeps sticky STOP',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='get_transfer_window_state')return state();
  if(method==='list_multi_agent_history')return {alias:null,items:[{task_id:'t1',alias:'Bridge',status:'sent',title:'Проверка логов',stored_at:1730000000}]};
  if(method==='copy_auto_transfer_diagnostics')return {text:'DIAG'};
  return {};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Логи'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_multi_agent_history','',20));
 expect(await screen.findByLabelText('Лента событий')).toBeTruthy();
 expect(screen.getByText(/Проверка логов/)).toBeTruthy();
 expect(screen.getByRole('button',{name:/STOP/})).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Скопировать технические логи'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('copy_auto_transfer_diagnostics',expect.anything()));
});

test('home CursorCLI chip uses CLI session readiness, not Desktop CDP',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{
   ...state(),
   automatic_cursor:{status:'Cursor недоступен',detail:'CDP down',available:false,reason:'cdp_down'},
   cursor_recovery:{state:'desktop_cdp_unsupported',message:'Desktop CDP на этой сборке Cursor не поддержан'},
   cursor_cli_sessions:{available:true,selected_session_id:'sess-ready-001',sessions:[{session_id:'sess-ready-001',selectable:true,title:'CLI'}],model:'auto'},
   multi_agents:{agents:[{alias:'CursorCLI',executor:'cursor_cli',status:'available',availability:'available',detail:'cursor_cli_ready'}]},
  }:{};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByText('CLI онлайн')).toBeTruthy();
 expect(screen.getByText('GPT онлайн')).toBeTruthy();
 expect(screen.queryByText(/^Cursor недоступен$/)).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Настройки'}));
 fireEvent.click(screen.getByRole('button',{name:/Диагностика/}));
 expect(await screen.findByText(/Desktop CDP \(:9226\):/)).toBeTruthy();
 expect(screen.getByText(/Desktop CDP на этой сборке Cursor не поддержан/)).toBeTruthy();
 expect(screen.getByText(/CursorCLI: онлайн/)).toBeTruthy();
});

test('home CursorCLI chip warns when CLI session is missing even if Desktop CDP is up',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{
   ...state(),
   automatic_cursor:{status:'ok',available:true,reason:'same_chat',pin:'abc'},
   cursor_cli_sessions:{available:false,selected_session_id:'',sessions:[],model:'auto'},
   multi_agents:{agents:[]},
  }:{};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByText('CLI нет сессии')).toBeTruthy();
 expect(screen.queryByText('CLI онлайн')).toBeNull();
});

test.each([280,450,520])('home at %spx keeps controls without horizontal overflow',async(width)=>{
 setView(width,560);
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  return method==='get_transfer_window_state'?{...state(),mini_size:[width,560]}:{};
 });
 const {container}=render(<TransferMini call={call}/>);
 const root=await screen.findByLabelText('Мини-окно автопередачи');
 Object.defineProperty(root,'clientWidth',{configurable:true,value:width});
 Object.defineProperty(root,'scrollWidth',{configurable:true,value:width});
 expect(screen.getByRole('button',{name:/Автоотправка/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/Автовозврат/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/STOP/})).toBeTruthy();
 expect(screen.getByRole('button',{name:'История'})).toBeTruthy();
 expect(screen.getByRole('button',{name:'Логи'})).toBeTruthy();
 expect(screen.getByRole('button',{name:'Настройки'})).toBeTruthy();
 expect(container.querySelector('.mini-matrix')).toBeTruthy();
 expect(root.scrollWidth).toBeLessThanOrEqual(root.clientWidth);
});

test('home shows active and pending task counts and opens Tasks page',async()=>{
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity')return {items:[
   {task_id:'t1',alias:'Codex',kind:'message',detail:'Hel',at_ms:1},
   {task_id:'t1',alias:'Codex',kind:'message',detail:'lo world',at_ms:2},
   {task_id:'t1',alias:'Codex',kind:'command',summary:'git status',detail:'git status',at_ms:3},
  ]};
  if(method==='get_transfer_window_state')return {...state(),multi_agents:{
   max_parallel:2,
   agents:[{alias:'Codex',executor:'codex',status:'busy',busy:true,current_title:'Пишет UI',
    current_task_id:'t1',current_started_at_ms:Date.now()-65000,queue_length:1,
    queue:[{task_id:'t2',title:'Следующая задача'}]},
    {alias:'CursorCLI',executor:'cursor_cli',status:'available',busy:false,queue_length:0,queue:[]}],
  }};
  return {};
 });
 render(<TransferMini call={call}/>);
 expect(await screen.findByText(/1 активн/i)).toBeTruthy();
 expect(screen.getByText(/1 в очереди/i)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Задачи'}));
 await screen.findByText('Задачи',{selector:'.mini-page-heading'});
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_transfer_window_expanded',true));
 expect(await screen.findByText('Пишет UI')).toBeTruthy();
 expect(screen.getByText('Следующая задача')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Остановить Codex/i}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_multi_agent','Codex'));
 fireEvent.click(screen.getByRole('button',{name:/Отменить/i}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('cancel_multi_agent_task','t2'));
 const codexCard=screen.getByText('Пишет UI').closest('li') as HTMLElement;
 fireEvent.click(within(codexCard).getByText(/Активность/i));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_task_activity','Codex','t1',80));
 expect(await screen.findByText(/Hello world/i)).toBeTruthy();
 expect(screen.getAllByText(/git status/i).length).toBeGreaterThan(0);
});

test('Tasks page can change max parallel defaulting from state',async()=>{
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity')return {items:[]};
  if(method==='set_max_parallel')return {max_parallel:args[0],multi_agents:{max_parallel:args[0],agents:[]}};
  return method==='get_transfer_window_state'
   ?{...state(),multi_agents:{max_parallel:2,agents:[{alias:'Codex',executor:'codex',status:'available',busy:false,queue:[]}]}}
   :{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Задачи'}));
 const select=await screen.findByLabelText(/Параллелизм/i);
 expect((select as HTMLSelectElement).value).toBe('2');
 fireEvent.change(select,{target:{value:'3'}});
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_max_parallel',3));
});

test('Tasks page lists busy agents first and collapses free ones',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_multi_agent_history')return {alias:null,items:[]};
  if(method==='list_task_activity')return {items:[{kind:'command',detail:'**ok** `x`',summary:'run'}]};
  return method==='get_transfer_window_state'?{...state(),multi_agents:{max_parallel:2,agents:[
   {alias:'IdleOne',executor:'codex',status:'available',busy:false,queue:[]},
   {alias:'BusyOne',executor:'codex',status:'busy',busy:true,current_title:'Работает',current_task_id:'t1',queue:[]},
   {alias:'IdleTwo',executor:'cursor_cli',status:'available',busy:false,queue:[]},
  ]}}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Задачи'}));
 const active=await screen.findByLabelText('Активные исполнители');
 expect(within(active).getByText('BusyOne')).toBeTruthy();
 expect(within(active).queryByText('IdleOne')).toBeNull();
 expect(screen.getByText(/Свободные · 2/)).toBeTruthy();
 fireEvent.click(screen.getByText(/Свободные · 2/));
 expect(within(screen.getByLabelText('Свободные исполнители')).getByText('IdleOne')).toBeTruthy();
 fireEvent.click(within(active).getByText(/Активность/i));
 expect(await screen.findByText('Команда')).toBeTruthy();
 expect(screen.getByText('ok').tagName).toBe('STRONG');
});

const isolatedChats=()=>({
 isolated:true,
 selected_binding_id:'bind-a',
 channels:[
  {binding_id:'bind-a',pin:'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',state:'connected',
   execution:'idle',auto_send:'on',auto_return:'disarmed',channel_stopped:false},
  {binding_id:'bind-b',pin:'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',state:'connected',
   execution:'running',auto_send:'disarmed',auto_return:'on',channel_stopped:false},
 ]
});

test('single-channel mini pult has no chat switcher or chats page',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?state():{items:[]});
 render(<TransferMini call={call}/>);
 expect(await screen.findByText('Bridge')).toBeTruthy();
 expect(screen.queryByRole('button',{name:/Текущая беседа/})).toBeNull();
 expect(screen.queryByRole('button',{name:'Подключить чат'})).toBeNull();
 expect(screen.queryByRole('heading',{name:'Чаты'})).toBeNull();
});

test('isolated mini pult lists real channels and switches the displayed conversation',async()=>{
 let selected='bind-a';
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='select_gpt_channel_view'){
   selected=String(args[0]||'');
   return {...isolatedChats(),selected_binding_id:selected};
  }
  if(method==='get_transfer_window_state')return {...state(),gpt_channels:{...isolatedChats(),selected_binding_id:selected}};
  return {items:[]};
 });
 render(<TransferMini call={call}/>);
 const switcher=await screen.findByRole('button',{name:/Текущая беседа/});
 expect(switcher.textContent).toMatch(/aaaaaaaa/);
 expect(screen.queryByRole('button',{name:'Подключить чат'})).toBeNull();
 fireEvent.click(switcher);
 expect(await screen.findByText('Чаты',{selector:'.mini-page-heading'})).toBeTruthy();
 expect(screen.queryByRole('button',{name:/Чаты ·/})).toBeNull();
 expect(screen.queryByRole('button',{name:'Подключить чат'})).toBeNull();
 const list=screen.getByRole('list',{name:'Подключённые беседы'});
 expect(within(list).getByText(/aaaaaaaa/)).toBeTruthy();
 expect(within(list).getByText(/bbbbbbbb/)).toBeTruthy();
 expect(within(list).getAllByText(/Подключён/).length).toBeGreaterThan(0);
 expect(within(list).getByText(/Выполняется/)).toBeTruthy();
 expect(within(list).getByText(/Автоотправка вкл/)).toBeTruthy();
 expect(within(list).getByText(/Автовозврат вкл/)).toBeTruthy();
 expect(within(list).getByRole('button',{name:/aaaaaaaa Подключён/}).getAttribute('aria-pressed')).toBe('true');
 fireEvent.click(within(list).getByRole('button',{name:/bbbbbbbb Подключён/}));
 expect(call).toHaveBeenCalledWith('select_gpt_channel_view','bind-b');
 expect(await screen.findByRole('button',{name:/Текущая беседа/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/Текущая беседа/}).textContent).toMatch(/bbbbbbbb/);
});

function isolatedMiniCall(){
 let selected='bind-a';
 const channels=isolatedChats().channels.map(row=>({...row}));
 const snapshot=()=>({...state(),gpt_channels:{isolated:true,selected_binding_id:selected,channels:channels.map(row=>({...row}))}});
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='select_gpt_channel_view'){
   selected=String(args[0]||'');
   return {...isolatedChats(),selected_binding_id:selected,channels:channels.map(row=>({...row}))};
  }
  const target=channels.find(row=>row.binding_id===String(args[0]||''));
  if(method==='arm_channel_automatic_send'&&target){target.auto_send='on';target.channel_stopped=false;target.execution='idle';}
  if(method==='disarm_channel_automatic_send'&&target)target.auto_send='disarmed';
  if(method==='arm_channel_gpt_return'&&target){target.auto_return='on';target.channel_stopped=false;}
  if(method==='disarm_channel_gpt_return'&&target)target.auto_return='disarmed';
  if(method==='stop_gpt_channel'&&target){target.channel_stopped=true;target.auto_send='disarmed';target.auto_return='disarmed';target.execution='stopped';}
  if(method==='resume_gpt_channel'&&target){target.channel_stopped=false;target.execution='idle';}
  if(method==='get_transfer_window_state')return snapshot();
  return {items:[]};
 });
 return {call,channels,snapshot};
}

test('isolated mini pult shows the selected chat automation and keeps peer prefs',async()=>{
 const {call,channels}=isolatedMiniCall();
 render(<TransferMini call={call}/>);
 expect(await screen.findByRole('button',{name:/Текущая беседа/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/Автоотправка/}).getAttribute('aria-pressed')).toBe('true');
 expect(screen.getByRole('button',{name:/Автовозврат/}).getAttribute('aria-pressed')).toBe('false');
 fireEvent.click(screen.getByRole('button',{name:/Автоотправка/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('disarm_channel_automatic_send','bind-a'));
 await waitFor(()=>expect(screen.getByRole('button',{name:/Автоотправка/}).getAttribute('aria-pressed')).toBe('false'));
 expect(channels.find(row=>row.binding_id==='bind-b')?.auto_send).toBe('disarmed');
 expect(channels.find(row=>row.binding_id==='bind-b')?.auto_return).toBe('on');
 expect(call.mock.calls.some(row=>row[0]==='stop_automatic_send'||row[0]==='arm_automatic_send')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:/Автовозврат/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('arm_channel_gpt_return','bind-a'));
 fireEvent.click(screen.getByRole('button',{name:/Текущая беседа/}));
 fireEvent.click(within(await screen.findByRole('list',{name:'Подключённые беседы'})).getByRole('button',{name:/bbbbbbbb Подключён/}));
 expect(await screen.findByRole('button',{name:/Текущая беседа bbbbbbbb/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/Автоотправка/}).getAttribute('aria-pressed')).toBe('false');
 expect(screen.getByRole('button',{name:/Автовозврат/}).getAttribute('aria-pressed')).toBe('true');
});

test('isolated channel STOP is distinct from global STOP and resume does not replay',async()=>{
 const {call,channels}=isolatedMiniCall();
 render(<TransferMini call={call}/>);
 const channelStop=await screen.findByRole('button',{name:/STOP чата/});
 const globalStop=screen.getByRole('button',{name:/STOP всех/});
 expect(channelStop).toBeTruthy();
 expect(globalStop).toBeTruthy();
 expect(channelStop.className).not.toBe(globalStop.className);
 fireEvent.click(channelStop);
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_gpt_channel','bind-a'));
 expect(call.mock.calls.some(row=>row[0]==='stop_multi_agent')).toBe(false);
 expect(await screen.findByRole('button',{name:/Возобновить чат/})).toBeTruthy();
 expect(channels.find(row=>row.binding_id==='bind-b')?.channel_stopped).toBe(false);
 expect(channels.find(row=>row.binding_id==='bind-b')?.auto_return).toBe('on');
 fireEvent.click(screen.getByRole('button',{name:/Возобновить чат/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('resume_gpt_channel','bind-a'));
 expect(call.mock.calls.some(row=>row[0]==='arm_channel_automatic_send'&&row[1]==='bind-a')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:/STOP всех/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_multi_agent',''));
});

test('isolated chats page renames and disconnects one conversation from a compact menu',async()=>{
 let selected='bind-a';
 const channels=isolatedChats().channels.map(row=>({...row,label:''}));
 const snapshot=()=>({...state(),gpt_channels:{isolated:true,selected_binding_id:selected,
  channels:channels.filter(row=>row.state!=='disconnected').map(row=>({...row}))}});
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='select_gpt_channel_view'){selected=String(args[0]||'');return snapshot().gpt_channels;}
  if(method==='rename_gpt_channel'){
   const row=channels.find(item=>item.binding_id===String(args[0]||''));
   if(row)row.label=String(args[1]||'');
   return snapshot().gpt_channels;
  }
  if(method==='disconnect_gpt_channel'){
   const row=channels.find(item=>item.binding_id===String(args[0]||''));
   if(row)row.state='disconnected';
   if(selected===String(args[0]||''))selected=channels.find(item=>item.state!=='disconnected')?.binding_id||'';
   return snapshot().gpt_channels;
  }
  if(method==='get_transfer_window_state')return snapshot();
  return {items:[]};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:/Текущая беседа/}));
 const list=await screen.findByRole('list',{name:'Подключённые беседы'});
 expect(screen.getByRole('button',{name:/STOP чата/})).toBeTruthy();
 expect(screen.getByRole('button',{name:/STOP всех/})).toBeTruthy();
 fireEvent.click(within(list).getByRole('button',{name:'Меню aaaaaaaa'}));
 fireEvent.click(screen.getByRole('menuitem',{name:'Переименовать'}));
 const field=await screen.findByLabelText('Имя беседы aaaaaaaa');
 fireEvent.change(field,{target:{value:'Bridge'}});
 fireEvent.click(screen.getByRole('button',{name:'Сохранить имя'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('rename_gpt_channel','bind-a','Bridge'));
 expect(await within(list).findByText('Bridge')).toBeTruthy();
 expect(within(list).getByText(/bbbbbbbb/)).toBeTruthy();
 fireEvent.click(within(list).getByRole('button',{name:'Меню aaaaaaaa'}));
 fireEvent.click(screen.getByRole('menuitem',{name:'Отключить'}));
 expect(call.mock.calls.some(row=>row[0]==='disconnect_gpt_channel')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Подтвердить отключение'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('disconnect_gpt_channel','bind-a'));
 await waitFor(()=>expect(within(screen.getByRole('list',{name:'Подключённые беседы'})).queryByText('Bridge')).toBeNull());
 expect(within(screen.getByRole('list',{name:'Подключённые беседы'})).getByText(/bbbbbbbb/)).toBeTruthy();
 expect(screen.queryByRole('heading',{name:'Подключение'})).toBeNull();
});

test('single-channel mini pult keeps process-wide automation and one STOP',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?state():{items:[]});
 render(<TransferMini call={call}/>);
 expect(await screen.findByRole('button',{name:/Автоотправка/})).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Автоотправка/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('arm_automatic_send'));
 expect(call.mock.calls.some(row=>String(row[0]).includes('channel'))).toBe(false);
 expect(screen.queryByRole('button',{name:/STOP чата/})).toBeNull();
 expect(screen.queryByRole('button',{name:/STOP всех/})).toBeNull();
 expect(screen.queryByRole('button',{name:/Меню /})).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:/STOP/}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_multi_agent',''));
});
