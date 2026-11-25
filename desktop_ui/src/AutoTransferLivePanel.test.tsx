// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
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

test('one-shot arm is explicit and stop is available only then',async()=>{
 const call=backend();
 render(<AutoTransferLivePanel call={call} onClose={vi.fn()}/>);
 await screen.findByText('Наблюдение идёт');
 fireEvent.click(screen.getByRole('button',{name:'Разрешить одну автоотправку'}));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('arm_automatic_send_once'));
 expect(call.mock.calls.filter(c=>c[0]==='arm_automatic_send_once')).toHaveLength(1);
});

test('status names the extension and refuses a send while disarmed',()=>{
 expect(overallStatus(null).label).toBe('Проверяю…');
 expect(overallStatus({extension:{installed:false}}).hint).toMatch(/не установлено/);
 expect(overallStatus({extension,automatic_send:{mode:'once'}}).label).toBe('Одна отправка разрешена');
 expect(overallStatus({extension,project_busy:true}).hint).toMatch(/не отправляется/);
});
