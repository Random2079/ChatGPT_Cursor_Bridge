// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,within} from '@testing-library/react';
import {CompactPanel} from './CompactPanel';
afterEach(cleanup);
const make=()=>({snap:{selected:'a',task_id:'active',busy:false,backend_ok:true,message:'Готово'},
 task:null,selected:{id:'a',name:'Project A'},projects:[{id:'a',name:'Project A'},{id:'b',name:'Project B'}],
 goal:'Finish one limited task',pending:false,prepareBlocked:'',gpt:'GPT: подключён',cursor:'Cursor: доступен',children:null,
 onProject:vi.fn(),onGoal:vi.fn(),onPrepare:vi.fn(),onStop:vi.fn(),onNewTask:vi.fn(),onAdd:vi.fn(),
 onConnect:vi.fn(),onLogin:vi.fn(),onHistory:vi.fn(),onLogs:vi.fn(),onReport:vi.fn()});

test('project and goal prepare only; agent labels are prominent, history/logs separate',()=>{
 const p=make();render(<CompactPanel {...p}/>);
 expect(screen.getByText('GPT').tagName).toBe('STRONG');expect(screen.getByText('Cursor').tagName).toBe('STRONG');
 expect(p.onPrepare).not.toHaveBeenCalled();
 fireEvent.change(screen.getByLabelText('Проект'),{target:{value:'b'}});expect(p.onProject).toHaveBeenCalledWith('b');
 fireEvent.change(screen.getByLabelText('Что нужно сделать?'),{target:{value:'Another goal'}});expect(p.onGoal).toHaveBeenCalledWith('Another goal');
 fireEvent.click(screen.getByText('Подготовить задачу'));expect(p.onPrepare).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByText('История задач'));expect(p.onHistory).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByText('Логи'));expect(p.onLogs).toHaveBeenCalledOnce();
});

test('phase updates never trigger callbacks or focus; review differs from first GPT plan',()=>{
 const p:any=make();p.snap.busy=true;p.task={id:'active',state:'running',phase:'coordinator',title:'Bounded goal',executor_count:0};
 const {rerender}=render(<CompactPanel {...p}/>);
 expect(screen.getByRole('heading',{name:'GPT готовит план'})).toBeTruthy();
 p.activePhase='executor';rerender(<CompactPanel {...p}/>);
 expect(screen.getByRole('heading',{name:'Cursor выполняет задачу'})).toBeTruthy();
 expect(screen.getByText('Cursor').closest('article')?.getAttribute('data-working')).toBe('true');
 p.activePhase='review';rerender(<CompactPanel {...p}/>);
 expect(screen.getByRole('heading',{name:'GPT проверяет результат'})).toBeTruthy();
 expect(p.onPrepare).not.toHaveBeenCalled();expect(p.onStop).not.toHaveBeenCalled();
 expect(document.activeElement).toBe(document.body);
});

test('busy locks project and input but Stop remains a direct owner action',()=>{
 const p=make();p.snap.busy=true;render(<CompactPanel {...p}/>);
 expect((screen.getByLabelText('Проект') as HTMLSelectElement).disabled).toBe(true);
 expect(screen.queryByText('Подготовить задачу')).toBeNull();
 fireEvent.click(screen.getByText('Остановить'));expect(p.onStop).toHaveBeenCalledOnce();
});

test('uncertain and disconnected states do not claim success or offer automatic retry',()=>{
 const p:any=make();p.snap.blocked_send={state:'uncertain'};p.task={id:'active',state:'needs_user',title:'Review delivery'};
 const {rerender}=render(<CompactPanel {...p}/>);
 expect(screen.getByText(/Автоматического повтора нет/)).toBeTruthy();
 expect(screen.getByRole('heading',{name:'Нужно ваше решение'})).toBeTruthy();
 p.snap.backend_ok=false;p.snap.busy=true;p.task.phase='executor';rerender(<CompactPanel {...p}/>);
 expect(screen.getByRole('heading',{name:/состояние задачи неизвестно/})).toBeTruthy();
 expect(p.onConnect).not.toHaveBeenCalled();expect(p.onPrepare).not.toHaveBeenCalled();
});

test('stale historical task and an unrelated background operation are not presented as the active loop',()=>{
 const p:any=make();p.snap.busy=true;p.snap.message='Фоновая операция';
 p.task={id:'old',state:'complete',title:'OLD HISTORY',phase:'complete'};
 render(<CompactPanel {...p}/>);
 expect(screen.queryByText('OLD HISTORY')).toBeNull();
 expect(screen.queryByText(/Передача продолжается в фоне/)).toBeNull();
 expect(screen.getByRole('heading',{name:'Фоновая операция'})).toBeTruthy();
});

test('existing consent and expanded-plan controls are rendered unchanged, not auto approved',()=>{
 const p:any=make();const approve=vi.fn();p.snap.execution_plan={stage:'awaiting_plan'};
 p.children=<section aria-label="Existing plan"><p>Scope expanded</p><button onClick={approve}>Approve existing plan</button></section>;
 render(<CompactPanel {...p}/>);
 expect(screen.getByText(/Границы разрешения автоматически не расширяются/)).toBeTruthy();
 expect(approve).not.toHaveBeenCalled();
 fireEvent.click(within(screen.getByLabelText('Existing plan')).getByText('Approve existing plan'));
 expect(approve).toHaveBeenCalledOnce();
});
