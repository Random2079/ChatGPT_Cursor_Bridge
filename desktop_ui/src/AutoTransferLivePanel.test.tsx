// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {act,cleanup,render,screen,fireEvent,waitFor,within} from '@testing-library/react';
import {AutoTransferLivePanel} from './AutoTransferLivePanel';
import {AutoTransferPanel} from './AutoTransferPanel';
afterEach(()=>{cleanup();vi.useRealTimers();});

const choices=()=>({gpt:[{key:'gpt:a:t',pin:'a',title:'Main GPT',target_id:'t',status:'Открыт',available:true},
 {key:'gpt:b',pin:'b',title:'Saved closed',status:'Сохранён · закрыт',available:true}],
 cursor:[{key:'cursor-chat:w:c',pin:'c',title:'Bridge agent',status:'Открыт',available:true}],errors:[]});
const disconnected=()=>({state:'disconnected',preview:null,live_available:false});
function backend(state:any=disconnected()){
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return choices();
  return state;
 });return call;
}
async function openDiag(){
 const summary=screen.getByText('Диагностика');
 const details=summary.closest('details') as HTMLDetailsElement;
 if(!details.open)fireEvent.click(summary);
 return details;
}

test('unreadable GPT turn shows content recovery separately from confirmed pin',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  return {cursor_transport:'acp',state:'stopped',preview:null,confirmed_gpt_pin:'a',gpt_pin:'a',
   gpt_status:'content_unverified',source_ready:false,live_available:false,error:'message_content_missing'};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Дождитесь, пока текст/)).toBeTruthy();
 expect(await within(screen.getByLabelText('Статусы')).findByText(/Ждёт загрузки текста/)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
});

test('ACP verifies only GPT, exposes source readiness and no Cursor selector or pair send',async()=>{
 let bound=false;
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:'cursor-chat:w:c'}};
  if(method==='auto_connect_auto_transfer_chats'){expect(args).toEqual(['gpt:a:t','']);bound=true;}
  return {cursor_transport:'acp',state:'stopped',preview:null,live_available:false,acp_handoff_available:true,
   confirmed_gpt_pin:bound?'a':null,opened_gpt_target_id:bound?'t':null,source_ready:bound,
   baseline_required:!bound,acp_live:{state:'complete',matched:true,answer:'OK'}};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Ожидание новой команды @Cursor/,{},{timeout:5000})).toBeTruthy();
 expect(screen.queryByLabelText('Cursor-чат')).toBeNull();
 expect(screen.queryByText('Проверить чаты')).toBeNull();
 expect(call.mock.calls.some(c=>['start_auto_transfer_live','start_acp_live_test'].includes(c[0]))).toBe(false);
});

test('ACP pair preview requires exact one-pair consent and Stop uses ACP stop',async()=>{
 const preview={operation_id:'acp1',gpt_pin:'a',cursor_pin:'acp:bridge',payload:'Exact task',sha256:'sha',source_message_id:'m1'};
 const call=backend({cursor_transport:'acp',state:'observing',observing:true,live_available:true,acp_handoff_available:true,
  preview,gpt_pin:'a',confirmed_gpt_pin:'a',opened_gpt_target_id:'t',source_ready:true});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 const button=await screen.findByText('Разрешить одну передачу');
 await waitFor(()=>expect((button as HTMLButtonElement).disabled).toBe(false));
 fireEvent.click(button);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='start_acp_pair_live')).toEqual([
  ['start_acp_pair_live','acp1',true,'a','acp:bridge']]));
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('ACP shows verified GPT pin separately from missing baseline',async()=>{
 const call=backend({cursor_transport:'acp',state:'stopped',preview:null,confirmed_gpt_pin:'a',gpt_pin:'a',
  opened_gpt_target_id:'t',source_ready:false,baseline_required:true,error:'Граница GPT не видна',
  acp_live:{state:'complete',matched:true,answer:'OK'}});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/отметит уже видимые сообщения|Подключите чат/i)).toBeTruthy();
 expect(screen.getByText('Диагностика').closest('details')?.textContent).toContain('Граница GPT не видна');
 expect(within(screen.getByLabelText('Статусы')).queryByText(/Граница GPT не видна/)).toBeNull();
 expect(screen.queryByText(/^Готов$/)).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('normal entry has real saved chat choices, no offline UI and no automatic send',async()=>{
 const call=backend();render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 await screen.findByText(/Saved closed/);
 expect(screen.queryByText(/Учебный прототип/)).toBeNull();expect(screen.queryByText(/offline:gpt/)).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('explicit selection opens named saved chat plus exact Cursor ID without send',async()=>{
 const call=backend();render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText(/Saved closed/);
 fireEvent.change(screen.getByLabelText('GPT-чат'),{target:{value:'gpt:b'}});
 fireEvent.change(screen.getByLabelText('Cursor-чат'),{target:{value:'cursor-chat:w:c'}});
 await waitFor(()=>expect(call).toHaveBeenCalledWith('auto_connect_auto_transfer_chats','gpt:b','cursor-chat:w:c'));
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('discovered chats are selectable without a manual URL form',async()=>{
 const call=backend();render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText(/Saved closed/);
 await openDiag();
 expect(screen.queryByText('Добавить чат GPT по ссылке')).toBeNull();
 expect(screen.queryByLabelText('Ссылка GPT-чата')).toBeNull();
 expect(screen.getByLabelText('GPT-чат')).toBeTruthy();
});

test('existing preview binds displayed chat IDs and requires one consent',async()=>{
 const preview={operation_id:'one',gpt_pin:'a',cursor_pin:'c',payload:'Exact task',sha256:'sha'};
 const call=backend({state:'idle',observing:true,live_available:true,preview,gpt_pin:'a',cursor_pin:'c',gpt_target_id:'t'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 const button=await screen.findByText('Разрешить одну передачу');
 await waitFor(()=>expect((button as HTMLButtonElement).disabled).toBe(false));
 fireEvent.click(button);fireEvent.click(button);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='start_auto_transfer_live')).toEqual([
  ['start_auto_transfer_live','one',true,'a','c']]));
});

test('changing a chat hides only unconfirmed preview; never clears or confirms journal',async()=>{
 const preview={operation_id:'one',gpt_pin:'a',cursor_pin:'c',payload:'Old task',sha256:'sha'};
 const call=backend({state:'idle',observing:true,live_available:true,preview,gpt_pin:'a',cursor_pin:'c',gpt_target_id:'t'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText('Разрешить одну передачу');
 fireEvent.change(screen.getByLabelText('GPT-чат'),{target:{value:'gpt:b'}});
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('uncertain and unavailable CDP do not enable permission',async()=>{
 const call=backend({state:'uncertain',operation_id:'u1',error:'CDP unavailable',preview:null,live_available:false});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Незавершённая попытка u1.*CDP unavailable/i)).toBeTruthy();
 expect(screen.getByText('Проверить незавершённую попытку')).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
});

test('GPT return ACK timeout shows an explicit close button without send',async()=>{
 const call=backend({state:'uncertain',operation_id:'b4f0855a-03ad-4376-a236-bb130621a7db',
  unsent_close_kind:'gpt_return_ack',error:'Отправка ответа Cursor в GPT не подтверждена (ACK timeout). Повтор запрещён.',
  preview:null,live_available:false});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByRole('button',{name:'Закрыть незавершённую попытку'})).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live'||c[0]==='start_acp_pair_live'||c[0]==='finish_auto_transfer_unsent')).toBe(false);
});

test('Cursor error preserves independently verified GPT status and forbids send',async()=>{
 const call=backend({state:'disconnected',connection_state:'error',connection_error_domain:'cursor',confirmed_gpt_pin:'a',gpt_pin:'a',
  confirmed_cursor_pin:null,error:'Cursor pin не подтверждён',live_available:false,preview:null});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await within(screen.getByLabelText('Статусы')).findByText(/Подключён · Main GPT/)).toBeTruthy();
 expect(screen.getByText(/Требуется действие/)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('persisted uncertain error is identified by its original task without retry',async()=>{
 const call=backend({state:'uncertain',operation_id:'old-task-id',error:'composer_changed_before_click',preview:null,live_available:false});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Сохранённая ошибка: old-task-id/)).toBeTruthy();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('explicit baseline marks current history read, never grants a send, and shows ready',async()=>{
 const ready={state:'observing',observing:true,baseline_required:false,gpt_pin:'a',cursor_pin:'c',preview:null};
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='initialize_auto_transfer_baseline')return ready;
  return {state:'idle',observing:false,baseline_required:true,can_initialize_baseline:true,gpt_pin:'a',cursor_pin:'c',preview:null};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 const button=await screen.findByText('Отметить видимые сообщения и ждать новые');
 await waitFor(()=>expect((button as HTMLButtonElement).disabled).toBe(false));
 expect(screen.getByText(/отметит уже видимые сообщения|Подключите чат/i)).toBeTruthy();
 expect(call.mock.calls.some(c=>c[0]==='initialize_auto_transfer_baseline')).toBe(false);
 fireEvent.click(button);fireEvent.click(button);
 expect(await screen.findByText(/^Готов$/)).toBeTruthy();
 expect(call.mock.calls.filter(c=>c[0]==='initialize_auto_transfer_baseline')).toEqual([['initialize_auto_transfer_baseline','a','c',true]]);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('baseline failure keeps history unapproved and cannot show ready or send',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='initialize_auto_transfer_baseline')throw Error('Ответ GPT ещё не завершён');
  return {state:'idle',baseline_required:true,can_initialize_baseline:true,gpt_pin:'a',cursor_pin:'c',preview:null};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 const button=await screen.findByText('Отметить видимые сообщения и ждать новые');
 await waitFor(()=>expect((button as HTMLButtonElement).disabled).toBe(false));
 fireEvent.click(button);
 await screen.findByRole('alert');
 expect(screen.queryByText(/^Готов$/)).toBeNull();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('embedded Cursor marker explains rejection without offering a send',async()=>{
 const call=backend({state:'observing',observing:true,preview:null,observation_note:{code:'cursor_header_not_first',message_id:'five',
  message:'Первая строка всего сообщения должна быть @Cursor, без вступления.'}});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await openDiag();
 expect(await screen.findByText(/five/)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('Stop uses operation and locks selectors while execution is active',async()=>{
 const call=backend({state:'waiting_cursor',operation_id:'one',permitted:true,recipient:'Cursor'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByText('Остановить'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_auto_transfer_live','one'));
 expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).disabled).toBe(true);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('discovery updates the picker with a newly visible GPT chat',async()=>{
 let finish:(value:any)=>void=()=>{};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return args[0]==='auto'?new Promise(resolve=>{finish=resolve;}):choices();
  return disconnected();
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText(/Saved closed/);
 await act(async()=>finish({...choices(),gpt:[...choices().gpt,{key:'gpt:new',pin:'new',title:'New chat',available:true}]}));
 expect(await screen.findByRole('option',{name:/New chat/})).toBeTruthy();
});

test('restart restores saved choices and automatically binds read-only, without permission',async()=>{
 const call=vi.fn(async(method:string,..._args:any[])=>method==='list_auto_transfer_chats'
  ?{...choices(),selected:{gpt_key:'gpt:b',cursor_key:'cursor-chat:w:c'}}:disconnected());
 const first=render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await waitFor(()=>expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).value).toBe('gpt:b'));
 first.unmount();render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await waitFor(()=>expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).value).toBe('gpt:b'));
 expect((screen.getByLabelText('Cursor-чат') as HTMLSelectElement).value).toBe('cursor-chat:w:c');
 await waitFor(()=>expect(call).toHaveBeenCalledWith('auto_connect_auto_transfer_chats','gpt:b','cursor-chat:w:c'));
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('discovery repeats at bounded intervals and stops on unmount',async()=>{
 vi.useFakeTimers();const call=backend();const panel=render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
 expect(call.mock.calls.filter(c=>c[0]==='list_auto_transfer_chats'&&c[1]==='auto')).toHaveLength(1);
 await act(async()=>{await vi.advanceTimersByTimeAsync(4999);});
 expect(call.mock.calls.filter(c=>c[0]==='list_auto_transfer_chats'&&c[1]==='auto')).toHaveLength(1);
 await act(async()=>{await vi.advanceTimersByTimeAsync(1);});
 expect(call.mock.calls.filter(c=>c[0]==='list_auto_transfer_chats'&&c[1]==='auto')).toHaveLength(2);
 panel.unmount();const before=call.mock.calls.length;
 await vi.advanceTimersByTimeAsync(30000);expect(call.mock.calls.length).toBe(before);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('blocked restart cannot automatically connect saved preferences',async()=>{
 const call=vi.fn(async(method:string)=>method==='list_auto_transfer_chats'
  ?{...choices(),selected:{gpt_key:'gpt:b',cursor_key:'cursor-chat:w:c'}}:{state:'paused_restart',preview:null});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/незавершённая попытка/i)).toBeTruthy();
 await new Promise(resolve=>setTimeout(resolve,350));
 expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).disabled).toBe(true);
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats')).toBe(false);
});

test('persisted owner choice overrides stale connected Main after panel restart',async()=>{
 const call=vi.fn(async(method:string)=>method==='list_auto_transfer_chats'
  ?{...choices(),selected:{gpt_key:'gpt:b',cursor_key:''}}
  :method==='auto_connect_auto_transfer_chats'
   ?{state:'disconnected',connection_state:'gpt_ready',confirmed_gpt_pin:'b',opened_gpt_target_id:'tb'}
   :{state:'observing',observing:true,gpt_pin:'a',gpt_target_id:'t',cursor_pin:'c'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await waitFor(()=>expect(call).toHaveBeenCalledWith('auto_connect_auto_transfer_chats','gpt:b',''));
 expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).value).toBe('gpt:b');
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('failed selection stays selected and cannot reuse old Main preview',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='auto_connect_auto_transfer_chats')throw Error('Выбранный чат недоступен');
  return {state:'idle',observing:true,gpt_pin:'a',gpt_target_id:'t',cursor_pin:'c',
   preview:{operation_id:'old',gpt_pin:'a',cursor_pin:'c',payload:'Old Main task',sha256:'sha'}};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText('Разрешить одну передачу');
 fireEvent.change(screen.getByLabelText('GPT-чат'),{target:{value:'gpt:b'}});
 await screen.findByRole('alert');
 expect((screen.getByLabelText('GPT-чат') as HTMLSelectElement).value).toBe('gpt:b');
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('connect shows immediately, suppresses queued polls, and does not reconnect source-only ready',async()=>{
 vi.useFakeTimers();let finish:(r:any)=>void=()=>{};
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='auto_connect_auto_transfer_chats')return new Promise(resolve=>{finish=resolve;});
  return disconnected();
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
 fireEvent.change(screen.getByLabelText('GPT-чат'),{target:{value:'gpt:b'}});
 expect(screen.getAllByText(/Проверяю/).length).toBeGreaterThan(0);
 await act(async()=>{await vi.advanceTimersByTimeAsync(5000);});
 expect(call.mock.calls.filter(c=>c[0]==='get_auto_transfer_live_state')).toHaveLength(1);
 await act(async()=>{finish({state:'disconnected',connection_state:'gpt_ready',confirmed_gpt_pin:'b',opened_gpt_target_id:'tb',selected_cursor_key:'',
  selection:{gpt_key:'gpt:b:tb',cursor_key:''},chat_list:{...choices(),gpt:[{key:'gpt:b:tb',pin:'b',title:'Saved closed',available:true,target_id:'tb'}]}});});
 expect(call.mock.calls.filter(c=>c[0]==='auto_connect_auto_transfer_chats')).toHaveLength(1);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('unsent closure requires readonly inspection then a separate owner confirmation',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='prepare_auto_transfer_unsent')return {preview_id:'closure',task_id:'old-task',attempt_id:'attempt',cursor_pin:'c',summary:'Черновик сохранится',payload_sha256:'sha'};
  if(method==='finish_auto_transfer_unsent')return {state:'stopped',closure_outcome:'abandoned'};
  return {state:'uncertain',operation_id:'old-task',preview:null};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByText('Проверить незавершённую попытку'));
 const confirm=await screen.findByRole('button',{name:'Закрыть попытку'});
 expect(call.mock.calls.some(c=>c[0]==='finish_auto_transfer_unsent')).toBe(false);
 fireEvent.click(confirm);fireEvent.click(confirm);
 expect(await screen.findByText(/Ожидание новой команды @Cursor/)).toBeTruthy();
 expect(call.mock.calls.filter(c=>c[0]==='finish_auto_transfer_unsent')).toEqual([['finish_auto_transfer_unsent','closure',true]]);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('Stop cancels pending finalization and failure keeps uncertain blocked',async()=>{
 let rejectFinish:(e:Error)=>void=()=>{};
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='prepare_auto_transfer_unsent')return {preview_id:'closure',task_id:'old',attempt_id:'attempt',cursor_pin:'c'};
  if(method==='finish_auto_transfer_unsent')return new Promise((_resolve,reject)=>{rejectFinish=reject;});
  if(method==='cancel_auto_transfer_unsent')return {cancelled:true};
  return {state:'uncertain',preview:null};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByText('Проверить незавершённую попытку'));
 fireEvent.click(await screen.findByRole('button',{name:'Закрыть попытку'}));
 fireEvent.click(screen.getByText('Отменить'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('cancel_auto_transfer_unsent'));
 await act(async()=>{rejectFinish(Error('Stop: блокировка сохранена'));});
 expect(await screen.findByRole('alert')).toHaveProperty('textContent','Error: Stop: блокировка сохранена');
 expect(screen.getByText(/незавершённая попытка/i)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('external abandonment replaces stale local error and never reconnects on restart',async()=>{
 vi.useFakeTimers();let completed=false;
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:'cursor-chat:w:c'}};
  if(method==='prepare_auto_transfer_unsent')throw Error('old composer_changed_before_click');
  return {state:completed?'stopped':'uncertain',operation_id:'old',closure_outcome:completed?'abandoned':null,preview:null};
 });
 const panel=render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
 fireEvent.click(screen.getByText('Проверить незавершённую попытку'));
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
 expect(screen.getByRole('alert').textContent).toContain('old composer');
 completed=true;
 await act(async()=>{await vi.advanceTimersByTimeAsync(1500);});
 expect(screen.getByText(/Ожидание новой команды @Cursor/)).toBeTruthy();
 expect(screen.queryByRole('alert')).toBeNull();
 expect(screen.queryByText('Проверить незавершённую попытку')).toBeNull();
 panel.unmount();render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(6000);});
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats'||c[0]==='start_auto_transfer_live')).toBe(false);
 fireEvent.click(screen.getByText('Проверить чаты'));
 await act(async()=>{await vi.advanceTimersByTimeAsync(1000);});
 expect(call).toHaveBeenCalledWith('auto_connect_auto_transfer_chats','gpt:a:t','cursor-chat:w:c');
 expect(call.mock.calls.filter(c=>c[0]==='auto_connect_auto_transfer_chats')).toHaveLength(1);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('ACP after abandoned reconnects to watch for a new @Cursor',async()=>{
 vi.useFakeTimers();
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  if(method==='auto_connect_auto_transfer_chats')
   return {cursor_transport:'acp',state:'observing',observing:true,source_ready:true,baseline_required:false,
    confirmed_gpt_pin:'a',opened_gpt_target_id:'t',gpt_pin:'a',preview:null,closure_outcome:'abandoned',
    operation_id:'b8bb4318-f83a-4d2d-9c27-0ef3a1032400'};
  return {cursor_transport:'acp',state:'stopped',closure_outcome:'abandoned',
   operation_id:'b8bb4318-f83a-4d2d-9c27-0ef3a1032400',preview:null,confirmed_gpt_pin:'a',
   opened_gpt_target_id:'t',observing:false,source_ready:false,baseline_required:false};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(0);});
 expect(screen.getByRole('button',{name:'Продолжить наблюдение'})).toBeTruthy();
 expect(screen.getByText(/Ожидание новой команды @Cursor/)).toBeTruthy();
 await act(async()=>{await vi.advanceTimersByTimeAsync(400);});
 expect(call).toHaveBeenCalledWith('auto_connect_auto_transfer_chats','gpt:a:t','');
 expect(screen.getByText(/Ожидание новой команды @Cursor/)).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Продолжить наблюдение'})).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='start_acp_pair_live'||c[0]==='start_auto_transfer_live')).toBe(false);
});

test('complete GPT draft return shows local answer status without send',async()=>{
 const call=backend({state:'complete',return_text:'BRIDGE_OK abc',gpt_return_status:'draft_inserted',preview:null,observing:true});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Вставлено в черновик/)).toBeTruthy();
 expect(screen.getByText('BRIDGE_OK abc')).toBeTruthy();
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live'||c[0]==='start_acp_pair_live')).toBe(false);
});

test('blocked attempt shows id and reason without auto-unlock or send',async()=>{
 const call=backend({state:'blocked',operation_id:'b8bb-blocked',error:'Закреплённое @Cursor-сообщение не видно',preview:null});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Незавершённая попытка b8bb-blocked\. Закреплённое @Cursor-сообщение не видно/i)).toBeTruthy();
 expect(screen.getByText(/автоматический сброс не делается/i)).toBeTruthy();
 expect(screen.getByText(/Попытка: b8bb-blocked/)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 expect(screen.queryByText('Проверить незавершённую попытку')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats')).toBe(false);
});

test('background Cursor has no transport selector',async()=>{
 const call=backend({cursor_transport:'acp',state:'idle'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await openDiag();
 expect(screen.queryByText('Способ Cursor')).toBeNull();
 expect(screen.queryByRole('radio')).toBeNull();
 expect(screen.queryByLabelText('Cursor-чат')).toBeNull();
});

test('ACP text test shows one operation and sends only after that confirmation',async()=>{
 const operationId='a'.repeat(32);
 const preview={operation_id:operationId,text:'Текстовый тест\nOperation: '+operationId,sha256:'b'.repeat(64),kind:'text-only'};
 let acp:any={state:'idle',preview:null,operation_id:null,answer:'',matched:false,error:''};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='prepare_acp_live_test')acp={state:'prepared',preview,operation_id:operationId,answer:'',matched:false,error:''};
  if(method==='start_acp_live_test')acp={state:'sending',preview:null,operation_id:operationId,answer:'',matched:false,error:''};
  return {state:'disconnected',preview:null,live_available:false,cursor_transport:'acp',acp_live_armed:false,acp_live:acp};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await openDiag();
 const prepare=await screen.findByRole('button',{name:'Подготовить один текстовый ACP-тест'});
 expect((prepare as HTMLButtonElement).disabled).toBe(false);
 expect(screen.queryByLabelText('Cursor-чат')).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='prepare_acp_live_test'||c[0]==='start_acp_live_test')).toBe(false);
 fireEvent.click(prepare);
 expect(await screen.findByText((_content,element)=>element?.tagName==='PRE'&&element.textContent===preview.text)).toBeTruthy();
 expect(call.mock.calls.filter(c=>c[0]==='start_acp_live_test')).toHaveLength(0);
 fireEvent.click(screen.getByRole('button',{name:'Разрешить одну текстовую отправку'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('start_acp_live_test',operationId,true));
 expect(call.mock.calls.filter(c=>c[0]==='start_acp_live_test')).toHaveLength(1);
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer_live')).toBe(false);
});

test('ACP baseline waits for closed uncertain and closes only after confirmation',async()=>{
 const operationId='8b81058be15346e692ee69d2a6f170c7';
 let stage:'idle'|'preview'|'closed'='idle';
 const closure={preview_id:'preview-1',operation_id:operationId,fingerprint:'fp-1',
  note:'acp_delivered_unconfirmed_v1:'+operationId+':запрос доставлен CLI, ответ не подтверждён протоколом',
  summary:'Запрос был доставлен CLI. Ответ не подтверждён протоколом. Повтор этой операции запрещён.'};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  if(method==='prepare_acp_delivered_closure')stage='preview';
  if(method==='confirm_acp_delivered_closure'){expect(args).toEqual(['preview-1',true]);stage='closed';}
  const acp=stage==='closed'
   ?{state:'closed_unconfirmed',operation_id:operationId,matched:false,answer:'искажённый ответ',closure_outcome:'abandoned',delivery:'delivered_unconfirmed',permissions:[],acp_closure:null}
   :{state:'uncertain',operation_id:operationId,matched:false,error:'Ответ не связан с session/request этой операции',answer:'искажённый ответ',permissions:[],
     acp_closure:stage==='preview'?closure:null};
  return {cursor_transport:'acp',state:'stopped',preview:null,baseline_required:true,can_initialize_baseline:stage==='closed',
   baseline_block_reason:stage==='closed'?'':'Journal pending/uncertain блокирует установку границы',
   gpt_pin:'a',confirmed_gpt_pin:'a',opened_gpt_target_id:'t',acp_live:acp};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByRole('button',{name:'Проверить незавершённую попытку'})).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Отметить видимые сообщения и ждать новые'})).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Проверить незавершённую попытку'}));
 expect(await screen.findByText(/Запрос уже ушёл в Cursor/)).toBeTruthy();
 await openDiag();
 expect(within(screen.getByText('Диагностика').closest('details') as HTMLElement).getByText('fp-1')).toBeTruthy();
 expect(call.mock.calls.some(c=>c[0]==='confirm_acp_delivered_closure'||c[0]==='initialize_acp_gpt_baseline'||c[0]==='start_acp_live_test')).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Закрыть попытку'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('confirm_acp_delivered_closure','preview-1',true));
 expect(await screen.findByText(/Отметить видимые сообщения и ждать новые/)).toBeTruthy();
 expect(call.mock.calls.filter(c=>c[0]==='confirm_acp_delivered_closure')).toHaveLength(1);
});

test('connection diagnostic is copied from Diagnostics and does not send',async()=>{
 const write=vi.fn(async()=>{});
 Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:write}});
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return choices();
  if(method==='copy_auto_transfer_diagnostics')return {text:'Диагностика автопередачи Bridge\nИтог: BLOCKED\nТекст задания: не включён'};
  return {state:'disconnected',preview:null,live_available:false,cursor_transport:'cdp'};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await openDiag();
 const button=await screen.findByRole('button',{name:'Скопировать диагностику подключения'});
 expect(screen.queryByRole('button',{name:'Скопировать отчёт'})).toBeNull();
 fireEvent.click(button);
 await waitFor(()=>expect(call).toHaveBeenCalledWith('copy_auto_transfer_diagnostics',''));
 await waitFor(()=>expect(write).toHaveBeenCalledWith(expect.stringContaining('Итог: BLOCKED')));
 expect(call.mock.calls.some(c=>['start_auto_transfer_live','start_acp_live_test','prepare_acp_live_test','initialize_auto_transfer_baseline'].includes(c[0]))).toBe(false);
 expect(await screen.findByText(/Скопировано/)).toBeTruthy();
});

test('main screen shows statuses and one safe send action without technical jargon',async()=>{
 const preview={operation_id:'one',gpt_pin:'a',cursor_pin:'c',payload:'Exact task',sha256:'deadbeef'};
 const call=backend({state:'observing',observing:true,live_available:true,preview,gpt_pin:'a',cursor_pin:'c',
  confirmed_gpt_pin:'a',confirmed_cursor_pin:'c',gpt_target_id:'t'});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Требуется действие/)).toBeTruthy();
 expect(screen.getByText(/Найдено новое задание/)).toBeTruthy();
 expect(screen.getByText('Разрешить одну передачу')).toBeTruthy();
 expect(within(screen.getByLabelText('Статусы')).queryByText(/SHA-256|CDP|fingerprint/i)).toBeNull();
 expect(within(screen.getByLabelText('Новое задание')).queryByText(/SHA-256|CDP|fingerprint/i)).toBeNull();
 expect(screen.getByText('Диагностика').closest('details')?.textContent).toMatch(/SHA-256/);
});

const watching=()=>({cursor_transport:'acp',state:'observing',observing:true,source_ready:true,
 confirmed_gpt_pin:'a',gpt_pin:'a',opened_gpt_target_id:'t',preview:null,live_available:false,
 observer_ready:true,baseline_required:false,cursor_cli_found:false});

test('one GPT chat is confirmed before rebind and send stays off',async()=>{
 let rebound=false;
 const disarmed={cursor_transport:'acp',state:'disconnected',preview:null,permitted:false,live_available:false,
  acp_live_armed:false,observing:false,gpt_status:'rebound_disarmed',confirmed_gpt_pin:'b',gpt_pin:'b',
  opened_gpt_target_id:'tb',chat_list:{gpt:[{key:'gpt:b:tb',pin:'b',title:'Side',target_id:'tb',status:'Открыт',available:true}],
   cursor:[],errors:[],selected:{gpt_key:'gpt:b:tb',cursor_key:''}},selection:{gpt_key:'gpt:b:tb',cursor_key:''}};
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  if(method==='propose_gpt_chat_rebind')return {proposal:'confirm_one',chats:[{key:'gpt:b:tb',pin:'b',target_id:'tb',title:'Side'}],instruction:''};
  if(method==='confirm_gpt_chat_rebind'){expect(args).toEqual(['b','tb']);rebound=true;return disarmed;}
  return rebound?disarmed:watching();
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Сменить GPT-чат'}));
 expect(await screen.findByText('Перейти на Side?')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Подтвердить смену'}));
 expect(await screen.findByText(/Чат сменён · отправка выключена/)).toBeTruthy();
 expect(screen.getByText(/Отправка выключена/)).toBeTruthy();
 expect(screen.queryByText('Разрешить одну передачу')).toBeNull();
 await new Promise(r=>setTimeout(r,400));
 const names=call.mock.calls.map(c=>c[0]);
 expect(names.filter(name=>name==='confirm_gpt_chat_rebind')).toHaveLength(1);
 expect(names.some(name=>['auto_connect_auto_transfer_chats','start_acp_pair_live','start_auto_transfer_live','start_acp_live_test'].includes(name))).toBe(false);
});

test('several GPT chats stay unselected until the user confirms, and cancel writes nothing',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  if(method==='propose_gpt_chat_rebind')return {proposal:'choose',chats:[
   {key:'gpt:b:tb',pin:'b',target_id:'tb',title:'Side'},
   {key:'gpt:c:tc',pin:'c',target_id:'tc',title:'Other'}],instruction:''};
  return watching();
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Сменить GPT-чат'}));
 expect(await screen.findByText(/случайный выбор не делается/)).toBeTruthy();
 const confirm=screen.getByRole('button',{name:'Подтвердить смену'}) as HTMLButtonElement;
 expect(confirm.disabled).toBe(true);
 expect((screen.getByRole('radio',{name:'Side'}) as HTMLInputElement).checked).toBe(false);
 fireEvent.click(screen.getByRole('button',{name:'Отмена'}));
 expect(screen.queryByRole('radio',{name:'Side'})).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='confirm_gpt_chat_rebind'||String(c[0]).startsWith('start_'))).toBe(false);
});

test('missing GPT chat shows the Bridge profile instruction',async()=>{
 const call=vi.fn(async(method:string)=>{
  if(method==='list_auto_transfer_chats')return {...choices(),selected:{gpt_key:'gpt:a:t',cursor_key:''}};
  if(method==='propose_gpt_chat_rebind')return {proposal:'none',chats:[],instruction:'Откройте чат в профиле Bridge, порт 9222, и снова нажмите «Сменить GPT-чат».'};
  return watching();
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Сменить GPT-чат'}));
 expect(await screen.findByText(/профиле Bridge, порт 9222/)).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Подтвердить смену'})).toBeNull();
});
