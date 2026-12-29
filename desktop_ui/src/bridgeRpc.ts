import {acknowledgeReady} from './connectionTiming';

type Reply={ok:boolean;data:any;error?:{message:string}};
declare global {interface Window {pywebview?:{api:Record<string,(...args:any[])=>Promise<Reply>>}}}

let firstSnapshotStarted = false;

function traceStartup(api:NonNullable<Window['pywebview']>['api'], event:string){
 try{
  void api.trace_ui_startup?.(event).catch(()=>{});
 }catch{/* Diagnostics must not interrupt the main RPC. */}
}

export async function rpc(method:string,...args:any[]){
 const api=window.pywebview?.api;if(!api)throw Error('Python bridge недоступен.');
 const trace=method==='ui_ready'||(method==='get_snapshot'&&!firstSnapshotStarted);
 if(method==='get_snapshot')firstSnapshotStarted=true;
 if(trace)traceStartup(api,`${method}.begin`);
 let r:Reply;
 try{
  r=await api[method](...args);if(!r.ok)throw Error(r.error?.message||'Ошибка');
 }catch(error){
  if(trace)traceStartup(api,`${method}.error`);
  throw error;
 }
 if(trace)traceStartup(api,`${method}.end`);
 if(method==='get_transfer_window_state')acknowledgeReady(r.data,id=>api.connection_ui_ready(id));
 return r.data;
}

export async function copyToClipboard(text:string){
 if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(text);return;}catch{/* WebView2 can deny the async clipboard; fall back to execCommand. */}}
 // Live WebView2 bug: execCommand('copy') copies nothing from an opacity:0 / unfocused
 // textarea (the previous Ctrl+C fix). Use a real, focusable off-screen textarea, focus it,
 // and select the full range before copying so the selection the command copies is ours.
 const area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');
 area.style.position='fixed';area.style.top='0';area.style.left='-9999px';
 const focused=document.activeElement as HTMLElement|null;
 document.body.appendChild(area);
 try{
  area.focus();area.select();
  try{area.setSelectionRange(0,text.length);}catch{/* some engines reject on empty text */}
  if(!document.execCommand('copy'))throw Error('Не удалось скопировать. Буфер обмена недоступен.');
 }
 finally{area.remove();focused?.focus();}
}
