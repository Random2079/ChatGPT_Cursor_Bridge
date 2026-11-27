import {expect,test} from 'vitest';
import {cursorChatOptions} from './cursorChatOptions';

test('a replaced target for the same native chat does not create a stale extra option',()=>{
 const row={key:'cursor-chat:new:chat-a',pin:'chat-a',title:'Bridge test',available:true};
 const result=cursorChatOptions([row,row],{...row,key:'cursor-chat:old:chat-a'});
 expect(result.value).toBe(row.key);expect(result.rows).toHaveLength(1);
});

test('same native chat in two targets is one disabled ambiguous option',()=>{
 const selected={key:'cursor-chat:old:pin-a',pin:'pin-a',title:'Bridge test'};
 const view=cursorChatOptions([
  {key:'cursor-chat:old:pin-a',pin:'pin-a',target_id:'old',title:'Bridge test',available:true},
  {key:'cursor-chat:new:pin-a',pin:'pin-a',target_id:'new',title:'Bridge test',available:true},
 ],selected);
 expect(view.rows).toHaveLength(1);
 expect(view.rows[0].selectable).toBe(false);
 expect(view.rows[0].label).toContain('выбор неоднозначен');
});
test('equal titles and ambiguous native IDs remain distinct and visibly identified',()=>{
 const rows=[
  {key:'cursor-chat:t1:a',pin:'a',title:'Bridge test'},
  {key:'cursor-chat:t2:b',pin:'b',title:'Bridge test'},
  {key:'cursor-chat:t3:a',pin:'a',title:'Bridge test'},
 ];
 const result=cursorChatOptions(rows,{key:'cursor-chat:old:a',pin:'a',title:'Bridge test'});
 expect(result.rows).toHaveLength(2);expect(result.value).toBe('cursor-chat:old:a');
 expect(result.rows.map(r=>r.label)).toEqual(expect.arrayContaining([
  expect.stringContaining('2 окна · выбор неоднозначен'),expect.stringContaining('ID b · target t2'),
 ]));
});
test('a saved chat missing from the current window shows its reason',()=>{
 const live={key:'cursor-chat:new:other',pin:'other',title:'Other',status:'Открыт',selectable:true,available:true};
 const saved={key:'cursor-chat:old:gone',pin:'gone',title:'Bridge_test_1',status:'нет в текущем окне',reason:'not_in_window'};
 const result=cursorChatOptions([live],saved);
 expect(result.value).toBe(saved.key);
 expect(result.rows.map(r=>r.label)).toEqual(['Bridge_test_1 · нет в текущем окне','Other · Открыт']);
 expect(result.rows[0].saved).toBe(true);
 expect(result.rows[1].selectable).toBe(true);
});
