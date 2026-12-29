// @vitest-environment jsdom
import React from 'react';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,expect,test,vi} from 'vitest';
import {ProjectContext} from './ProjectContext';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

test('keeps session counts separate and prepares a local handoff',async()=>{
 const chosen={alias:'Main',provider:'codex',session_id:'one',project_id:'p1',project_name:'Bridge',active:true,observation:null,compactions:{count:2,last_at:1797577200}};
 const saved={...chosen,alias:'Support',provider:'cursor_acp',session_id:'two',active:false,compactions:{count:3,last_at:1797577300}};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:[],incomplete:false,observations:[],
  sessions:[chosen,saved,...[3,4,5].map(i=>({...saved,session_id:String(i),alias:'Saved '+i,compactions:null}))],
  quotas:{codex:null,cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByText('2',{selector:'.context-count'});
 expect(screen.queryByText(/Saved 5/)).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:/Показать все/}));
 expect(screen.getByText(/Saved 5/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/Support/}));
 expect(screen.getByText('3',{selector:'.context-count'})).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Подготовить перенос'}));
 expect(await screen.findByText(/Локальный результат/)).toBeTruthy();
 expect(call.mock.calls).toEqual([
  ['get_context_sessions','p1'],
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
 fireEvent.click(await screen.findByRole('button',{name:'Подготовить перенос'}));
 expect(await screen.findByText('Локальный результат')).toBeTruthy();
 expect(call.mock.calls).toEqual([['get_context_sessions','p1'],['multi_agent_handoff','p1']]);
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

test('lists only sessions of the selected project',async()=>{
 const own={alias:'Main',provider:'codex',session_id:'one',project_id:'p1',project_name:'Bridge',active:true,observation:null,compactions:null};
 const foreign={alias:'Portfolio',provider:'cursor_acp',session_id:'other',project_id:'p2',project_name:'Portfolio',active:true,observation:null,compactions:null};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:[],incomplete:false,observations:[],
  sessions:[own,foreign,{...own,alias:'Saved',session_id:'two',active:false}],
  quotas:{codex:null,cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByRole('heading',{name:'Codex · Main'});
 expect(screen.getByRole('button',{name:/Saved/})).toBeTruthy();
 expect(screen.queryByRole('button',{name:/Portfolio/})).toBeNull();
 expect(screen.queryByText('Portfolio')).toBeNull();
});

test('shows the detected count and unknown date separately',async()=>{
 const stale={alias:'Main',provider:'codex',session_id:'one',project_id:'p1',project_name:'Bridge',active:true,observation:null,compactions:{count:2,last_at:null}};
 const current={...stale,alias:'Next',session_id:'two',active:false,compactions:{count:3,last_at:1797577300}};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:[],incomplete:false,observations:[],
  sessions:[stale,current],
  quotas:{codex:null,cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByRole('heading',{name:'Codex · Main'});
 // A detected count is real information even when no compaction date is known.
 expect(screen.getByText('2',{selector:'.context-count'})).toBeTruthy();
 expect(screen.getByText('Неизвестно',{selector:'.context-last strong'})).toBeTruthy();
 expect(screen.queryByText('2 / 3')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:/Next/}));
 expect(screen.getByText('3',{selector:'.context-count'})).toBeTruthy();
 expect(document.body.textContent).not.toMatch(/Рекомендуется подготовить перенос/);
 fireEvent.click(screen.getByRole('button',{name:/Main/}));
 expect(screen.getByText('2',{selector:'.context-count'})).toBeTruthy();
 expect(screen.queryByText('3 / 3')).toBeNull();
});

test('previews and copies the full handoff separately from explicitly opened original Cursor summaries',async()=>{
 const session={alias:'BridgeCursor',provider:'cursor_acp',session_id:'live',project_id:'p1',project_name:'Bridge',active:true,observation:null,
  compactions:{count:7,last_at:1797577300,source:'cursor_acp_store+compaction_archive',reliability:'confirmed'}};
 const last='Последний compacted summary\n'+'X'.repeat(21000)+'\nКонец';
 const copy=vi.fn<(text:string)=>Promise<void>>().mockResolvedValue(undefined);
 vi.stubGlobal('navigator',Object.create(navigator,{clipboard:{value:{writeText:copy}}}));
 const call=vi.fn(async(method:string)=>method==='cursor_summary_history'?{
  available:true,summaries:[{number:1,text:'Первый',masked:false},{number:2,text:last,masked:true}],
 }:{
  handoff:'Локальная сводка проекта',unfinished_ids:['task-1'],incomplete:false,observations:[],
  sessions:[session],quotas:{codex:null,cursor:null},
  sources:[{ref:'G',label:'Git',observed_at:'2026-12-20T19:39:58Z',available:true}],
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByText('7',{selector:'.context-count'});
 expect(screen.getByText(/cursor_acp_store\+compaction_archive/)).toBeTruthy();
 expect(screen.getByText(/confirmed/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Подготовить перенос'}));
 expect(await screen.findByRole('heading',{name:'Контекст для переноса'})).toBeTruthy();
 expect(screen.getByRole('region',{name:'Контекст проекта'}).textContent).toContain('Локальная сводка проекта');
 expect(screen.getByRole('region',{name:'Контекст проекта'}).textContent).not.toContain('Последний compacted summary');
 expect(call).not.toHaveBeenCalledWith('cursor_summary_history',expect.anything(),expect.anything(),expect.anything());
 fireEvent.click(screen.getByRole('button',{name:'Копировать сводку'}));
 await waitFor(()=>expect(copy).toHaveBeenCalledWith(expect.stringContaining('Локальная сводка проекта')));
 expect(copy.mock.calls[0][0]).not.toContain('2026-12-20T19:39:58Z');
 expect(copy.mock.calls[0][0]).not.toContain('Все незавершённые задачи: task-1');
 expect(copy.mock.calls[0][0]).not.toContain('compacted summary');
 fireEvent.click(screen.getByRole('button',{name:'Открыть оригинальные summary Cursor'}));
 await screen.findByRole('button',{name:'Копировать полный summary'});
 expect(call).toHaveBeenCalledWith('cursor_summary_history','p1','BridgeCursor','live');
 fireEvent.click(screen.getByRole('button',{name:'Копировать полный summary'}));
 await waitFor(()=>expect(copy).toHaveBeenCalledWith(last));
 fireEvent.change(screen.getByRole('combobox',{name:'Summary Cursor'}),{target:{value:'1'}});
 expect(screen.getByText('Первый')).toBeTruthy();
});

test('scrolls the selected session card back into view',async()=>{
 const scroll=vi.fn();
 HTMLElement.prototype.scrollIntoView=scroll;
 const first={alias:'Main',provider:'codex',session_id:'one',project_id:'p1',project_name:'Bridge',active:true,observation:null,compactions:null};
 const second={...first,alias:'Saved',session_id:'two',active:false};
 const call=vi.fn().mockResolvedValue({
  handoff:'Локальный результат',unfinished_ids:[],incomplete:false,observations:[],
  sessions:[first,second],
  quotas:{codex:null,cursor:null}
 });
 render(<ProjectContext projectId="p1" call={call}/>);
 await screen.findByRole('heading',{name:'Codex · Main'});
 scroll.mockClear();
 fireEvent.click(screen.getByRole('button',{name:/Saved/}));
 await screen.findByRole('heading',{name:'Codex · Saved'});
 await waitFor(()=>expect(scroll).toHaveBeenCalled());
 expect(scroll.mock.instances[0]).toBe(screen.getByRole('region',{name:'Выбранная сессия'}));
});
