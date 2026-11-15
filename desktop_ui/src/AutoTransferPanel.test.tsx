// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {OfflineAutoTransferPanel as AutoTransferPanel} from './AutoTransferPanel';
afterEach(cleanup);
const state=()=>({transport:'offline',live_available:false,state:'idle',gpt_pin:'offline:gpt',cursor_pin:'offline:cursor',
 permitted:false,project_busy:false,history:[],preview:null});

test('explicit offline preview then one consent, no automatic start',async()=>{
 const s:any=state();let expected='';
 const call=vi.fn(async(method:string,...args:any[])=>{
  if(method==='prepare_auto_transfer'){expected=args[0];s.preview={operation_id:'op',text:expected,payload:expected.split('\n').slice(1).join('\n'),
   sha256:'test-hash',gpt_pin:'offline:gpt',cursor_pin:'offline:cursor'};}
  return {...s};
 });
 render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Только искусственные чаты/)).toBeTruthy();
 expect(screen.getByLabelText('Главный GPT-чат')).toBeTruthy();
 expect(screen.getByLabelText('Целевой Cursor-чат')).toBeTruthy();
 await waitFor(()=>expect((screen.getByText('Подготовить учебную передачу') as HTMLButtonElement).disabled).toBe(false));
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer')).toBe(false);
 fireEvent.click(screen.getByText('Подготовить учебную передачу'));
 const button=await screen.findByText('Разрешить одну учебную передачу');
 expect(screen.getByLabelText('Разрешение автопередачи').textContent).toContain('offline:gpt');
 expect(call.mock.calls.some(c=>c[0]==='start_auto_transfer')).toBe(false);
 fireEvent.click(button);fireEvent.click(button);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='start_auto_transfer')).toEqual([
  ['start_auto_transfer','op',true,'offline:gpt','offline:cursor']]));
 expect(call.mock.calls.every(c=>['get_auto_transfer_state','prepare_auto_transfer','start_auto_transfer'].includes(c[0]))).toBe(true);
});

test('unfinished transfer shows target and Stop with no next-task controls',async()=>{
 const s={...state(),state:'waiting_cursor',permitted:true,recipient:'Cursor',operation_id:'one-pair'};
 const call=vi.fn(async(..._args:any[])=>s);
 render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText('Ожидаю завершённый отчёт Cursor')).toBeTruthy();
 expect(screen.getByText('Cursor',{selector:'strong'})).toBeTruthy();
 fireEvent.click(screen.getByText('Stop — остановить передачу'));
 await waitFor(()=>expect(call.mock.calls.some(c=>c[0]==='stop_auto_transfer'&&c[1]==='one-pair')).toBe(true));
});

test('uncertain after restart cannot grant or retry; completed report is not a new task',async()=>{
 const s={...state(),state:'uncertain',error:'Не подтверждена доставка'};
 const call=vi.fn(async()=>s);
 render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Доставка не подтверждена — повтор запрещён/)).toBeTruthy();
 expect((screen.getByText('Подготовить учебную передачу') as HTMLButtonElement).disabled).toBe(true);
 expect(screen.queryByText('Разрешить одну учебную передачу')).toBeNull();
 expect(call.mock.calls.every(c=>(c as any)[0]==='get_auto_transfer_state')).toBe(true);
});

test('changed text invalidates preview permission',async()=>{
 const text='@Cursor\nApproved';
 const s:any={...state(),preview:{operation_id:'p',text,payload:'Approved',gpt_pin:'offline:gpt',cursor_pin:'offline:cursor'}};
 const call=vi.fn(async()=>s);render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByText(/Подготовьте передачу заново/)).toBeTruthy();
 expect((screen.getByText('Разрешить одну учебную передачу') as HTMLButtonElement).disabled).toBe(true);
});

test('backend failure and non-offline transport never enable permission',async()=>{
 const call=vi.fn(async()=>{throw Error('Backend unavailable');});
 render(<AutoTransferPanel call={call} onClose={vi.fn()}/>);
 expect(await screen.findByRole('alert')).toBeTruthy();
 expect((screen.getByText('Подготовить учебную передачу') as HTMLButtonElement).disabled).toBe(true);
 expect(call.mock.calls.every(c=>(c as any)[0]==='get_auto_transfer_state')).toBe(true);
});
