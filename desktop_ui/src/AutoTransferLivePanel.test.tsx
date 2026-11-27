// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {act,cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {AutoTransferLivePanel,overallStatus} from './AutoTransferLivePanel';

afterEach(()=>cleanup());

const extension={installed:true,recording:true,pin_match:true,captured:0,pending:0,uncertain:0};

function backend(extra:any={}){
 return vi.fn(async(method:string)=>{
  if(method==='get_auto_transfer_live_state'||method==='get_transfer_window_state')
   return {transfer_source:'extension',extension,dispatch:'disarmed',live_available:false,automatic_send:{mode:'disarmed',detail:'Автоотправка выключена'},...extra};
  if(method==='copy_auto_transfer_diagnostics')return {text:'Автопередача: расширение Chrome'};
  return {transfer_source:'extension',extension};
 });
}

test('extension status does not call the old chrome route or send',async()=>{
 const call=backend();
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText('Наблюдение идёт')).toBeTruthy();
 expect(screen.queryByText('Резерв')).toBeNull();
 expect(screen.queryByText(/Граница/)).toBeNull();
 expect(screen.queryByRole('button',{name:'Показать Chrome'})).toBeNull();
 expect(call.mock.calls.some(c=>['auto_connect_auto_transfer_chats','start_auto_transfer_live','start_acp_pair_live','initialize_acp_gpt_baseline','select_transfer_source'].includes(c[0]))).toBe(false);
});

test('the switch arms until it is turned off',async()=>{
 const call=backend();
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText('Наблюдение идёт');
 fireEvent.click(screen.getByRole('button',{name:'Автоотправка: ВЫКЛ'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('arm_automatic_send'));
 expect(call.mock.calls.filter(c=>c[0]==='arm_automatic_send')).toHaveLength(1);
 expect(call.mock.calls.some(c=>c[0]==='arm_automatic_send_once')).toBe(false);
});

test('a poll that started before arm cannot turn the switch back off',async()=>{
 let release:(value:any)=>void=()=>{};
 let polls=0;
 const call=vi.fn(async(method:string)=>{
  if(method==='get_auto_transfer_live_state'){
   polls+=1;
   if(polls===1)return new Promise(resolve=>{release=resolve;});
   return {transfer_source:'extension',extension,automatic_send:{mode:'on',detail:'Автоотправка включена'}};
  }
  if(method==='arm_automatic_send')return {automatic_send:{mode:'on',detail:'Автоотправка включена'}};
  return {transfer_source:'extension',extension};
 });
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Автоотправка: ВЫКЛ'}));
 expect(await screen.findByRole('button',{name:'Автоотправка: ВКЛ'})).toBeTruthy();
 await act(async()=>{release({transfer_source:'extension',extension,automatic_send:{mode:'disarmed',detail:'Автоотправка выключена'}});});
 expect(screen.getByRole('button',{name:'Автоотправка: ВКЛ'})).toBeTruthy();
});

test('turning the switch off stops the next send',async()=>{
 const call=backend({automatic_send:{mode:'on',detail:'Автоотправка включена'}});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Автоотправка: ВКЛ'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('stop_automatic_send'));
});

test('answer auto-copy defaults on and toggles without send RPCs',async()=>{
 const call=backend({answer_auto_copy:{enabled:true,detail:'Автокопирование ответа: ВКЛ'}});
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Автокопирование ответа: ВКЛ'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('set_answer_auto_copy',false));
 expect(call.mock.calls.some(c=>c[0]==='arm_automatic_send'||c[0]==='stop_automatic_send')).toBe(false);
});

test('status names the extension and refuses a send while disarmed',()=>{
 expect(overallStatus(null).label).toBe('Проверяю…');
 expect(overallStatus({extension:{installed:false}}).hint).toMatch(/не установлено/);
 expect(overallStatus({extension,automatic_send:{mode:'on'}}).label).toBe('Автоотправка: ВКЛ');
 expect(overallStatus({extension,automatic_send:{mode:'once'}}).label).toBe('Автоотправка: ВКЛ');
 expect(overallStatus({extension,project_busy:true}).hint).toMatch(/не отправляется/);
});
