// @vitest-environment jsdom
import React from 'react';
import {afterEach, expect, test, vi} from 'vitest';
import {cleanup, fireEvent, render, screen} from '@testing-library/react';
import {ResultAppReview} from './ResultAppReview';
afterEach(cleanup);
const task=(id='old-task')=>({id,state:'complete',result_app:{available:true,status:'idle',
 token:'bound-to-old-copy',project:'C:/sandbox/projects/old-copy',label:'Окно «Фон» из копии',message:'Откроется копия',log:''}});
test('opens precisely displayed historical task, not selected project; no automatic call',()=>{
 const open=vi.fn();render(<ResultAppReview task={task()} pending={false} blocked={false} onOpen={open}/>);
 expect(open).not.toHaveBeenCalled();
 fireEvent.click(screen.getByText('Открыть результат'));
 expect(open).toHaveBeenCalledExactlyOnceWith('old-task','bound-to-old-copy');
 expect(screen.getByText('C:/sandbox/projects/old-copy')).toBeTruthy();
});
test('unavailable gives a concrete reason and cannot launch',()=>{
 const t=task(),open=vi.fn();t.result_app.available=false;t.result_app.message='Способ запуска приложения не найден';
 render(<ResultAppReview task={t} pending={false} blocked={false} onOpen={open}/>);
 expect(screen.getByText('Способ запуска приложения не найден')).toBeTruthy();
 fireEvent.click(screen.getByText('Открыть результат'));expect(open).not.toHaveBeenCalled();
});
test('pending, running and active preparation prevent duplicate launches',()=>{
 const t=task(),open=vi.fn();const {rerender}=render(<ResultAppReview task={t} pending blocked={false} onOpen={open}/>);
 expect((screen.getByText('Запускаю…') as HTMLButtonElement).disabled).toBe(true);
 t.result_app.status='running';rerender(<ResultAppReview task={t} pending={false} blocked={false} onOpen={open}/>);
 fireEvent.click(screen.getByText('Приложение запущено'));expect(open).not.toHaveBeenCalled();
 t.result_app.status='idle';rerender(<ResultAppReview task={t} pending={false} blocked onOpen={open}/>);
 expect((screen.getByText('Открыть результат') as HTMLButtonElement).disabled).toBe(true);
 expect(screen.getByText(/Сначала завершите/)).toBeTruthy();
});
test('launch errors display log; retry possible; unfinished task has no button',()=>{
 const t=task();t.result_app.status='error';t.result_app.log='Traceback: missing dependency';
 const open=vi.fn();const {rerender}=render(<ResultAppReview task={t} pending={false} blocked={false} onOpen={open}/>);
 expect(screen.getByText('Traceback: missing dependency')).toBeTruthy();
 fireEvent.click(screen.getByText('Открыть результат'));expect(open).toHaveBeenCalledOnce();
 t.state='running';rerender(<ResultAppReview task={t} pending={false} blocked={false} onOpen={open}/>);
 expect(screen.queryByText('Открыть результат')).toBeNull();
});
