// Diagnostic acknowledgement only: no window, observer, selection or permission action.
let reported='';
export function acknowledgeReady(data:any,ack:(id:string)=>Promise<unknown>){
 const trace=data?.connection_timing;
 if(!trace||trace.outcome!=='ready'||reported===trace.id||!data.source_ready||data.baseline_required
  ||data.error||data.mini_poll_error||data.confirmed_gpt_pin!==trace.gpt_pin
  ||data.opened_gpt_target_id!==trace.gpt_target_id)return;
 requestAnimationFrame(()=>requestAnimationFrame(()=>{
  if(!document.querySelector('.transfer-mini')||reported===trace.id)return;
  reported=trace.id;void ack(trace.id).catch(()=>{});
 }));
}
