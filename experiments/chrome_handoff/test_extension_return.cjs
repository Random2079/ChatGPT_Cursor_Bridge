const assert=require('node:assert/strict');
const {createHash,webcrypto}=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {JSDOM}=require('../../desktop_ui/node_modules/jsdom');
const script=name=>fs.readFileSync(path.join(__dirname,'extension',name),'utf8');
const pin='6afdc505-8cb4-83eb-9181-3e14a23f63c8';
const url='https://chatgpt.com/c/'+pin;
const scope={pin,binding_id:'binding-one',document_id:'doc-one'};
const payload='<<<BRIDGE_RESULT>>>\nanswer\n<<<END_BRIDGE_RESULT>>>';
const offer={item_id:'item-one',binding_id:scope.binding_id,grant:'a'.repeat(64),payload,
  payload_sha256:createHash('sha256').update(payload).digest('hex')};
function deferred(){
  let resolve;
  const promise=new Promise(done=>{resolve=done;});
  return {promise,resolve};
}
const turns='<div class="thread-scroll-container">'+
  '<div data-message-author-role="user" data-message-id="old-user">question</div>'+
  '<div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="old-agent">answer</div></div>'+
'</div>';
const composer='<form data-testid="composer"><textarea id="prompt-textarea"></textarea>'+
  '<button data-testid="send-button" type="button">Send</button></form>';

function browser({edit=()=>{},onClick,request,receiptBeforeMs=80,appearAt=null,answer=payload,diagnostics=false}={}){
  const dom=new JSDOM('<main>'+turns+'</main>'+composer,{url,runScripts:'outside-only'});
  const w=dom.window,d=w.document, calls=[], geometry=[], listeners=new Map();
  const message={...offer,payload:answer,payload_sha256:createHash('sha256').update(answer).digest('hex')};
  w.HTMLElement.prototype.getClientRects=()=>[{}];
  Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
  Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
  Object.defineProperty(d,'readyState',{value:'complete'});
  Object.defineProperty(d,'hidden',{value:true});
  Object.defineProperty(w,'crypto',{value:webcrypto});
  w.TextEncoder=TextEncoder;
  w.HTMLElement.prototype.focus=()=>{throw Error('focus is forbidden');};
  w.HTMLElement.prototype.scrollIntoView=w.HTMLElement.prototype.scrollTo=w.scrollTo=
    ()=>{throw Error('forced scroll is forbidden');};
  const debug=w.console.debug;
  w.console.debug=(event,details,...rest)=>event==='Bridge return geometry'
    ?geometry.push(details):debug(event,details,...rest);
  const addListener=d.addEventListener.bind(d);
  d.addEventListener=(type,listener,options)=>{
    listeners.set(type,listener);
    addListener(type,listener,options);
  };
  w.eval(script('core.js'));w.eval(script('return_dom.js'));
  let clock=1000, clicks=0, reserved=false, committed=false, appeared=false;
  const source=()=>d.querySelector('#prompt-textarea');
  const addTurn=(id,text)=>{
    const node=d.createElement('div');
    node.setAttribute('data-message-author-role','user');node.setAttribute('data-message-id',id);
    node.textContent=text;d.querySelector('.thread-scroll-container').append(node);
  };
  const send=async msg=>{
    if(msg.kind==='return_poll') return {ok:true,scope,diagnostics_v1:diagnostics,offer:reserved?null:message};
    if(msg.kind==='return_prepare'){
      reserved=true;
      return {ok:true,scope,prepared:true,item_id:offer.item_id};
    }
    if(msg.kind==='return_commit'){
      if(committed) return {ok:false,error:'return_grant_invalid'};
      committed=true;
      return {ok:true,scope,committed:true,item_id:offer.item_id,
        send_before_ms:clock+20,receipt_before_ms:clock+receiptBeforeMs};
    }
    return {ok:true,recorded:true};
  };
  const advance=async ms=>{
    const start=clock; clock+=ms;
    if(appearAt!=null && !appeared && start<appearAt && clock>=appearAt){
      appeared=true; addTurn('late-user',answer); source().value='';
    }
  };
  const runNew=()=>w.BridgeHandoffReturn.create(scope,{
    request:msg=>{calls.push(msg);return request?request(msg,send):send(msg);},
    now:()=>clock,sleep:advance,build:()=>'a'.repeat(64),limits:{readyMs:15,ackMs:25,ackMarginMs:5,stepMs:5}
  });
  const fixture={w,d,calls,geometry,source,addTurn,runNew,get clicks(){return clicks;},clock:ms=>{clock+=ms;},
    userEvent:(type,target)=>listeners.get(type)?.({type,target,isTrusted:true})};
  edit(fixture);
  d.querySelector('[data-testid="send-button"]').addEventListener('click',()=>{
    clicks++;
    if(onClick) onClick(fixture);
    else if(appearAt==null){addTurn('new-user',answer);source().value='';}
    else source().value='';
  });
  return fixture;
}

async function domTests(){
  let f=browser();
  let runner=f.runNew();
  await runner.run();
  assert.equal(f.clicks,1);
  assert.deepEqual(f.calls.map(m=>m.kind),['return_poll','return_prepare','return_commit','return_ack']);
  assert.equal(f.calls.at(-1).outcome,'sent');
  assert.equal(f.calls.at(-1).turn_id,'new-user');
  f.w.close();

  // The background page lays out its growing composer while the commit is in flight.
  for(const [event,reason] of [
    ['cancel','insert_controller_cancelled'],['stop','insert_controller_stopped'],
    ['beforeinput','insert_trusted_edit_changed'],['compositionstart','insert_composition_active'],
  ]){
    const waiting=deferred(),release=deferred();
    f=browser({diagnostics:true,request:async (message,send)=>{
      const response=await send(message);
      if(message.kind==='return_prepare'){waiting.resolve();await release.promise;}
      return response;
    }});
    runner=f.runNew();
    const attempt=runner.run();
    await waiting.promise;
    if(event==='cancel'||event==='stop')runner[event]();
    else f.userEvent(event,f.source());
    release.resolve();await attempt;
    const refusal=f.calls.at(-1);
    assert.equal(refusal.kind,'return_fail');
    assert.equal(refusal.reason,reason);
    assert.equal(refusal.diagnostics.build,'a'.repeat(64));
    assert.ok(refusal.diagnostics.events.prepare_reply);
    assert.equal(refusal.diagnostics.events.trusted_edit?.reason,event==='cancel'||event==='stop'?undefined:event);
    assert.equal(f.source().value,'');
    assert.equal(f.clicks,0);
    f.w.close();
  }

  f=browser({diagnostics:true});
  await f.runNew().run();
  const receipt=f.calls.find(message=>message.kind==='return_ack');
  assert.ok(receipt.diagnostics.events.after_insert);
  assert.ok(receipt.diagnostics.events.before_send);
  assert.ok(receipt.diagnostics.events.click);
  assert.equal(receipt.diagnostics.events.receipt.reason,'sent');
  assert.equal(f.clicks,1);
  f.w.close();

  for(const [count,mode] of [[1,'layout'],[6,'layout'],[1,'br'],[1,'text_lf'],[1,'changed_href'],
    [1,'trusted_edit'],[1,'final_br']]){
    const text=Array.from({length:count},(_,i)=>`См. [ссылка ${i}](https://example.test/${i})`).join(' · ');
    const answer=`<<<BRIDGE_RESULT>>>\n${text}\n<<<END_BRIDGE_RESULT>>>`;
    const layoutText=answer.replaceAll('](https://','](\nhttps://');
    f=browser({answer,diagnostics:true,request:async (message,send)=>{
      const reply=await send(message);
      if(mode==='final_br' && message.kind==='return_commit'){
        f.source().querySelector('a').before(f.d.createElement('br'));
      }
      return reply;
    },edit:fixture=>{
      const {d}=fixture;
      const editor=d.createElement('div');
      editor.id='prompt-textarea';
      editor.setAttribute('contenteditable','true');
      fixture.source().replaceWith(editor);
      Object.defineProperty(editor,'innerText',{get:()=>editor.textContent?layoutText:''});
      editor.addEventListener('input',event=>{
        if(!event.data) return;
        editor.replaceChildren();
        const pieces=event.data.split(/(https:\/\/example\.test\/\d+)/);
        for(const [i,piece] of pieces.entries()){
          if(!(i%2)){editor.append(piece);continue;}
          if(mode==='br')editor.append(d.createElement('br'));
          if(mode==='text_lf')editor.append('\n');
          const link=d.createElement('a');
          link.href=mode==='changed_href'?'https://other.test/':piece;
          link.textContent=piece;
          editor.append(link);
        }
        if(mode==='trusted_edit')fixture.userEvent('beforeinput',editor);
      });
    },onClick:fixture=>{
      assert.equal(fixture.source().textContent,answer);
      fixture.addTurn('url-result',answer);
      fixture.source().replaceChildren();
    }});
    await f.runNew().run();
    if(mode==='layout'){
      assert.equal(f.clicks,1);
      assert.equal(f.calls.at(-1).outcome,'sent');
    } else {
      assert.equal(f.clicks,0,mode);
      assert.equal(f.calls.at(-1).reason,mode==='trusted_edit'?'preflight_user_edit_or_composition':
        mode==='final_br'?'send_composer_text_mismatch':'preflight_composer_text_mismatch');
    }
    await f.runNew().run();
    assert.equal(f.calls.filter(message=>message.kind==='return_prepare').length,1);
    f.w.close();
  }

  for(const cause of ['client_height','scroll_height','user_position','user_wheel','unexplained','window_resize']){
    let growth=0, viewportLoss=0, scrollTop=400;
    f=browser({
      answer:'long result\n'.repeat(78).trim(),
      edit:({d})=>{
        const view=d.querySelector('.thread-scroll-container');
        Object.defineProperties(view,{
          clientHeight:{get:()=>400-viewportLoss},scrollHeight:{get:()=>800+(cause==='scroll_height'?growth:0)},
          scrollTop:{get:()=>scrollTop,set:()=>assert.fail('forced scrollTop write')},
        });
        d.querySelector('form').getBoundingClientRect=()=>({height:40+growth});
      },
      request:async (msg,send)=>{
        const reply=await send(msg);
        if(msg.kind==='return_commit'){
          growth=120;
          viewportLoss=cause==='scroll_height'?0:cause==='unexplained'?200:120;
          if(cause==='user_position')scrollTop-=30;
          if(cause==='user_wheel')f.userEvent('wheel',f.d.querySelector('.thread-scroll-container'));
          if(cause==='window_resize')f.w.innerHeight-=120;
        }
        return reply;
      },
    });
    const shouldSend=['client_height','scroll_height'].includes(cause);
    await f.runNew().run();
    assert.equal(f.calls.at(-1).outcome,shouldSend?'sent':'not_attempted',cause+': '+f.calls.at(-1).reason);
    assert.equal(f.clicks,shouldSend?1:0,cause);
    assert.deepEqual(f.geometry.map(row=>row.stage),['before_insert','after_insert','before_send',
      ...(shouldSend?[]:['before_cleanup','after_cleanup'])]);
    assert.equal(f.geometry[2].metrics.composerHeight-f.geometry[0].metrics.composerHeight,120);
    assert.equal(f.geometry[2].hidden,true);
    assert.equal(f.source().value,'');
    // One reservation per result, including after refusal and controller recreation.
    if(!shouldSend){
      growth=0;viewportLoss=0;scrollTop=400;f.w.innerHeight=768;
      await f.runNew().run();
      assert.equal(f.calls.at(-1).kind,'return_poll');
      assert.equal(f.calls.filter(row=>row.kind==='return_prepare').length,1);
    }
    assert.equal(f.calls.filter(row=>row.kind==='return_commit').length,1);
    f.w.close();
  }

  // The site leaves the draft visible but never enables Send. After manual clearing
  // and a new controller, a previously reserved result cannot fill the draft again.
  let inserts=0;
  f=browser({diagnostics:true,edit:({d,source})=>{
    d.querySelector('[data-testid="send-button"]').disabled=true;
    source().addEventListener('input',event=>{
      if(event.data===payload){inserts++; source().value+='\n';}
    });
  }});
  runner=f.runNew();
  await runner.run();
  assert.equal(f.calls.at(-1).kind,'return_fail');
  assert.equal(f.calls.at(-1).reason,'preflight_composer_text_mismatch');
  assert.equal(f.source().value,payload+'\n');
  const mismatch=f.calls.at(-1).diagnostics.events.composer_mismatch;
  assert.equal(mismatch.reason,'preflight');
  assert.equal(mismatch.expected_length,payload.length);
  assert.equal(mismatch.actual_length,payload.length+1);
  assert.equal(mismatch.first_diff_index,payload.length);
  assert.equal(mismatch.expected_code_point,null);
  assert.equal(mismatch.actual_code_point,10);
  assert.equal(mismatch.expected_sha256,offer.payload_sha256);
  assert.equal(mismatch.actual_sha256,createHash('sha256').update(payload+'\n').digest('hex'));
  f.source().value='';
  runner.stop();
  await f.runNew().run();
  assert.equal(inserts,1);
  assert.equal(f.clicks,0);
  assert.equal(f.source().value,'');
  assert.equal(f.calls.filter(m=>m.kind==='return_commit').length,0);
  f.w.close();

  f=browser({diagnostics:true,answer:'\u{1f642} Caf\u00e9',edit:({source})=>{
    source().addEventListener('input',event=>{
      if(event.data) source().value=source().value.normalize('NFD');
    });
  }});
  await f.runNew().run();
  const unicode=f.calls.at(-1).diagnostics.events.composer_mismatch;
  assert.deepEqual([unicode.expected_length,unicode.actual_length,unicode.first_diff_index,
    unicode.expected_code_point,unicode.actual_code_point],[6,7,5,233,101]);
  assert.equal(f.clicks,0);
  f.w.close();

  f=browser({diagnostics:true,request:async (msg,send)=>{
    const reply=await send(msg);
    if(msg.kind==='return_commit') f.source().value=f.source().value.replace('\n','\u00a0');
    return reply;
  }});
  await f.runNew().run();
  const refused=f.calls.at(-1);
  assert.equal(refused.outcome,'not_attempted');
  assert.equal(refused.reason,'send_composer_text_mismatch');
  assert.equal(refused.diagnostics.events.composer_mismatch.reason,'send');
  assert.equal(refused.diagnostics.events.composer_mismatch.actual_code_point,160);
  assert.equal(f.clicks,0);
  f.w.close();

  f=browser({edit:({d})=>{d.querySelector('[data-testid="send-button"]').disabled=true;}});
  await f.runNew().run();
  assert.equal(f.calls.at(-1).reason,'preflight_send_button_disabled');
  assert.equal(f.source().value,'');
  f.w.close();

  f=browser({request:async (msg,send)=>msg.kind==='return_commit'
    ?{ok:false,error:'return_bridge_busy'}:send(msg)});
  await f.runNew().run();
  assert.equal(f.calls.at(-1).reason,'permit_return_bridge_busy');
  await f.runNew().run();
  assert.equal(f.calls.filter(m=>m.kind==='return_prepare').length,1);
  assert.equal(f.clicks,0);
  f.w.close();

  for(const edit of [
    ({source})=>{source().value='existing draft';},
    ({source})=>{source().value=' ';},
    ({d})=>{d.querySelector('form').insertAdjacentHTML('beforeend','<button data-testid="stop-button">Stop</button>');},
    ({d})=>{d.querySelector('form').insertAdjacentHTML('beforeend','<div data-testid="file-pill">attachment</div>');},
    ({d})=>{d.querySelector('[data-talvt-turn-state]').setAttribute('data-talvt-turn-state','in_progress');},
    ({d})=>{d.querySelector('.thread-scroll-container').scrollTop=200;},
    ({d})=>{d.querySelector('form').setAttribute('data-chatgpt-selection-conversation-id','wrong-pin');}
  ]){
    f=browser({edit});
    const previous=f.source().value;
    await f.runNew().run();
    assert.equal(f.calls.length,0);
    assert.equal(f.source().value,previous);
    f.w.close();
  }

  // A genuine inline composer placeholder stays usable without focusing it.
  f=browser({edit:({d,w})=>{
    d.querySelector('textarea').outerHTML='<div id="prompt-textarea" contenteditable="true"><p><br></p></div>';
    Object.defineProperty(w.HTMLElement.prototype,'innerText',{get(){
      return [...this.childNodes].map(n=>n.nodeName==='BR'?'\n':n.textContent).join('');
    }});
  },onClick:({source,addTurn})=>{
    assert.equal(source().innerText,payload);addTurn('new-user',payload);
  }});
  await f.runNew().run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.at(-1).outcome,'sent');
  f.w.close();

  for(const phase of ['return_poll','return_prepare','return_commit']){
    const waiting=deferred(),release=deferred();
    f=browser({request:async (msg,send)=>{
      if(msg.kind===phase){waiting.resolve();await release.promise;}
      return send(msg);
    }});
    runner=f.runNew();
    const attempt=runner.run();
    await waiting.promise;
    f.source().value='draft typed while awaiting '+phase;
    release.resolve();await attempt;
    assert.equal(f.clicks,0);
    assert.match(f.source().value,/^draft typed/);
    if(phase==='return_commit') assert.equal(f.calls.at(-1).outcome,'not_attempted');
    else if(phase==='return_prepare') assert.equal(f.calls.at(-1).reason,'insert_draft_present');
    else assert.deepEqual(f.calls.map(m=>m.kind),['return_poll']);
    f.w.close();
  }

  for(const mutation of ['stop','document','composer','generation','button','expired']){
    const waiting=deferred(),release=deferred();
    f=browser({request:async (msg,send)=>{
      const reply=await send(msg);
      if(msg.kind==='return_commit'){waiting.resolve();await release.promise;}
      return reply;
    }});
    runner=f.runNew();
    const attempt=runner.run();
    await waiting.promise;
    if(mutation==='stop') runner.cancel();
    if(mutation==='document') f.w.history.pushState({},'', '/c/6ad9065a-8d94-83ed-82dd-f713b472d8df');
    if(mutation==='composer') f.source().replaceWith(f.source().cloneNode());
    if(mutation==='generation') f.d.querySelector('form').setAttribute('aria-busy','true');
    if(mutation==='button') f.d.querySelector('button').replaceWith(f.d.querySelector('button').cloneNode());
    if(mutation==='expired') f.clock(21);
    release.resolve();await attempt;
    assert.equal(f.clicks,0,mutation);
    if(mutation==='document') assert.equal(f.calls.at(-1).kind,'return_commit');
    else assert.equal(f.calls.at(-1).outcome,'not_attempted',mutation);
    if(mutation==='expired') assert.equal(f.calls.at(-1).reason,'send_permit_expired');
    if(['stop','generation','button','expired'].includes(mutation)) assert.equal(f.source().value,'');
    f.w.close();
  }

  for(const lost of ['return_prepare','return_commit','return_ack']){
    f=browser({request:async (msg,send)=>{
      const reply=await send(msg);
      if(msg.kind===lost) throw Error('disconnected');
      return reply;
    }});
    runner=f.runNew();await runner.run();runner.stop();
    if(lost==='return_ack') f.d.querySelector('.thread-scroll-container').insertAdjacentHTML(
      'beforeend','<div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="new-agent">done</div></div>');
    await f.runNew().run(); // Extension/content restarted against the same durable mock.
    assert.equal(f.clicks,lost==='return_ack'?1:0);
    assert.equal(f.calls.filter(m=>m.kind==='return_poll').length,2);
    assert.equal(f.calls.filter(m=>m.kind==='return_commit').length,lost==='return_prepare'?0:1);
    f.w.close();
  }
  for(const newMessage of [{id:'old-user',text:payload},{id:'new-user',text:'other text'},null]){
    f=browser({onClick:({addTurn})=>{if(newMessage) addTurn(newMessage.id,newMessage.text);}});
    await f.runNew().run();
    assert.equal(f.clicks,1);
    assert.equal(f.calls.at(-1).outcome,'uncertain');
    f.w.close();
  }
  for(const [scenario,reason,editor] of [
    ['no_turn','no_new_user_turn','expected_text'],
    ['markdown','user_turn_text_mismatch','empty'],
    ['missing_prefix','user_prefix_missing','empty'],
    ['duplicate_id','snapshot_unavailable','empty'],
    ['exact','matched','empty'],
  ]){
    const answer='header\n\n**text**\nend';
    f=browser({answer,diagnostics:true,onClick:({d,addTurn,source})=>{
      if(scenario==='no_turn') return;
      source().value='';
      if(scenario==='duplicate_id'){
        addTurn('old-user',answer);
      } else if(scenario==='markdown'){
        addTurn('new-user','');
        const strong=d.createElement('strong');strong.textContent='text';
        d.querySelector('[data-message-id="new-user"]').append('header\n\n',strong,'\nend');
      } else {
        if(scenario==='missing_prefix') d.querySelector('[data-message-id="old-user"]').remove();
        addTurn('new-user',answer);
      }
    }});
    runner=f.runNew();
    await runner.run();
    const ack=f.calls.findLast(message=>message.kind==='return_ack');
    const events=ack.diagnostics.events;
    assert.equal(ack.outcome,scenario==='exact'?'sent':'uncertain',scenario);
    assert.equal(events.receipt_observation.reason,reason,scenario);
    assert.equal(events.receipt_observation.editor_state,editor,scenario);
    if(['markdown','missing_prefix','exact'].includes(scenario)){
      assert.equal(events.receipt_user_turn.turn_id,'new-user',scenario);
      assert.ok(f.calls.some(message=>message.kind==='return_trace' &&
        message.diagnostics.events.receipt_user_turn?.turn_id==='new-user'),scenario);
    } else assert.equal(events.receipt_user_turn,undefined,scenario);
    if(['markdown','missing_prefix'].includes(scenario)){
      assert.equal(events.receipt_rejection.reason,reason,scenario);
      assert.equal(events.receipt_rejection.turn_id,'new-user',scenario);
    }
    if(scenario==='duplicate_id') assert.equal(events.receipt_observation.snapshot_reason,'message_id_duplicate');
    await runner.run();
    assert.equal(f.clicks,1,scenario);
    f.w.close();
  }
  f=browser({onClick:({source,addTurn})=>{
    source().value='';addTurn('new-user',payload);
    runner.cancel(); // STOP arrived after the irreversible click.
  }});
  runner=f.runNew();
  await runner.run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.at(-1).outcome,'uncertain');
  await runner.run();
  assert.equal(f.clicks,1);
  f.w.close();

  // Late DOM user-turn inside Bridge receipt budget still proves sent (no second Send).
  f=browser({appearAt:1100,receiptBeforeMs:200,onClick:({source})=>{source().value='';}});
  await f.runNew().run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.at(-1).outcome,'sent');
  assert.equal(f.calls.at(-1).turn_id,'late-user');
  f.w.close();

  // Past receipt budget → uncertain; matching turn that appears later must not re-click.
  f=browser({appearAt:1300,receiptBeforeMs:25,onClick:({source})=>{source().value='';}});
  runner=f.runNew();
  await runner.run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.at(-1).outcome,'uncertain');
  await runner.run();
  assert.equal(f.clicks,1);
  f.w.close();
}

function worker(){
  const listeners={},calls=[],sent=[];
  const data={selected:{tabId:1,pin},session:{tabId:1,pin,documentId:scope.document_id,
    bindingId:scope.binding_id,lease:'lease-one'}}, local={watch:{pin,enabled:true}};
  const storage=values=>({get:async key=>typeof key==='string'?{[key]:values[key]}:{...values},
    set:async patch=>Object.assign(values,patch),clear:async()=>{for(const k of Object.keys(values)) delete values[k];}});
  let native=async message=>({ok:true,pin:message.chat_id});
  const chrome={
    runtime:{id:'extension',getURL:p=>'chrome-extension://extension/'+p,
      onMessage:{addListener:f=>listeners.message=f},onStartup:{addListener:f=>listeners.startup=f},
      sendNativeMessage:async(_host,msg)=>{calls.push(msg);return native(msg);}},
    permissions:{contains:async()=>true},storage:{session:storage(data),local:storage(local)},
    scripting:{executeScript:async()=>{}},
    tabs:{query:async()=>[{id:1,url,status:'complete'}],get:async()=>({url,status:'complete'}),
      update:()=>assert.fail('Return must not activate or navigate a tab'),
      sendMessage:async (...args)=>{sent.push(args);return {ok:true};},
      onUpdated:{addListener:f=>listeners.update=f},onRemoved:{addListener:f=>listeners.remove=f}},
    windows:{update:()=>assert.fail('Return must not foreground Chrome')},
    debugger:{attach:()=>assert.fail('Return must not attach a debugger')},
    alarms:{create:()=>{},onAlarm:{addListener:f=>listeners.alarm=f}}
  };
  const start=()=>{
    const context=vm.createContext({chrome,URL,console});
    context.importScripts=name=>vm.runInContext(script(name),context);
    vm.runInContext(script('worker.js'),context);
  };
  const sender={id:chrome.runtime.id,tab:{id:1},frameId:0,documentId:scope.document_id,
    documentLifecycle:'active',url};
  const popup={id:chrome.runtime.id,url:chrome.runtime.getURL('popup.html')};
  const send=(msg,from=sender)=>new Promise(resolve=>listeners.message(msg,from,resolve));
  start();
  return {start,listeners,data,calls,sent,sender,popup,send,setNative:fn=>{native=fn;}};
}

async function connectedDocumentTest(){
  const bridge=worker(), page=browser(), received=deferred();
  let committed=false;
  bridge.setNative(async msg=>{
    if(msg.kind==='hello') return {ok:true,lease:'lease-one',binding_id:scope.binding_id};
    if(msg.kind==='return_poll') return {ok:true,diagnostics_v1:true,offer:committed?null:offer};
    if(msg.kind==='return_prepare') return {ok:true,prepared:true,item_id:offer.item_id,record_insert_time:true};
    if(msg.kind==='return_commit'){
      committed=true;
      return {ok:true,committed:true,item_id:offer.item_id,send_before_ms:Date.now()+1000};
    }
    if(msg.kind==='return_ack'){
      received.resolve(msg);
      return {ok:true,recorded:true};
    }
    return {ok:true};
  });
  page.w.chrome={runtime:{id:'extension',sendMessage:msg=>bridge.send(msg),
    onMessage:{addListener:()=>{}}}};
  page.w.eval(script('content.js'));
  let timeout;
  try {
    const receipt=await Promise.race([received.promise,new Promise((_,reject)=>{
      timeout=setTimeout(()=>reject(Error('document did not acknowledge result')),3500);
    })]);
    assert.equal(receipt.document_id,scope.document_id);
    assert.equal(receipt.binding_id,scope.binding_id);
    assert.equal(receipt.turn_id,'new-user');
    assert.equal(receipt.outcome,'sent');
    const expectedBuild=createHash('sha256').update([
      page.w.BridgeHandoff.buildSource(),page.w.BridgeHandoffReturn.buildSource(),
      script('content.js').trim().slice(1,-4),
    ].join('\0')).digest('hex');
    assert.equal(receipt.diagnostics.build,expectedBuild);
    assert.ok(Number.isSafeInteger(bridge.calls.find(msg=>msg.kind==='return_commit').insert_at_ms));
    assert.equal(page.clicks,1);
    assert.equal(bridge.calls.filter(m=>m.kind==='candidate').length,0);
  } finally {
    clearTimeout(timeout);
    page.w.bridgeHandoffStop?.();
    page.w.close();
  }
}

async function workerTests(){
  let w=worker();
  const request={kind:'return_poll',scope,insert_guard:true};
  for(const sender of [{...w.sender,frameId:1},{...w.sender,documentId:'other'},
    {...w.sender,documentLifecycle:'cached'},{...w.sender,url:'https://example.com/'}]){
    assert.equal((await w.send(request,sender)).ok,false);
  }
  assert.equal((await w.send({...request,scope:{...scope,binding_id:'old'}})).ok,false);
  assert.equal(w.calls.length,0);
  w.setNative(async()=>({ok:true,offer}));
  const response=await w.send(request);
  assert.equal(response.offer.payload,payload);
  assert.equal(response.scope.document_id,scope.document_id);
  assert.deepEqual(JSON.parse(JSON.stringify(w.calls.at(-1))),{
    kind:'return_poll',chat_id:pin,document_id:scope.document_id,lease:'lease-one',insert_guard:true});
  await w.listeners.alarm({name:'bridge-resume'});
  const [tab,notice,options]=w.sent.at(-1);
  assert.equal(tab,1);
  assert.equal(notice.kind,'return_tick');
  assert.equal(options.documentId,scope.document_id);
  assert.equal(options.frameId,0);
  w.start();
  assert.equal((await w.send(request)).offer.item_id,offer.item_id);
  w.setNative(async()=>({ok:true,offer:{...offer,binding_id:'old'}}));
  assert.equal((await w.send(request)).ok,false);
  w.setNative(async()=>{throw Error('native host disconnected');});
  assert.equal((await w.send(request)).error,'return_connection_lost');

  for(const action of ['stop','rebind','document']){
    w=worker();
    const waiting=deferred(),release=deferred();
    w.setNative(async message=>{
      if(message.kind!=='return_commit') return {ok:true,pin};
      waiting.resolve();await release.promise;
      return {ok:true,committed:true,item_id:offer.item_id,send_before_ms:Date.now()+1000};
    });
    const pending=w.send({kind:'return_commit',scope,item_id:offer.item_id,grant:offer.grant,
      payload_sha256:offer.payload_sha256});
    await waiting.promise;
    assert.equal(w.calls.at(-1).binding_id,scope.binding_id);
    assert.equal(w.calls.at(-1).document_id,scope.document_id);
    if(action==='document') await w.listeners.update(1,{status:'loading'});
    else assert.equal((await w.send({kind:action},w.popup)).ok,true);
    release.resolve();
    assert.equal((await pending).ok,false,action);
    assert.equal((await w.send(request)).ok,false);
  }
}

(async()=>{
  await domTests();
  await workerTests();
  await connectedDocumentTest();
  console.log('Extension return DOM, document binding, STOP/rebind and recovery: PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});
