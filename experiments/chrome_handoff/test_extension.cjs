const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const jsdomPath=[process.cwd(),path.join(process.cwd(),'desktop_ui'),path.join(__dirname,'..','..','desktop_ui')]
 .map(root=>path.join(root,'node_modules/jsdom')).find(candidate=>{try{require.resolve(candidate);return true;}catch(_){return false;}});
if(!jsdomPath) throw Error('jsdom_missing');
const {Tracker,pinOf}=require('./extension/core.js');
const {snapshot,addressedBody,snapshotRetryable,extractMessageText}=require('./extension/core.js');
assert.equal(snapshotRetryable('composer_missing'),true);
assert.equal(snapshotRetryable('page_not_ready'),true);
assert.equal(snapshotRetryable('conversation_surface_missing'),true);
assert.equal(snapshotRetryable('message_pin_mismatch'),false);
assert.equal(snapshotRetryable('conversation_scope_pin_mismatch'),false);
assert.equal(snapshotRetryable('not_gpt_conversation'),false);
// Command detector parity with backend addressed_command.
assert.equal(addressedBody('@cursor\nDo X'),'Do X');
assert.equal(addressedBody('@CURSOR\r\n  payload  '),'  payload  ');
assert.equal(addressedBody('Обычный разговор'),null);
assert.equal(addressedBody('Текст про <<<CURSOR_TASK>>> и <<<END_CURSOR_TASK>>>.'),null);
assert.equal(addressedBody('@cursor\nтекст про <<<CURSOR_TASK>>>'),'текст про <<<CURSOR_TASK>>>');
assert.equal(addressedBody('@bridge\ntarget: codex\nmodel: model-id\nreal task\n@endbridge'),'real task');
assert.equal(addressedBody('@bridge\nreal task\n@endbridge'),null);
assert.equal(addressedBody('@bridge\ntarget: codex\nreal task'),null);
assert.equal(addressedBody('@cursor\nDo X\n@Sol\nDo Y'),null);
assert.equal(addressedBody('@cursor\n'),null);
assert.equal(addressedBody('text\n<<<CURSOR_TASK>>>\nОткрой файл\nи правь\n<<<END_CURSOR_TASK>>>\nbye'),'Открой файл\nи правь');
assert.equal(addressedBody('<<<CURSOR_TASK>>>\n   \n<<<END_CURSOR_TASK>>>'),null);       // empty
assert.equal(addressedBody('<<<CURSOR_TASK>>>\nno end'),null);                           // unclosed
assert.equal(addressedBody('<<<CURSOR_TASK>>>a<<<CURSOR_TASK>>>b<<<END_CURSOR_TASK>>>'),null); // nested/dup
assert.equal(addressedBody('<<<CURSOR_TASK>>>a<<<END_CURSOR_TASK>>>b<<<CURSOR_TASK>>>c<<<END_CURSOR_TASK>>>'),null); // two blocks
assert.equal(addressedBody('@cursor prose\n<<<CURSOR_TASK>>>\nreal task\n<<<END_CURSOR_TASK>>>'),'real task'); // block precedence
assert.equal(addressedBody('<<<CURSOR_TASK>>>\ntarget: CursorCLI\nmodel: fixture[fast]\nreal task\n<<<END_CURSOR_TASK>>>'),'real task');
assert.equal(addressedBody('<<<CURSOR_TASK>>>\ntarget: Codex\nmodel: fixture\n<<<END_CURSOR_TASK>>>'),null);
assert.equal(addressedBody('<<<CURSOR_TASK>>>\nmodel: --invalid\nreal task\n<<<END_CURSOR_TASK>>>'),null);
const pin='6afdc505-8cb4-83eb-9181-3e14a23f63c8';
const row=(id,state='complete',text='@cursor\nOffline task')=>({id,role:'assistant',state,text});
const old=row('old'),snap=(rows,busy=false)=>({ok:true,pin,rows,busy,atLatest:true});
{
 const tracker=new Tracker(pin);
 const stale='<<<CURSOR_TASK>>>\nнезавершённый блок';
 const fresh='@bridge\ntarget: codex\nreal task\n@endbridge';
 tracker.seed(snap([old]));
 tracker.update(snap([old,row('stale','in_progress',stale)]),1000);
 const staleDone=row('stale','complete',stale);
 tracker.update(snap([old,staleDone]),1100);
 assert.deepEqual(tracker.update(snap([old,staleDone]),1450),[]);
 assert.equal(tracker.lastNote.reason,'marker_incomplete');
 tracker.update(snap([old,staleDone,row('new','in_progress',fresh)]),1500);
 tracker.update(snap([old,staleDone,row('new','complete',fresh)]),1600);
 assert.deepEqual(tracker.update(snap([old,staleDone,row('new','complete',fresh)]),1950).map(e=>e.response_id),['new']);
 assert.deepEqual(tracker.update(snap([old,staleDone,row('new','complete',fresh)]),2300),[]);
 assert.equal(tracker.lastNote.reason,'emitted');
 assert.equal(tracker.seen.has('stale'),true);
}
assert.equal(pinOf('https://chatgpt.com.evil/c/'+pin),null);
assert.equal(pinOf('https://chatgpt.com/c/'+pin),pin);
assert.equal(pinOf('https://chatgpt.com/c/'+pin+'?utm_source=chatgpt.com'),pin);
assert.equal(pinOf('https://chatgpt.com/c/'+pin+'#pricing'),pin);
assert.equal(pinOf('https://chatgpt.com/c/'+pin+'?utm_source=chatgpt.com#pricing'),pin);
assert.equal(pinOf('https://chatgpt.com/g/g-p-abc/c/'+pin),null);
assert.equal(pinOf('https://chatgpt.com/c/'+pin+'/extra?utm_source=chatgpt.com'),null);
assert.equal(pinOf('https://user:pass@chatgpt.com/c/'+pin),null);
{
 const {JSDOM}=require(jsdomPath);
 const html='<main><div class="thread-scroll-container"><div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="old">old</div></div></div></main><div id="prompt-textarea" contenteditable="true"></div>';
 const dom=new JSDOM(html,{url:'https://chatgpt.com/c/'+pin});const w=dom.window;
 w.HTMLElement.prototype.getClientRects=()=>[{}];
 Object.defineProperty(w.document,'readyState',{value:'complete'});
 Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
 Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
 global.getComputedStyle=w.getComputedStyle.bind(w);
 const legacy=snapshot(w.document,w.location.href);
 assert.equal(legacy.ok,true);
 assert.equal(legacy.rows[0].id,'old');
 w.document.querySelector('[data-message-id]').removeAttribute('data-message-id');
 assert.equal(snapshot(w.document,w.location.href).reason,'message_id_missing');
 assert.equal(snapshot(w.document,'https://another.example').reason,'not_gpt_conversation');
 const live=w.document;
 live.body.innerHTML='<main><div class="thread-scroll-container"><div data-turn-key="turn-1"><div><h4 data-conversation-role="user">Вы сказали</h4><div data-user-message-bubble data-chatgpt-search-message-ids="5a1835eb-81e0-4000-8000-000000000001">question</div></div><div data-talvt-turn-state="complete"><h4 data-conversation-role="assistant">ChatGPT</h4><div data-markdown-copy-content data-chatgpt-selection-message-id="e3c1b247-6910-4000-8000-000000000002" data-dil-message-id="e3c1b247-6910-4000-8000-000000000002">answer body</div><div data-testid="chatgpt-writing-block"><div class="ProseMirror" role="textbox" contenteditable="true">answer body</div></div></div></div></div></main><div data-composer-markdown class="ProseMirror" role="textbox" contenteditable="true"></div>';
 const current=snapshot(live,w.location.href);
 assert.equal(current.ok,true,current.reason);
 assert.deepEqual(current.rows.map(r=>r.role),['user','assistant']);
 assert.deepEqual(current.rows.map(r=>r.id),['5a1835eb-81e0-4000-8000-000000000001','e3c1b247-6910-4000-8000-000000000002']);
 assert.equal(current.rows[1].text,'answer body');
 assert.equal(current.busy,false);
 assert.equal(current.atLatest,true);
 const running=new Tracker(pin);
 running.seed({...current,busy:true,rows:current.rows.map(r=>r.role==='assistant'?{...r,state:'in_progress'}:r)});
 assert.deepEqual(running.update(current,1000),[]);
 live.querySelector('[data-composer-markdown]').insertAdjacentHTML('afterend','<div class="ProseMirror" role="textbox" contenteditable="true"></div>');
 assert.equal(snapshot(live,w.location.href).reason,'composer_ambiguous');
 delete global.getComputedStyle;dom.window.close();
}
{
 // Live ChatGPT bug: each markdown paragraph is its own <p>. textContent glued
 // "@cursor" to the next paragraph and both command formats failed to capture.
 const {JSDOM}=require(jsdomPath);
 const body=
  '<main><div class="thread-scroll-container">'+
  '<div data-talvt-turn-state="complete"><h4 data-conversation-role="assistant"></h4>'+
  '<div data-markdown-copy-content data-chatgpt-selection-message-id="e3c1b247-6910-4000-8000-0000000000aa" data-dil-message-id="e3c1b247-6910-4000-8000-0000000000aa">'+
  '<p>@cursor</p><p>BRIDGE_CAPTURE_NEWLINE_OK</p>'+
  '</div></div></div></main><div id="prompt-textarea" contenteditable="true"></div>';
 const dom=new JSDOM(body,{url:'https://chatgpt.com/c/'+pin});
 const w=dom.window; w.HTMLElement.prototype.getClientRects=()=>[{}];
 Object.defineProperty(w.document,'readyState',{value:'complete'});
 Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
 Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
 global.getComputedStyle=w.getComputedStyle.bind(w);
 const glued=w.document.querySelector('[data-markdown-copy-content]');
 assert.equal((glued.textContent||'').trim(),'@cursorBRIDGE_CAPTURE_NEWLINE_OK'); // old bug
 assert.equal(extractMessageText(glued),'@cursor\nBRIDGE_CAPTURE_NEWLINE_OK');
 const shot=snapshot(w.document,w.location.href);
 assert.equal(shot.ok,true,shot.reason);
 assert.equal(shot.rows[0].text,'@cursor\nBRIDGE_CAPTURE_NEWLINE_OK');
 assert.equal(addressedBody(shot.rows[0].text),'BRIDGE_CAPTURE_NEWLINE_OK');
 // CURSOR_TASK across paragraphs + fenced code keeps newlines and fence body.
 // Markers must be text nodes (innerHTML would eat '<').
 glued.textContent='';
 const add=(tag,text)=>{ const el=w.document.createElement(tag); if(text!=null) el.textContent=text; glued.appendChild(el); return el; };
 add('p','plan'); add('p','<<<CURSOR_TASK>>>'); add('p','target: Bridge');
 const pre=add('pre'); const code=w.document.createElement('code'); code.textContent='line1\nline2'; pre.appendChild(code);
 const copy=w.document.createElement('button'); copy.textContent='Copy code'; glued.appendChild(copy);
 add('p','<<<END_CURSOR_TASK>>>');
 const taskText=extractMessageText(glued);
 assert.equal(taskText.includes('\n'),true);
 assert.equal(taskText.includes('Copy code'),false);
 assert.match(taskText,/<<<CURSOR_TASK>>>/);
 assert.match(taskText,/target: Bridge\nline1\nline2/);
 // peelTarget strips the first target: line — body kept for routing.
 assert.equal(addressedBody(taskText),'line1\nline2');
 const shot2=snapshot(w.document,w.location.href);
 assert.equal(addressedBody(shot2.rows[0].text),'line1\nline2');
 assert.match(shot2.rows[0].text,/<<<CURSOR_TASK>>>/);
 assert.match(shot2.rows[0].text,/target: Bridge/);
 delete global.getComputedStyle;dom.window.close();
}
{
 // Multiple visible <main>: pick the one that owns the pinned chat, ignore the foreign one.
 const {JSDOM}=require(jsdomPath);
 const other='00000000-0000-4000-8000-0000000000aa';
 const mk=scope=>'<main><div data-chatgpt-conversation-selection-target="'+scope+'"><div class="thread-scroll-container">'+
   '<div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="m-'+scope.slice(0,4)+'">hi</div></div></div></div></main>';
 const dom=new JSDOM(mk(other)+mk(pin)+'<div id="prompt-textarea" contenteditable="true"></div>',{url:'https://chatgpt.com/c/'+pin});
 const w=dom.window; w.HTMLElement.prototype.getClientRects=()=>[{}];
 Object.defineProperty(w.document,'readyState',{value:'complete'});
 Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
 Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
 global.getComputedStyle=w.getComputedStyle.bind(w);
 const s=snapshot(w.document,w.location.href);
 assert.equal(s.ok,true,s.reason);
 assert.equal(s.rows.length,1);
 assert.equal(s.rows[0].id,'m-'+pin.slice(0,4)); // pinned surface only, foreign ignored
 // Two surfaces that both claim the pinned chat is genuinely ambiguous.
 w.document.body.insertAdjacentHTML('afterbegin',mk(pin));
 const amb=snapshot(w.document,w.location.href);
 assert.equal(amb.reason,'conversation_surface_ambiguous');
 assert.ok(String(amb.detail||'').includes('pinned=2'));
 delete global.getComputedStyle;dom.window.close();
}
{
 const t=new Tracker(pin);t.seed(snap([old]));
 assert.deepEqual(t.update(snap([old,row('hydrated-old')]),100),[]);
 const streaming=row('new','in_progress');
 assert.deepEqual(t.update(snap([old,streaming],true),200),[]);
 assert.deepEqual(t.update(snap([old,row('new')]),300),[]);
 assert.equal(t.update(snap([old,row('new')]),600).length,1);
 assert.deepEqual(t.update(snap([old,row('new')]),1000),[]);
}
{
 // Live regression 2026-11-28: in_progress without global busy must still enter started.
 // Otherwise the popup shows "streaming" and completion is discarded as no_streaming_seen.
 const miss=new Tracker(pin);miss.seed(snap([old]));
 const body='<<<CURSOR_TASK>>>\ntarget: WorkerDirect\nWORKER_DIRECT\n{"tool":"read_file","args":{"path":"hello.txt"}}\n<<<END_CURSOR_TASK>>>';
 assert.deepEqual(miss.update(snap([old,row('live','in_progress',body)],false),100),[]);
 assert.equal(miss.lastNote.reason,'streaming');
 assert.ok(miss.started.has('live'));
 miss.update(snap([old,row('live','complete',body)],false),200);
 const caught=miss.update(snap([old,row('live','complete',body)],false),600);
 assert.equal(caught.length,1);
 assert.equal(caught[0].response_id,'live');
 assert.equal(caught[0].transition,'streaming_to_complete');
 assert.equal(addressedBody(caught[0].text),'WORKER_DIRECT\n{"tool":"read_file","args":{"path":"hello.txt"}}');
}
{
 // Lingering Stop tip must not keep busy after the turn is complete (streaming bug).
 const stuck=new Tracker(pin);stuck.seed(snap([old]));
 const body='<<<CURSOR_TASK>>>\nDo X\n<<<END_CURSOR_TASK>>>';
 stuck.update(snap([old,row('n','in_progress',body)],true),100);
 stuck.update(snap([old,row('n','complete',body)],true),200);
 const out=stuck.update(snap([old,row('n','complete',body)],true),600);
 assert.equal(out.length,1,'complete turn must emit even if global busy stays true');
}
{
 // Snapshot busy ignores human-message Stop Ctrl tips; real stop-button still counts.
 const {JSDOM}=require(jsdomPath);
 const tip='<button aria-label="Stop Ctrl+⏎">Stop</button>';
 const stop='<button data-testid="stop-button" aria-label="Stop generating">Stop</button>';
 const shell=(extra)=>'<main><div class="thread-scroll-container"><div data-talvt-turn-state="complete">'+
  '<div data-message-author-role="assistant" data-message-id="a1">hi</div></div>'+extra+
  '</div></main><div id="prompt-textarea" contenteditable="true"></div>';
 const dom=new JSDOM(shell(tip),{url:'https://chatgpt.com/c/'+pin});
 const w=dom.window; w.HTMLElement.prototype.getClientRects=()=>[{}];
 Object.defineProperty(w.document,'readyState',{value:'complete'});
 Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
 Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
 global.getComputedStyle=w.getComputedStyle.bind(w);
 assert.equal(snapshot(w.document,w.location.href).busy,false);
 w.document.querySelector('main').insertAdjacentHTML('beforeend',stop);
 assert.equal(snapshot(w.document,w.location.href).busy,true);
 delete global.getComputedStyle;dom.window.close();
}
{
 const reload=new Tracker(pin);reload.seed(snap([old,row('new')]));
 assert.deepEqual(reload.update(snap([old,row('new')]),2000),[]);
 // Late composer: the answer already on screen is baseline. Only a later stream emits.
 const late=new Tracker(pin);
 const shown=snap([old,row('resume','complete','<<<CURSOR_TASK>>>\nBRIDGE_AUTO_RESUME_OK\n<<<END_CURSOR_TASK>>>')]);
 late.seed(shown);
 assert.deepEqual(late.update(shown,1000),[]);
 const fresh='<<<CURSOR_TASK>>>\nпосле восстановления\n<<<END_CURSOR_TASK>>>';
 late.update(snap([old,row('resume'),row('next','in_progress',fresh)],true),1100);
 late.update(snap([old,row('resume'),row('next','complete',fresh)]),1200);
 const resumed=late.update(snap([old,row('resume'),row('next','complete',fresh)]),1600);
 assert.equal(resumed.length,1);
 assert.equal(resumed[0].response_id,'next');
}
{
 const t=new Tracker(pin);t.seed(snap([old]));
 t.update(snap([old,row('n','in_progress')],true),0);
 t.update(snap([old,row('n','complete','@cursor\nA')]),100);
 t.update(snap([old,row('n','complete','@cursor\nB')]),300);
 assert.equal(t.update(snap([old,row('n','complete','@cursor\nB')]),500).length,0);
 assert.equal(t.update(snap([old,row('n','complete','@cursor\nB')]),600).length,1);
}
{
 
// Early complete without END must not tombstone; later END still emits once.
{
  const pin='6b0a920f-2028-83ed-9bb6-f030da887f6e';
  const tracker=new (require('./extension/core.js').Tracker)(pin);
  const row=(id,state,text)=>({id,role:'assistant',state,text});
  const snap=rows=>({ok:true,pin,rows,busy:false,atLatest:true});
  const early='<<<CURSOR_TASK>>>\ntarget: Codex\nНе изменяй файлы и не запускай команды. Ответь ровно одной строкой:\nBRIDGE_M2_CODEX_FINAL_8F31C2';
  const full=early+'\n<<<END_CURSOR_TASK>>>';
  tracker.seed(snap([row('anchor','complete','baseline')]));
  let now=1000;
  assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','in_progress',early)]),now),[]);
  now+=50; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',early)]),now),[]);
  now+=400; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',early)]),now),[]);
  assert.equal(tracker.lastNote.reason,'marker_incomplete');
  assert.equal(tracker.seen.has('x'),false);
  now+=50; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',full)]),now),[]);
  now+=400; const got=tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',full)]),now);
  assert.equal(got.length,1);
  assert.match(got[0].text,/BRIDGE_M2_CODEX_FINAL_8F31C2/);
  assert.equal(tracker.seen.has('x'),true);
  // Ordinary non-command complete still seals once and never re-emits.
  now+=50; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',full),row('y','in_progress','просто текст')]),now),[]);
  now+=50; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',full),row('y','complete','просто текст')]),now),[]);
  now+=400; assert.deepEqual(tracker.update(snap([row('anchor','complete','baseline'),row('x','complete',full),row('y','complete','просто текст')]),now),[]);
  assert.equal(tracker.lastNote.reason,'marker_missing');
  assert.equal(tracker.seen.has('y'),true);
}

// CURSOR_TASK block answer streams then completes -> emits one command (full text).
 const block='Вот план.\n<<<CURSOR_TASK>>>\nСделай рефактор\n<<<END_CURSOR_TASK>>>\nГотово.';
 const t=new Tracker(pin);t.seed(snap([old]));
 t.update(snap([old,row('n','in_progress',block)],true),0);
 t.update(snap([old,row('n','complete',block)]),100);
 const out=t.update(snap([old,row('n','complete',block)]),500);
 assert.equal(out.length,1);
 assert.equal(out[0].text,block); // full answer transmitted; backend extracts the block body
}
{
 // Malformed block (unclosed) answer never emits — treated as ordinary conversation.
 const bad='<<<CURSOR_TASK>>>\nнезакрытый';
 const t=new Tracker(pin);t.seed(snap([old]));
 t.update(snap([old,row('n','in_progress',bad)],true),0);
 t.update(snap([old,row('n','complete',bad)]),100);
 assert.deepEqual(t.update(snap([old,row('n','complete',bad)]),500),[]);
}
{
 const t=new Tracker(pin);t.seed(snap([old]));
 assert.equal(t.update({...snap([old,row('n','in_progress')],true),pin:'other'},100).length,0);
 assert.equal(t.blocked,false);
 assert.equal(t.update(snap([old,row('n','in_progress')],true),200).length,0);
 assert.equal(t.update(snap([old,row('n')]),600).length,0);
 assert.equal(t.update(snap([old,row('n')]),900).length,1);
}
{
 const away=new Tracker(pin);away.seed({...snap([old]),atLatest:false});
 assert.equal(away.blocked,false);
 assert.deepEqual(away.update({...snap([old,row('historical')]),atLatest:false},100),[]);
 assert.equal(away.update(snap([old,row('historical'),row('live','in_progress')],true),200).length,0);
 assert.equal(away.update(snap([old,row('historical'),row('live')]),600).length,0);
 assert.equal(away.update(snap([old,row('historical'),row('live')]),900).length,1);
}
{
 const recycled=new Tracker(pin);recycled.seed(snap([old]));
 assert.deepEqual(recycled.update(snap([row('other')]),100),[]);
 assert.equal(recycled.blocked,false);
 assert.equal(recycled.update(snap([row('other'),row('live','in_progress')],true),200).length,0);
 assert.equal(recycled.update(snap([row('other'),row('live')]),600).length,0);
 assert.equal(recycled.update(snap([row('other'),row('live')]),900).length,1);
}
{
 const t=new Tracker(pin);t.seed(snap([old]));t.update(snap([old,row('n','in_progress','ordinary')],true),100);
 t.update(snap([old,row('n','complete','ordinary')]),200);assert.deepEqual(t.update(snap([old,row('n','complete','ordinary')]),600),[]);
}
{
 const {JSDOM}=require(jsdomPath);
 const html='<main><div class="thread-scroll-container"><div><h4 data-conversation-role="user"></h4><div data-user-message-bubble data-chatgpt-search-message-ids="5a1835eb-81e0-4000-8000-000000000001">q</div></div><div data-talvt-turn-state="complete"><h4 data-conversation-role="assistant"></h4><div data-markdown-copy-content data-chatgpt-selection-message-id="e3c1b247-6910-4000-8000-000000000002">done</div></div></div></main><div class="ProseMirror" role="textbox" contenteditable="true"></div>';
 const dom=new JSDOM(html,{url:'https://chatgpt.com/c/'+pin}); const w=dom.window;
 w.HTMLElement.prototype.getClientRects=()=>[{}];
 Object.defineProperty(w.document,'readyState',{value:'complete'});
 global.getComputedStyle=w.getComputedStyle.bind(w);
 let top=6569.6;
 const view=w.document.querySelector('.thread-scroll-container');
 Object.defineProperty(view,'scrollHeight',{get:()=>7074});
 Object.defineProperty(view,'clientHeight',{get:()=>504});
 Object.defineProperty(view,'scrollTop',{get:()=>top});
 const shot=snapshot(w.document,w.location.href);
 assert.equal(shot.ok,true,shot.reason);
 assert.equal(shot.atLatest,true);
 const t=new Tracker(pin); t.seed(shot);
 top=6500;
 const moved=snapshot(w.document,w.location.href);
 assert.equal(moved.atLatest,false);
 assert.equal(t.update(moved,100).length,0);
 assert.equal(t.blocked,false);
 delete global.getComputedStyle; w.close();
}
(async()=>{
 const data={},local={},calls=[],injected=[],listeners={};
 let granted=true;
 const chrome={runtime:{id:'a'.repeat(32),getURL:p=>'chrome-extension://'+'a'.repeat(32)+'/'+p,
   onMessage:{addListener:f=>listeners.message=f},onStartup:{addListener:f=>listeners.startup=f},
   sendNativeMessage:async(host,message)=>{calls.push(message);return {ok:true,pin:message.chat_id,lease:'lease',delivery:'disabled'};}},
  permissions:{contains:async()=>granted},
  storage:{
   session:{get:async key=>typeof key==='string'?{[key]:data[key]}:data,set:async patch=>Object.assign(data,patch),clear:async()=>{for(const k of Object.keys(data))delete data[k];}},
   local:{get:async key=>typeof key==='string'?{[key]:local[key]}:local,set:async patch=>Object.assign(local,patch)}},
  scripting:{executeScript:async target=>{injected.push(target);}},tabs:{query:async()=>[{id:1,url:'https://chatgpt.com/c/'+pin,status:'complete',active:true}],
    get:async()=>({url:'https://chatgpt.com/c/'+pin}),sendMessage:async(_id,message)=>message&&message.kind==='ping'?{ok:true}:{},onUpdated:{addListener:f=>listeners.update=f},onRemoved:{addListener:f=>listeners.remove=f}}};
 const context=vm.createContext({chrome,crypto:require('node:crypto').webcrypto,TextEncoder,URL,console});
 context.importScripts=name=>vm.runInContext(fs.readFileSync(path.join(__dirname,'extension',name),'utf8'),context);
 vm.runInContext(fs.readFileSync(path.join(__dirname,'extension/worker.js'),'utf8'),context);
 const send=(message,sender)=>new Promise(resolve=>listeners.message(message,sender,resolve));
 const popup={id:chrome.runtime.id,url:chrome.runtime.getURL('popup.html')};
 assert.equal((await send({kind:'select'},popup)).ok,true);
 assert.equal(local.watch.enabled,true);
 assert.equal(local.watch.pin,pin);
 assert.equal(injected.length,1);
 const sender={id:chrome.runtime.id,tab:{id:1},frameId:0,documentId:'doc-a',documentLifecycle:'active',url:'https://chatgpt.com/c/'+pin};
 assert.equal((await send({kind:'blocked',reason:'composer_ambiguous'},sender)).ok,true);
 assert.match(data.status,/композеров несколько/);
 for(const bad of [{...sender,tab:{id:2}},{...sender,frameId:1},{...sender,documentLifecycle:'cached'},{...sender,url:'https://chatgpt.com/c/other'}])
  assert.equal((await send({kind:'hello',chat_id:pin},bad)).ok,false);
 assert.equal(calls.length,0);
 assert.equal((await send({kind:'hello',chat_id:pin},sender)).ok,true);
 const event={chat_id:pin,response_id:'response',text:'@cursor\nOffline task',complete:true,anchor_id:'old',transition:'streaming_to_complete',completed_at_ms:Date.now()-500};
 assert.equal((await send({kind:'candidate',event},sender)).ok,true);
 assert.equal((await send({kind:'candidate',event},sender)).ok,false);
 assert.equal(calls.filter(x=>x.kind==='candidate').length,1);
 assert.match(calls.find(x=>x.kind==='candidate').sha256,/^[0-9a-f]{64}$/);
 await listeners.update(1,{status:'loading'});
 assert.equal(data.session,null);
 assert.equal(local.watch.enabled,true);
 assert.equal((await send({kind:'candidate',event:{...event,response_id:'after-navigation'}},sender)).ok,false);
 chrome.tabs.query=async()=>[{id:1,url:'https://chatgpt.com/c/'+pin+'?utm_source=chatgpt.com'}];
 assert.equal((await send({kind:'select'},popup)).ok,true);
 assert.equal(data.selected.pin,pin);
 const tracked={...sender,url:'https://chatgpt.com/c/'+pin+'?utm_source=chatgpt.com#pricing'};
 assert.equal((await send({kind:'hello',chat_id:pin},tracked)).ok,true);
 chrome.tabs.query=async()=>[{id:1,url:'https://chatgpt.com/g/g-p-abc/c/'+pin}];
 assert.equal((await send({kind:'select'},popup)).error,'not_GPT_conversation');
 assert.equal((await send({kind:'stop'},popup)).ok,true);
 assert.equal(local.watch.enabled,false);
 assert.equal((await send({kind:'candidate',event},sender)).ok,false);
 assert.equal(calls.at(-1).kind,'stop');
 local.watch={pin,enabled:true};
 for(const k of Object.keys(data)) delete data[k];
 chrome.tabs.query=async()=>[{id:1,url:'https://chatgpt.com/c/'+pin,status:'complete',active:true}];
 const before=calls.filter(x=>x.kind==='candidate').length;
 const injectedBefore=injected.length;
 await listeners.startup();
 assert.equal(injected.length,injectedBefore+1);
 assert.equal(calls.filter(x=>x.kind==='candidate').length,before);
 granted=false;
 const held=injected.length;
 await listeners.startup();
 assert.equal(injected.length,held);
 delete data.selected; delete data.session;
 await listeners.update(1,{status:'complete'});
 assert.equal(injected.length,held);
 granted=true;
 await listeners.update(1,{status:'complete'});
 assert.equal(injected.length,held+1);
 assert.equal(calls.filter(x=>x.kind==='candidate').length,before);
 // Idempotent auto-resume: a live leased document for the saved chat must not re-inject
 // (and reset the baseline) when the worker wakes again.
 const steady=injected.length;
 data.selected={tabId:1,pin}; data.session={pin,documentId:'doc-r',lease:'lease'};
 await listeners.startup();
 assert.equal(injected.length,steady);
 chrome.tabs.sendMessage=async()=>{throw Error('no-receiver');};
 const deadInjected=injected.length;
 const deadCandidates=calls.filter(x=>x.kind==='candidate').length;
 await listeners.startup();
 assert.equal(injected.length,deadInjected+1);
 assert.equal(calls.filter(x=>x.kind==='candidate').length,deadCandidates);
 assert.equal(calls.at(-1).kind,'stop');
 delete data.selected; delete data.session;
 const newPin='6ad9065a-8d94-83ed-82dd-f713b472d8df';
 const newUrl='https://chatgpt.com/c/'+newPin;
 chrome.tabs.query=async()=>[{id:2,url:newUrl}];
 chrome.tabs.get=async()=>({url:newUrl});
 assert.equal((await send({kind:'rebind'},sender)).ok,false);
 assert.equal((await send({kind:'rebind'},popup)).ok,true);
 assert.equal(calls.at(-1).kind,'rebind');
 assert.equal(calls.at(-1).chat_id,newPin);
 assert.equal(data.selected.pin,newPin);
 assert.equal(data.session,null);
 assert.equal((await send({kind:'candidate',event},sender)).error,'source_mismatch:tab_id');
 assert.equal((await send({kind:'hello',chat_id:newPin},{...sender,tab:{id:2},url:newUrl,documentId:'doc-b'})).ok,true);
 assert.equal(data.session.pin,newPin);
 console.log('Extension tracker/source isolation/dedupe: PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});
