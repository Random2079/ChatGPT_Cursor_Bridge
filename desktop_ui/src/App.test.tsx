// @vitest-environment jsdom
import React from 'react';
import {afterEach,expect,test,vi} from 'vitest';
import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {App} from './App';
afterEach(()=>{cleanup();delete window.pywebview;});
function bridge(snapshot:any){
 const calls:any[]=[];
 const api:any=new Proxy({}, {get:(_,key:string)=>vi.fn(async(...args:any[])=>{
   calls.push([key,...args]);
   if(key==='get_snapshot')return {ok:true,data:snapshot};
   if(key==='get_events')return {ok:true,data:[]};
   if(key==='prepare_task')snapshot.preview={preview_id:'p',goal:args[1],project:'fixture',chrome_session_id:'fake',test_cmd:'python check.py',allowed_paths:['result.txt'],dirty_paths:[],omissions:[],payload:'context'};
   if(key==='confirm_start'){snapshot.preview=null;snapshot.busy=true;}
   return {ok:true,data:{}};
 })});window.pywebview={api};return calls;
}
const state=()=>({selected:'demo',projects:[{id:'demo',name:'Пример',path:'fixture'}],tasks:[],busy:false,operation_id:'op',message:'Готово'});
test('preparation and explicit confirmation are separate; no auto start',async()=>{
 const calls=bridge(state());render(<App/>);
 fireEvent.click(await screen.findByText('Начать работу'));
 const confirm=await screen.findByText('Подтвердить и запустить');
 expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(0);
 fireEvent.click(confirm);fireEvent.click(confirm);
 await waitFor(()=>expect(calls.filter(x=>x[0]==='confirm_start')).toHaveLength(1));
 expect(await screen.findByText('Остановить')).toBeTruthy();
});
test('Stop targets current operation; logs remain separate',async()=>{
 const s={...state(),busy:true};const calls=bridge(s);render(<App/>);
 fireEvent.click(await screen.findByText('Остановить'));
 await waitFor(()=>expect(calls.some(x=>x[0]==='stop_task'&&x[1]==='op')).toBe(true));
 expect(screen.queryByRole('dialog')).toBeNull();
 fireEvent.click(screen.getByText('Логи'));expect(screen.getByRole('dialog')).toBeTruthy();
 fireEvent.keyDown(window,{key:'Escape'});expect(screen.queryByRole('dialog')).toBeNull();
});
test('text is escaped, not executable HTML',async()=>{
 const s={...state(),message:'<img src=x onerror=alert(1)>'};bridge(s);render(<App/>);
 expect(await screen.findByText(s.message)).toBeTruthy();expect(document.querySelector('img')).toBeNull();
});
