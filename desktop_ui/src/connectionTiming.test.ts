// @vitest-environment jsdom
import {expect,test,vi} from 'vitest';
import {acknowledgeReady} from './connectionTiming';
test('UI READY acknowledges only matching rendered target, after frames, without connection actions',async()=>{
 const frames:FrameRequestCallback[]=[];
 vi.stubGlobal('requestAnimationFrame',(fn:FrameRequestCallback)=>{frames.push(fn);return frames.length;});
 document.body.innerHTML='<main class="transfer-mini"></main>';
 const ack=vi.fn(async(_id:string)=>{});
 const data={source_ready:true,confirmed_gpt_pin:'main',opened_gpt_target_id:'new',
  connection_timing:{id:'trace-ready',outcome:'ready',gpt_pin:'main',gpt_target_id:'new'}};
 try{
  acknowledgeReady({...data,opened_gpt_target_id:'old'},ack);expect(frames).toHaveLength(0);
  acknowledgeReady(data,ack);expect(ack).not.toHaveBeenCalled();
  frames.shift()!(0);expect(ack).not.toHaveBeenCalled();frames.shift()!(0);
  expect(ack).toHaveBeenCalledExactlyOnceWith('trace-ready');
  acknowledgeReady(data,ack);expect(frames).toHaveLength(0);
 }finally{document.body.innerHTML='';vi.unstubAllGlobals();}
});
