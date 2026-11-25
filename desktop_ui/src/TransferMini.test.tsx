// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {TransferMini} from './TransferMini';
afterEach(()=>{cleanup();vi.useRealTimers();});

const state=()=>({state:'watching',transfer_source:'extension',extension:{installed:true,recording:true,pin_match:true,captured:0},
 cursor_transport:'acp',mini_cli_found:true,automatic_send:{mode:'disarmed',detail:'Автоотправка выключена'}});

test('reveal immediately refreshes shared state without waiting for the one second timer',async()=>{
 let collapsed=true;
 const call=vi.fn(async(method:string)=>{
  if(method==='collapse_transfer_window')collapsed=false;
  return method==='get_transfer_window_state'?{...state(),mini_collapsed:collapsed}:{};
 });
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Развернуть пульт'}));
 await screen.findByLabelText('Мини-окно автопередачи');
 expect(call.mock.calls.filter(c=>c[0]==='get_transfer_window_state')).toHaveLength(2);
 expect(call.mock.calls.some(c=>c[0].startsWith('start_')||c[0]==='auto_connect_auto_transfer_chats')).toBe(false);
});

test('a delayed pre-action snapshot cannot undo a successful reveal',async()=>{
 vi.useFakeTimers();let reads=0;let resolveOld!:(value:any)=>void;
 const call=vi.fn(async(method:string)=>{
  if(method!=='get_transfer_window_state')return {};
  reads++;
  if(reads===2)return new Promise(resolve=>{resolveOld=resolve;});
  return {...state(),mini_collapsed:reads===1};
 });
 render(<TransferMini call={call}/>);
 await act(async()=>{});
 await act(async()=>{await vi.advanceTimersByTimeAsync(1000);});
 fireEvent.click(screen.getByRole('button',{name:'Развернуть пульт'}));
 await act(async()=>{});
 expect(screen.getByLabelText('Мини-окно автопередачи')).toBeTruthy();
 await act(async()=>resolveOld({...state(),mini_collapsed:true}));
 expect(screen.queryByRole('button',{name:'Развернуть пульт'})).toBeNull();
});

test('extension recording is shown and the old chrome route is not called',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?state():{});
 render(<TransferMini call={call}/>);
 expect(await screen.findByText(/Источник: расширение/)).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Восстановить привязку'})).toBeNull();
 expect(screen.queryByText(/Граница/)).toBeNull();
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats'||String(c[0]).startsWith('start_'))).toBe(false);
});

test('cursor chat choice is saved without connecting or allowing a transfer',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?{...state(),automatic_cursor_chats:[{key:'cursor-chat:wb:cur-a',title:'First',status:'Открыт',available:true}],automatic_cursor:{key:'',detail:'Чат Cursor не выбран'}}:{});
 render(<TransferMini call={call}/>);
 fireEvent.change(await screen.findByLabelText('Чат Cursor для автоотправки'),{target:{value:'cursor-chat:wb:cur-a'}});
 await waitFor(()=>expect(call).toHaveBeenCalledWith('select_automatic_cursor_chat','cursor-chat:wb:cur-a'));
 fireEvent.click(screen.getByText('Обновить чаты Cursor'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('list_automatic_cursor_chats'));
 expect(call.mock.calls.some(c=>c[0]==='auto_connect_auto_transfer_chats'||String(c[0]).startsWith('start_'))).toBe(false);
});

test.each([['docked-left','Слева'],['docked-right','Справа'],['docked-top','Сверху']])('placement %s is clear without side-selection controls',async(value,label)=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?{...state(),mini_placement:value}:{});
 render(<TransferMini call={call}/>);
 await screen.findByText(label+' · скрываемый пульт');
 expect(screen.queryByLabelText('Поверх всех окон')).toBeNull();
 expect(screen.getByText('Ответ агента')).toBeTruthy();
 expect(screen.getByText('Скопировать отчёт')).toBeTruthy();
});

test('the auto-send switch stays off until the user turns it on',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?state():{});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Автоотправка: ВЫКЛ'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('arm_automatic_send'));
 expect(call.mock.calls.some(c=>c[0]==='arm_automatic_send_once'||String(c[0]).startsWith('start_'))).toBe(false);
});

test('answer auto-copy defaults on and toggles without touching auto-send',async()=>{
 const call=vi.fn(async(method:string)=>method==='get_transfer_window_state'?{...state(),answer_auto_copy:{enabled:true,detail:'Автокопирование ответа: ВКЛ'}}:{});
 render(<TransferMini call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Автокопирование ответа: ВКЛ'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_answer_auto_copy',false));
 expect(call.mock.calls.some(c=>c[0]==='arm_automatic_send'||c[0]==='stop_automatic_send')).toBe(false);
});
