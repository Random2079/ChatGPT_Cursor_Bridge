// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {ResultPromotionReview} from './ResultPromotionReview';
afterEach(cleanup);
const task={id:'historical-task',can_apply_result:true,promotion:null};
const preview={preview_id:'one',kind:'apply',original:'C:/Project',test_cmd:'python check.py',changes:[{path:'app.py',action:'изменить'}]};

test('opening never applies; exact preview needs separate confirmation and ignores double click',async()=>{
 const call=vi.fn(async(method:string)=>method==='prepare_result_promotion'?preview:{});
 render(<ResultPromotionReview task={task} blocked={false} call={call}/>);
 expect(call).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Применить к основному проекту'));
 await screen.findByText('Основная папка:',{exact:false});
 expect(call).toHaveBeenCalledWith('prepare_result_promotion','historical-task',false);
 expect(call.mock.calls.some(c=>c[0]==='confirm_result_promotion')).toBe(false);
 const confirm=screen.getByText('Подтверждаю перенос');fireEvent.click(confirm);fireEvent.click(confirm);
 await waitFor(()=>expect(call.mock.calls.filter(c=>c[0]==='confirm_result_promotion')).toEqual([
  ['confirm_result_promotion','historical-task','one',true,false]]));
});

test('conflict remains visible and no confirmation is possible',async()=>{
 const call=vi.fn(async()=>{throw Error('Конфликт: app.py');});
 render(<ResultPromotionReview task={task} blocked={false} call={call}/>);
 fireEvent.click(screen.getByText('Применить к основному проекту'));
 expect(await screen.findByRole('alert')).toHaveProperty('textContent','Error: Конфликт: app.py');
 expect(screen.queryByText('Подтверждаю перенос')).toBeNull();
});

test('applied receipt survives remount and rollback requires its own preview',async()=>{
 const applied={...task,promotion:{id:'receipt',state:'applied',message:'Применено',original:'C:/Project',backup:'C:/Backup'}};
 const call=vi.fn(async(method:string)=>method==='prepare_result_promotion'?{...preview,kind:'rollback'}:{});
 render(<ResultPromotionReview task={applied} blocked={false} call={call}/>);
 expect(screen.queryByText('Применить к основному проекту')).toBeNull();expect(call).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Откатить перенос'));
 fireEvent.click(await screen.findByText('Подтверждаю откат'));
 await waitFor(()=>expect(call).toHaveBeenCalledWith('confirm_result_promotion','historical-task','one',true,true));
});

test('other project or busy state cannot confirm previous preview',async()=>{
 const call=vi.fn(async(_method:string)=>preview);
 const panel=render(<ResultPromotionReview task={task} blocked={false} call={call}/>);
 fireEvent.click(screen.getByText('Применить к основному проекту'));await screen.findByText('Подтверждаю перенос');
 panel.rerender(<ResultPromotionReview task={{...task,id:'different'}} blocked={true} call={call}/>);
 expect(screen.queryByText('Подтверждаю перенос')).toBeNull();
 expect((screen.getByText('Применить к основному проекту') as HTMLButtonElement).disabled).toBe(true);
 expect(call.mock.calls.some(c=>c[0]==='confirm_result_promotion')).toBe(false);
});
