// @vitest-environment jsdom
import React from 'react';
import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import {afterEach,expect,test,vi} from 'vitest';
import {ProjectContext} from './ProjectContext';

afterEach(cleanup);

test('keeps session counts separate and prepares a local handoff',async()=>{
 const chosen={alias:'Main',provider:'codex',session_id:'one',project_id:'p1',project_name:'Bridge',active:true,observation:null,compactions:{count:2,last_at:null}};
 const saved={...chosen,alias:'Support',provider:'cursor_acp',session_id:'two',active:false,compactions:{count:3,last_at:null}};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:[],incomplete:false,observations:[],
  sessions:[chosen,saved,...[3,4,5].map(i=>({...saved,session_id:String(i),alias:'Saved '+i,compactions:null}))],
  quotas:{codex:null,cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByText('Наблюдалось 2 сжатия.');
 expect(screen.queryByText(/Saved 5/)).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:/Показать все/}));
 expect(screen.getByText(/Saved 5/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Support/}));
 expect(screen.getByText(/Рекомендуется подготовить перенос/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Подготовить перенос'}));
 expect(await screen.findByText(/Локальный результат/)).toBeTruthy();
 expect(call.mock.calls).toEqual([
  ['multi_agent_handoff','p1'],
  ['set_context_view_selection','p1','["p1","cursor_acp","Support","two"]'],
  ['multi_agent_handoff','p1'],
 ]);
 fireEvent.click(screen.getByRole('button',{name:/Saved 5/}));
 expect(screen.getByText('Неизвестно',{selector:'.context-count'})).toBeTruthy();
 expect(screen.queryByText(/Локальный результат/)).toBeNull();
});

test('separates usage and quota and shows every unfinished ID',async()=>{
 const observation={observed_at:1770000000,values:{input_tokens:30}};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:Array.from({length:8},(_,i)=>'task-'+i),incomplete:true,
  sessions:[
   {alias:'Codex',provider:'codex',project_id:'p1',project_name:'P1',session_id:'one',active:true,observation},
   {alias:'CursorCLI',provider:'cursor_acp',project_id:'p1',project_name:'P1',session_id:'two',active:false,observation:null},
  ],
  quotas:{codex:{windows:{primary:70},observed_at:1770000000,stale:true},cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Локальная сводка проекта'}));
 expect(await screen.findByText('Локальный результат')).toBeTruthy();
 expect(call.mock.calls).toEqual([['multi_agent_handoff','p1']]);
 expect(screen.getByText(/Вход: 30/)).toBeTruthy();
 expect(screen.getByRole('button',{name:/CursorCLI/})).toBeTruthy();
 expect(screen.getByText(/70%/)).toBeTruthy();
 expect(screen.getByText('task-7')).toBeTruthy();
 expect(screen.getByText(/Снимок неполный/)).toBeTruthy();
});

test('reports unavailable local reading without surfacing raw error contents',async()=>{
 render(<ProjectContext projectId="p2" call={vi.fn().mockRejectedValue(Error('SECRET'))}/>);
 await screen.findByRole('alert');
 expect(screen.getByRole('alert').textContent).toContain('Не удалось прочитать');
 expect(screen.queryByText('SECRET')).toBeNull();
});
