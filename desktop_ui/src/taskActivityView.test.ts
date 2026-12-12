import {describe,expect,test} from 'vitest';
import {
 ACTIVITY_KIND_LABEL,
 buildHomeLanes,
 coalesceActivityMessages,
 countDispatcherLoad,
 formatElapsedMs,
 partitionTaskAgents,
 projectLabel,
 renderSafeMarkdown,
} from './taskActivityView';

test.each([[999,'00:00'],[59_999,'00:59'],[65_123,'01:05'],[3_600_123,'1:00:00'],[36_061_333,'10:01:01']])(
 'formats %i milliseconds as %s without fractions', (elapsed, label)=>{
  expect(formatElapsedMs(elapsed)).toBe(label);
 });

describe('coalesceActivityMessages',()=>{
 test('merges consecutive message chunks for the same task',()=>{
  const rows=coalesceActivityMessages([
   {task_id:'t1',alias:'Codex',kind:'message',detail:'Hel',at_ms:1},
   {task_id:'t1',alias:'Codex',kind:'message',detail:'lo',at_ms:2},
   {task_id:'t1',alias:'Codex',kind:'command',summary:'git status',detail:'git status',at_ms:3},
   {task_id:'t1',alias:'Codex',kind:'message',detail:'Done',at_ms:4},
  ]);
  expect(rows.map(row=>row.kind+':'+(row.detail||''))).toEqual([
   'message:Hello','command:git status','message:Done',
  ]);
 });

 test('does not merge messages across aliases or tasks',()=>{
  const rows=coalesceActivityMessages([
   {task_id:'a',alias:'A',kind:'message',detail:'1'},
   {task_id:'b',alias:'A',kind:'message',detail:'2'},
   {task_id:'a',alias:'B',kind:'message',detail:'3'},
  ]);
  expect(rows).toHaveLength(3);
 });
});

test('countDispatcherLoad uses busy and queue only',()=>{
 expect(countDispatcherLoad([
  {busy:true,queue_length:2,queue:[{task_id:'1'},{task_id:'2'}]},
  {busy:false,queue_length:1},
  {busy:true,queue:[]},
 ])).toEqual({active:2,pending:3});
});

test('partitionTaskAgents puts busy first and groups idle',()=>{
 const {active,idle}=partitionTaskAgents([
  {alias:'Free',busy:false,status:'available'},
  {alias:'Work',busy:true,status:'busy'},
  {alias:'Queued',busy:false,status:'queued',queue_length:1},
  {alias:'AlsoFree',busy:false,status:'available'},
 ]);
 expect(active.map(a=>a.alias)).toEqual(['Work','Queued']);
 expect(idle.map(a=>a.alias)).toEqual(['Free','AlsoFree']);
});

test('ACTIVITY_KIND_LABEL covers required kinds in Russian',()=>{
 expect(ACTIVITY_KIND_LABEL.file_read).toMatch(/Чтен/i);
 expect(ACTIVITY_KIND_LABEL.file_write).toMatch(/запис/i);
 expect(ACTIVITY_KIND_LABEL.command).toMatch(/Команд/i);
 expect(ACTIVITY_KIND_LABEL.test).toMatch(/Тест/i);
 expect(ACTIVITY_KIND_LABEL.message).toMatch(/Сообщен/i);
 expect(ACTIVITY_KIND_LABEL.error).toMatch(/Ошибк/i);
});

test('renderSafeMarkdown escapes HTML and keeps basic markup readable',()=>{
 const html=renderSafeMarkdown('Hi **bold** and `code`\n<script>x</script>');
 expect(html).toContain('<strong>bold</strong>');
 expect(html).toContain('<code>code</code>');
 expect(html).toContain('<br');
 expect(html).not.toContain('<script>');
 expect(html).toContain('&lt;script&gt;');
});

test('projectLabel prefers the repo folder name',()=>{
 expect(projectLabel({repo:'C:\\Dev\\DS\\ChatGPT_Cursor_Bridge',title:'Bridge'})).toBe('ChatGPT_Cursor_Bridge');
 expect(projectLabel({repo:'/home/yan/SubRipper/',alias:'SR'})).toBe('SubRipper');
 expect(projectLabel({title:'Bridge Test',alias:'x'})).toBe('Bridge Test');
});

test('buildHomeLanes lists every busy executor with project, action and elapsed',()=>{
 const now=1_700_000_065_000;
 const lanes=buildHomeLanes([
  {alias:'Idle',busy:false,status:'available',repo:'C:\\Dev\\Idle'},
  {alias:'Codex',busy:true,status:'busy',repo:'C:\\Dev\\DS\\Portfolio_News',
   current_started_at_ms:now-65_000,current_task_id:'current'},
  {alias:'CLI',busy:true,status:'busy',repo:'C:\\Dev\\DS\\SubRipper',
   current_started_at_ms:now-5_000,current_task_id:'next'},
 ],{
  Codex:{queriedTaskId:'current',active_operations:[
   {kind:'command',command:'pytest -q',state:'in_progress',task_id:'current',at_ms:10},
   {kind:'command',command:'stale',state:'in_progress',task_id:'older',at_ms:20},
  ]},
  CLI:{queriedTaskId:'older',active_operations:[
   {kind:'command',command:'stale',state:'in_progress',task_id:'older',at_ms:30},
  ]},
 },now);
 expect(lanes.map(row=>row.alias)).toEqual(['Codex','CLI']);
 expect(lanes[0]).toMatchObject({project:'Portfolio_News',action:'Команда · pytest -q',elapsed:'01:05',running:1});
 expect(lanes[1]).toMatchObject({project:'SubRipper',action:'Ожидание событий',elapsed:'00:05'});
});
