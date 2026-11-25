import {expect,test} from 'vitest';
import {cursorChatOptions} from './cursorChatOptions';

test('a replaced target for the same native chat does not create a stale extra option',()=>{
 const row={key:'cursor-chat:new:chat-a',pin:'chat-a',title:'Bridge test',available:true};
 const result=cursorChatOptions([row,row],{...row,key:'cursor-chat:old:chat-a'});
 expect(result.value).toBe(row.key);expect(result.rows).toHaveLength(1);
});
test('equal titles and ambiguous native IDs remain distinct and visibly identified',()=>{
 const rows=[
  {key:'cursor-chat:t1:a',pin:'a',title:'Bridge test'},
  {key:'cursor-chat:t2:b',pin:'b',title:'Bridge test'},
  {key:'cursor-chat:t3:a',pin:'a',title:'Bridge test'},
 ];
 const result=cursorChatOptions(rows,{key:'cursor-chat:old:a',pin:'a',title:'Bridge test'});
 expect(result.rows).toHaveLength(4);expect(result.value).toBe('cursor-chat:old:a');
 expect(result.rows.slice(1).map(r=>r.label)).toEqual(expect.arrayContaining([
  expect.stringContaining('ID a · target t1'),expect.stringContaining('ID b · target t2'),
 ]));
});
