import {describe,expect,test} from 'vitest';
import {coalesceActivityMessages,countDispatcherLoad} from './taskActivityView';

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
