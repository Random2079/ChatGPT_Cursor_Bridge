const assert=require('node:assert/strict');
const {createHash,webcrypto}=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {JSDOM}=require('../../desktop_ui/node_modules/jsdom');
const extensionDir=process.argv[2] ? path.resolve(process.argv[2]) : path.join(__dirname,'extension');
const script=name=>fs.readFileSync(path.join(extensionDir,name),'utf8');
const pin='0000c003-0000-4000-8000-00000000c003';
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
async function until(predicate, timeout=1800){
  const end=Date.now()+timeout;
  while(!predicate() && Date.now()<end) await new Promise(resolve=>setTimeout(resolve,10));
  assert.ok(predicate(),'fixture did not reach expected state');
}
const turns='<div class="thread-scroll-container">'+
  '<div data-message-author-role="user" data-message-id="old-user">question</div>'+
  '<div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="old-agent">answer</div></div>'+
'</div>';
const composer='<form data-testid="composer"><textarea id="prompt-textarea"></textarea>'+
  '<button data-testid="send-button" type="button">Send</button></form>';

function ambiguousTurn(d,id,role='assistant'){
  const turn=d.createElement('div');
  turn.setAttribute('data-talvt-turn-state','complete');
  const content=role==='user'?'data-user-message-bubble':'data-markdown-copy-content';
  turn.innerHTML=`<div data-conversation-role="${role}" data-message-id="${id}"></div>`+
    `<div ${content}>one</div><div ${content}>two</div>`;
  return turn;
}

function setModel(editor,text){
  editor.classList.add('ProseMirror');
  editor.pmViewDesc={dom:editor,node:{type:{name:'doc'},forEach:visit=>
    text.split('\n').forEach(line=>visit({isTextblock:true,forEach:read=>read({isText:true,text:line})}))}};
}

function browser({edit=()=>{},onClick,onAdvance,request,receiptBeforeMs=80,appearAt=null,answer=payload,diagnostics=false,
                  pageUrl=url}={}){
  const dom=new JSDOM('<main>'+turns+'</main>'+composer,{url:pageUrl,runScripts:'outside-only'});
  const w=dom.window,d=w.document, calls=[], geometry=[], listeners=new Map();
  const message={...offer,payload:answer,payload_sha256:createHash('sha256').update(answer).digest('hex')};
  w.HTMLElement.prototype.getClientRects=()=>[{}];
  Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
  Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
  Object.defineProperty(d,'readyState',{value:'complete'});
  Object.defineProperty(d,'hidden',{value:true,configurable:true});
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
  w.eval(script('core.js'));w.eval(script('return_model.js'));w.eval(script('return_dom.js'));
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
    onAdvance?.(fixture);
    if(appearAt!=null && !appeared && start<appearAt && clock>=appearAt){
      appeared=true; addTurn('late-user',answer); source().value='';
    }
  };
  const runNew=()=>w.BridgeHandoffReturn.create(scope,{
    request:msg=>{calls.push(msg);return request?request(msg,send):send(msg);},
    now:()=>clock,sleep:advance,build:()=>'a'.repeat(64),limits:{readyMs:15,ackMs:25,ackMarginMs:5,stepMs:5}
  });
  const fixture={w,d,calls,geometry,source,addTurn,runNew,get clicks(){return clicks;},clock:ms=>{clock+=ms;},
    userEvent:(type,target,key)=>listeners.get(type)?.({type,target,key,isTrusted:true})};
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

  f=browser({diagnostics:true,edit:({d})=>{
    const thread=d.querySelector('.thread-scroll-container');
    thread.prepend(ambiguousTurn(d,'old-user-ambiguous','user'));
    thread.append(ambiguousTurn(d,'old-assistant-ambiguous'));
  }});
  await f.runNew().run();
  assert.equal(f.clicks,1);
  const poll=f.calls.find(m=>m.kind==='return_poll');
  assert.equal(poll.diagnostics.events.turn_isolation.turn_id,'old-assistant-ambiguous');
  assert.equal(poll.diagnostics.events.turn_isolation.reason,'message_content_ambiguous');
  assert.equal(f.calls.find(m=>m.kind==='return_ack').outcome,'sent');
  f.w.close();

  f=browser({diagnostics:true,onClick:({d,source})=>{
    d.querySelector('.thread-scroll-container').append(ambiguousTurn(d,'unproven-receipt','user'));
    source().value='';
  }});
  await f.runNew().run();
  const rejected=f.calls.find(m=>m.kind==='return_ack');
  assert.equal(f.clicks,1);
  assert.equal(rejected.outcome,'uncertain');
  assert.equal(rejected.diagnostics.events.receipt_rejection.turn_id,'unproven-receipt');
  assert.equal(rejected.diagnostics.events.receipt_rejection.snapshot_reason,'message_content_ambiguous');
  f.w.close();

  f=browser({diagnostics:true,edit:({d})=>{
    const old=d.querySelector('[data-message-id="old-user"]');
    old.replaceWith(ambiguousTurn(d,'old-user','user'));
  }});
  await f.runNew().run();
  const noAnchor=f.calls.find(m=>m.kind==='return_ack');
  assert.equal(f.clicks,1);
  assert.equal(noAnchor.outcome,'uncertain');
  assert.equal(noAnchor.diagnostics.events.receipt_rejection.reason,'user_prefix_content_unproven');
  f.w.close();

  const taskId='61b8707c-37bc-451d-a2bd-dfb5508bfc88';
  const header='<<<BRIDGE_RESULT>>>\nproject_id: Bridge\nchat_id: codex-Codex\n'+
    'task_id: '+taskId+'\nalias: Codex\n---\n';
  const footer='\n<<<END_BRIDGE_RESULT>>>';
  const report=header+'Read [the report](https://example.test/)'+footer;
  for(const manual of [report,header+'Read the report'+footer]){
    f=browser({answer:report,diagnostics:true,edit:({d,addTurn})=>{
      addTurn('manual-user',manual);
      d.querySelector('.thread-scroll-container').append(d.querySelector('[data-message-id="old-agent"]').parentElement);
    }});
    await f.runNew().run();
    await f.runNew().run();
    assert.equal(f.clicks,0);
    assert.equal(f.source().value,'');
    assert.deepEqual(f.calls.filter(m=>m.kind!=='return_trace').map(m=>m.kind),
      ['return_poll','return_prepare','return_fail','return_poll']);
    const held=f.calls.find(m=>m.kind==='return_fail');
    assert.equal(held.reason,'manual_delivery_unconfirmed');
    assert.equal(held.diagnostics.events.manual_candidate.turn_id,'manual-user');
    f.w.close();
  }
  f=browser({answer:report,edit:({d,addTurn})=>{
    addTurn('quoted-user','Example of a result\n'+report);
    const assistant=d.querySelector('[data-message-id="old-agent"]');
    assistant.textContent=report;
    d.querySelector('.thread-scroll-container').append(assistant.parentElement);
  }});
  await f.runNew().run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.find(m=>m.kind==='return_ack').turn_id,'new-user');
  f.w.close();

  f=browser({answer:report,diagnostics:true,request:(msg,send)=>{
    if(msg.kind==='return_commit') f.addTurn('manual-during-permit',report);
    return send(msg);
  }});
  await f.runNew().run();
  const raced=f.calls.find(m=>m.kind==='return_ack');
  assert.equal(f.clicks,0);
  assert.equal(f.source().value,'');
  assert.equal(raced.outcome,'not_attempted');
  assert.equal(raced.reason,'send_manual_delivery_unconfirmed');
  assert.equal(raced.diagnostics.events.manual_candidate.turn_id,'manual-during-permit');
  f.w.close();
  for(const [posted,outcome] of [
    [header+'Read the report'+footer,'sent'],
    [header.replace('\n---\n','\n\n')+'Read the report'+footer,'sent'],
    ['question about task_id: '+taskId,'uncertain'],
    [header.replace(taskId,taskId.replace('61b8707c','61b8707d'))+'Read the report'+footer,'uncertain'],
    [header+'Read the report','uncertain'],
    ['Quoted example\n'+header+'Read the report'+footer,'uncertain'],
  ]){
    f=browser({answer:report,diagnostics:true,onClick:({addTurn,source})=>{
      addTurn('posted-report',posted);source().value='';
    }});
    runner=f.runNew(); await runner.run();
    const ack=f.calls.find(message=>message.kind==='return_ack');
    assert.equal(ack.outcome,outcome,posted);
    if(outcome==='sent'){
      assert.equal(ack.turn_id,'posted-report');
      assert.equal(ack.diagnostics.events.receipt_observation.reason,'matched_task_id');
      assert.equal(ack.diagnostics.events.receipt_mismatch.reason,'matched_task_id');
      assert.ok(ack.diagnostics.events.receipt_mismatch.dom_region.some(node=>node.kind==='text'));
    } else if(posted.startsWith(header)){
      assert.equal(ack.diagnostics.events.receipt_mismatch.reason,'user_turn_text_mismatch');
    } else assert.equal(ack.diagnostics.events.receipt_mismatch,undefined,posted);
    await runner.run();
    assert.equal(f.clicks,1);
    f.w.close();
  }

  let prepares=0;
  f=browser({request:async (message,send)=>{
    if(message.kind==='return_prepare' && ++prepares===1){
      f.source().value='manual draft'; f.userEvent('input',f.source());
      return {ok:true,scope,prepared:true,item_id:offer.item_id};
    }
    if(message.kind==='return_fail') return {ok:true,recorded:true,deferred:true};
    return send(message);
  }});
  runner=f.runNew();
  await runner.run();
  assert.equal(f.clicks,0);
  assert.equal(f.source().value,'manual draft');
  await runner.run();
  assert.equal(prepares,1);
  f.source().value='';
  await runner.run();
  assert.equal(prepares,2);
  assert.equal(f.clicks,1);
  f.w.close();

  for(const [condition,reason] of [['typing','preflight_user_edit_or_composition'],
                                    ['generation','preflight_streaming']]){
    let reservations=0;
    f=browser({edit:({d,source,userEvent})=>{
      source().addEventListener('input',event=>{
        if(!event.data || reservations!==1) return;
        if(condition==='typing'){
          source().value='manual draft';
          userEvent('input',source());
        } else d.querySelector('[data-talvt-turn-state]').dataset.isStreaming='true';
      });
    },request:async (message,send)=>{
      if(message.kind==='return_prepare' && ++reservations===1)
        return {ok:true,scope,prepared:true,item_id:offer.item_id,record_insert_time:true};
      if(message.kind==='return_fail'){
        assert.equal(message.reason,reason);
        assert.ok(message.insert_at_ms);
        assert.equal(f.source().value,condition==='typing'?'manual draft':'');
        return {ok:true,recorded:true,deferred:true};
      }
      return send(message);
    }});
    runner=f.runNew(); await runner.run();
    assert.equal(f.calls.at(-1).kind,'return_fail');
    assert.equal(f.calls.some(m=>m.kind==='return_commit'),false);
    await runner.run();
    assert.equal(reservations,1);
    assert.equal(f.clicks,0);
    f.source().value='';
    delete f.d.querySelector('[data-talvt-turn-state]').dataset.isStreaming;
    await runner.run();
    assert.equal(f.clicks,1);
    f.w.close();
  }

  // Text mismatch after insert must defer, keep any non-payload draft, then resume.
  {
    let reservations=0, deferredFail=false;
    f=browser({edit:({source})=>{
      source().addEventListener('input',event=>{
        if(!event.data || reservations!==1) return;
        source().value=payload+'\nuser note';
      });
    },request:async (message,send)=>{
      if(message.kind==='return_prepare' && ++reservations===1)
        return {ok:true,scope,prepared:true,item_id:offer.item_id,record_insert_time:true};
      if(message.kind==='return_fail'){
        assert.equal(message.reason,'preflight_composer_text_mismatch');
        assert.ok(message.insert_at_ms);
        deferredFail=true;
        return {ok:true,recorded:true,deferred:true};
      }
      return send(message);
    }});
    runner=f.runNew();
    await runner.run();
    assert.equal(deferredFail,true);
    assert.equal(f.clicks,0);
    assert.equal(f.source().value,payload+'\nuser note');
    assert.equal(f.calls.some(m=>m.kind==='return_commit'),false);
    await runner.run();
    assert.equal(reservations,1);
    assert.equal(f.source().value,payload+'\nuser note');
    f.source().value='';
    await runner.run();
    assert.equal(f.clicks,1);
    assert.equal(reservations,2);
    f.w.close();
  }

  // Foreground reflow adds both the composer height and unrelated trailing layout.
  for(const variant of ['same-last-turn', 'last-turn-moved', 'user-scroll', 'edited']){
    let foreground=false;
    f=browser({diagnostics:true,edit:({d})=>{
      const view=d.querySelector('.thread-scroll-container');
      const last=d.querySelector('[data-message-id="old-agent"]');
      view.getBoundingClientRect=()=>({top:0,bottom:400,width:800});
      last.getBoundingClientRect=()=>({top:200,bottom:foreground&&variant==='last-turn-moved'?501:380,width:790});
      d.querySelector('form').getBoundingClientRect=()=>({height:foreground?257:52});
      Object.defineProperty(view,'scrollHeight',{get:()=>400+(foreground?411:0)});
    },request:async (msg,send)=>{
      if(msg.kind==='return_commit'){
        foreground=true;
        Object.defineProperty(f.d,'hidden',{value:false});
        if(variant==='user-scroll') f.userEvent('wheel',f.d.querySelector('.thread-scroll-container'));
        if(variant==='edited') {f.source().value='manual draft';f.userEvent('input',f.source());}
      }
      return send(msg);
    }});
    await f.runNew().run();
    assert.equal(f.clicks,variant==='edited'?0:1,variant);
    if(variant==='edited') assert.equal(f.source().value,'manual draft');
    f.w.close();
  }

  f=browser({diagnostics:true});
  runner=f.runNew(); f.source().value='manual draft';
  await runner.run();
  assert.equal(f.calls.length,0);
  f.source().value=''; f.clock(100);
  await runner.run();
  assert.equal(f.calls.find(m=>m.kind==='return_poll').diagnostics.events.wait_dom.reason,'draft_or_composition');
  assert.equal(f.clicks,1);
  f.w.close();

  for(const hidden of [false,true]){
    f=browser();
    Object.defineProperty(f.d,'hidden',{value:hidden});
    f.source().value='manual draft';
    runner=f.runNew();
    const hint={trigger:'native',item_id:offer.item_id,queued_at_ms:900,received_at_ms:990};
    await runner.run(hint);
    assert.equal(f.clicks,0);
    assert.equal(f.source().value,'manual draft');
    assert.ok(f.calls.some(m=>m.kind==='return_probe' && m.probe.reason==='draft_or_composition'));
    f.source().value='';
    f.userEvent('input',f.source());
    await until(()=>f.clicks===1);
    assert.equal(f.clicks,1);
    await runner.run(hint);
    assert.equal(f.clicks,1);
    f.w.close();
  }

  let polls=0;
  f=browser({request:async (msg,send)=>{
    if(msg.kind==='return_poll' && ++polls===1) return {ok:false,error:'return_bridge_busy'};
    return send(msg);
  }});
  runner=f.runNew();
  await runner.run({trigger:'native',item_id:offer.item_id});
  assert.equal(f.clicks,0);
  await until(()=>f.clicks===1);
  assert.equal(polls,2);
  assert.ok(f.calls.some(m=>m.kind==='return_probe' && m.probe.reason==='return_bridge_busy'));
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

  const modelAnswer='<<<BRIDGE_RESULT>>>\nproject_id: Bridge\nchat_id: test\n' +
    'task_id: 41690b59-f696-4578-897d-aa6a8e778d8c\nalias: Codex\n---\n' +
    '  BRIDGE_MODEL\n\n[link](https://example.test/a?x=1&y=2) and https://example.test/b' +
    '\n\n```js\n  const a = 1;\n\treturn a;  \n```\n\n<<<END_BRIDGE_RESULT>>>';
  for(const mode of ['layout','changed_url','real_lf','missing_model','unknown_node','trusted_edit','changed_after_commit']){
    const withLayout=modelAnswer.replaceAll('https://','\nhttps://');
    f=browser({answer:modelAnswer,diagnostics:true,request:async (message,send)=>{
      const reply=await send(message);
      if(mode==='changed_after_commit' && message.kind==='return_commit') setModel(f.source(),modelAnswer+'\n');
      return reply;
    },edit:fixture=>{
      const {d}=fixture;
      const editor=d.createElement('div');
      editor.id='prompt-textarea';
      editor.setAttribute('contenteditable','true');
      fixture.source().replaceWith(editor);
      if(mode!=='missing_model') setModel(editor,'');
      Object.defineProperty(editor,'innerText',{get:()=>editor.textContent?withLayout:''});
      editor.addEventListener('input',event=>{
        let model=event.data;
        if(mode==='changed_url') model=model.replace('example.test/a','other.test/a');
        if(mode==='real_lf') model=model.replace('](https://','](\nhttps://');
        setModel(editor,model);
        if(mode==='unknown_node') editor.pmViewDesc.node.forEach=visit=>visit({isTextblock:false});
        if(mode==='trusted_edit') fixture.userEvent('beforeinput',editor);
      });
    },onClick:fixture=>{
      fixture.addTurn('url-result',modelAnswer);
      fixture.source().replaceChildren();
      setModel(fixture.source(),'');
    }});
    await f.runNew().run();
    if(mode==='missing_model'){
      assert.deepEqual(f.calls,[]);
      assert.equal(f.clicks,0);
      assert.equal(f.source().textContent,'');
    } else if(mode==='layout'){
      assert.equal(f.clicks,1);
      assert.equal(f.calls.at(-1).outcome,'sent');
      assert.equal(f.calls.at(-1).diagnostics.events.composer_layout_difference.reason,'composer_model_matches');
    } else {
      assert.equal(f.clicks,0,mode);
      assert.equal(f.calls.at(-1).reason,mode==='trusted_edit'?'preflight_user_edit_or_composition':
        mode==='unknown_node'?'preflight_editor_model_unavailable':
        mode==='changed_after_commit'?'send_composer_text_mismatch':'preflight_composer_text_mismatch');
    }
    await f.runNew().run();
    assert.equal(f.calls.filter(message=>message.kind==='return_prepare').length,mode==='missing_model'?0:1);
    f.w.close();
  }

  for(const cause of ['client_height','scroll_height','user_position','user_wheel','unexplained','window_resize',
                      'auto_scroll','composer_click','history_window_changed']){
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
          if(cause==='auto_scroll'){
            scrollTop+=119;
            f.userEvent('scroll',f.d.querySelector('.thread-scroll-container'));
            // Browsers can report navigation keys even when the editor was untouched.
            f.userEvent('keydown',f.source(),'Home');
          }
          if(cause==='composer_click') f.userEvent('pointerdown',f.source());
          if(cause==='history_window_changed'){
            const old=f.d.querySelector('[data-message-id="old-user"]');
            old.dataset.messageId='visible-user-after-scroll';
          }
        }
        return reply;
      },
    });
    await f.runNew().run();
    assert.equal(f.calls.at(-1).outcome,'sent',cause+': '+f.calls.at(-1).reason);
    assert.equal(f.clicks,1,cause);
    assert.deepEqual(f.geometry.map(row=>row.stage),['before_insert','after_insert','before_send']);
    assert.equal(f.geometry[2].metrics.composerHeight-f.geometry[0].metrics.composerHeight,120);
    assert.equal(f.geometry[2].hidden,true);
    assert.equal(f.source().value,'');
    await f.runNew().run();
    assert.equal(f.calls.filter(row=>row.kind==='return_prepare').length,1);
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
  assert.deepEqual(Array.from(mismatch.added),[10]);
  assert.equal(mismatch.dom_region[0].kind,'textarea');
  f.source().value='';
  runner.stop();
  await f.runNew().run();
  assert.equal(inserts,1);
  assert.equal(f.clicks,0);
  assert.equal(f.source().value,'');
  assert.equal(f.calls.filter(m=>m.kind==='return_commit').length,0);
  f.w.close();

  f=browser({edit:({d})=>{
    const view=d.querySelector('.thread-scroll-container');
    view.scrollTop=200;
    Object.defineProperty(d,'activeElement',{get:()=>d.querySelector('textarea')});
    d.hasFocus=()=>true;
  }});
  f.userEvent('pointerdown',f.source());
  await f.runNew().run();
  assert.equal(f.clicks,1);
  assert.equal(f.calls.at(-1).outcome,'sent');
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
  assert.deepEqual(Array.from(unicode.removed),[233]);
  assert.deepEqual(Array.from(unicode.added),[101,769]);
  assert.equal(f.clicks,0);
  f.w.close();

  let rebuilt=false;
  f=browser({diagnostics:true,
    edit:({d,source})=>{
      Object.defineProperty(d,'activeElement',{get:()=>rebuilt?source():d.body});
      d.hasFocus=()=>rebuilt;
    },
    onAdvance:({d,source})=>{
      if(rebuilt) return;
      rebuilt=true;
      source().value=payload+'\n';
      const history=d.createElement('div');
      history.dataset.messageAuthorRole='user';
      history.dataset.messageId='history-loaded';
      history.textContent='PRIVATE_HISTORY_FIXTURE';
      d.querySelector('.thread-scroll-container').prepend(history);
    },
  });
  await f.runNew().run();
  const refusal=f.calls.findLast(message=>message.kind==='return_fail');
  const timeline=refusal.diagnostics.events;
  assert.equal(refusal.reason,'preflight_composer_text_mismatch');
  assert.equal(timeline.payload.text_sha256,offer.payload_sha256);
  assert.equal(timeline.preflight_first.attempt_started_ms,timeline.payload.at_ms);
  assert.equal(timeline.insert_view_before.composer_focused,false);
  assert.equal(timeline.insert_view_after.text_length,payload.length);
  assert.equal(timeline.preflight_first.document_focused,true);
  assert.equal(timeline.preflight_first.composer_focused,true);
  assert.equal(timeline.preflight_first.thread_mutations,1);
  assert.equal(timeline.preflight_first.turn_count,3);
  assert.equal(timeline.preflight_first.draft_changes,1);
  assert.equal(timeline.preflight_first.text_length,payload.length+1);
  assert.equal(timeline.preflight_first.text_sha256,createHash('sha256').update(payload+'\n').digest('hex'));
  assert.equal(timeline.failure.reason,'preflight_composer_text_mismatch');
  assert.ok(!JSON.stringify(timeline).includes('PRIVATE_HISTORY_FIXTURE'));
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

  // Missing Send control after insert must defer, clear our draft, then resume.
  {
    let reservations=0, deferredFail=false, hideSend=false;
    f=browser({edit:({source,d})=>{
      source().addEventListener('input',event=>{
        if(!event.data || reservations!==1 || !hideSend) return;
        const button=d.querySelector('[data-testid="send-button"]');
        if(button) button.removeAttribute('data-testid');
      });
    },request:async (message,send)=>{
      if(message.kind==='return_prepare' && ++reservations===1){
        hideSend=true;
        return {ok:true,scope,prepared:true,item_id:offer.item_id,record_insert_time:true};
      }
      if(message.kind==='return_fail'){
        assert.equal(message.reason,'preflight_send_button_missing');
        deferredFail=true;
        return {ok:true,recorded:true,deferred:true};
      }
      return send(message);
    }});
    runner=f.runNew();
    await runner.run();
    assert.equal(deferredFail,true);
    assert.equal(f.clicks,0);
    assert.equal(f.source().value,'');
    assert.equal(f.calls.some(m=>m.kind==='return_commit'),false);
    assert.equal(reservations,1);
    hideSend=false;
    const buried=f.d.querySelector('form button[type="button"]');
    if(buried && !buried.getAttribute('data-testid')) buried.setAttribute('data-testid','send-button');
    await runner.run();
    assert.equal(f.clicks,1);
    assert.equal(reservations,2);
    f.w.close();
  }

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
    const editor=d.querySelector('#prompt-textarea');
    setModel(editor,'');
    editor.addEventListener('input',event=>setModel(editor,event.data));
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
    if(mutation==='document') f.w.history.pushState({},'', '/c/0000c001-0000-4000-8000-00000000c001');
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

  f=browser({diagnostics:true,request:async (msg,send)=>{
    const reply=await send(msg);
    if(msg.kind!=='return_commit') return reply;
    const issued=reply.send_before_ms-20; // Replace only the test fixture's short window.
    f.clock(3397);
    return {...reply,send_before_ms:issued+2000,commit_trace_ms:{
      commit_durable:issued+37,commit_http_ready:issued+40,native_http_received:issued+45,
      native_frame_ready:issued+48,worker_native_received:issued+52,worker_reply_ready:issued+3396,
      other_field:'not part of the trace',
    }};
  }});
  runner=f.runNew(); await runner.run();
  const lateAck=f.calls.find(message=>message.kind==='return_ack');
  assert.equal(f.clicks,0);
  assert.equal(lateAck.outcome,'not_attempted');
  assert.equal(lateAck.reason,'send_permit_expired');
  const permitMarks=lateAck.diagnostics.events;
  assert.equal(permitMarks.permit_reply.at_ms-permitMarks.permit_request.at_ms,3397);
  assert.equal(permitMarks.worker_reply_ready.at_ms-permitMarks.worker_native_received.at_ms,3344);
  assert.equal(permitMarks.other_field,undefined);
  await runner.run();
  assert.equal(f.calls.filter(message=>message.kind==='return_commit').length,1);
  assert.equal(f.clicks,0);
  f.w.close();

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
  for(const prefixChange of ['text','id']){
    let firstObserved=false;
    f=browser({diagnostics:true,onClick:({source,addTurn})=>{
      source().value='';
      addTurn('first-new-user','first rendering with different text');
    },request:async (message,send)=>{
      if(!firstObserved && message.kind==='return_trace' &&
         message.diagnostics.events.receipt_user_turn?.turn_id==='first-new-user'){
        firstObserved=true;
        f.d.querySelector('[data-message-id="first-new-user"]').remove();
        const old=f.d.querySelector('[data-message-id="old-user"]');
        if(prefixChange==='text') old.textContent='rerendered question';
        else old.dataset.messageId='replacement-user';
        f.userEvent('input',f.source());
        f.addTurn('late-new-user',payload);
      }
      return send(message);
    }});
    runner=f.runNew();
    await runner.run();
    const ack=f.calls.findLast(message=>message.kind==='return_ack');
    const events=ack.diagnostics.events;
    assert.equal(ack.outcome,'uncertain');
    assert.equal(events.receipt_user_turn.turn_id,'first-new-user');
    assert.equal(events.receipt_user_turn.editor_state,'empty');
    assert.equal(events.receipt_user_turn.reason,'user_turn_text_mismatch');
    assert.equal(events.receipt_rejection.turn_id,'late-new-user');
    assert.equal(events.receipt_rejection.reason,'user_prefix_changed');
    assert.equal(events.receipt_rejection.snapshot_reason,'user_prefix_'+prefixChange+'_changed');
    await runner.run();
    assert.equal(f.clicks,1);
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
// B-DIAG.3 C+A: the user's own send gates Bridge delivery.
async function deliveryGateTests(){
  const sendButton=f=>f.d.querySelector('[data-testid="send-button"]');
  const addUserTurn=(f,id,text)=>{const n=f.d.createElement('div');
    n.setAttribute('data-message-author-role','user');n.setAttribute('data-message-id',id);
    n.textContent=text;f.d.querySelector('.thread-scroll-container').append(n);};
  const addAssistantTurn=(f,id,text)=>{const box=f.d.createElement('div');
    box.setAttribute('data-talvt-turn-state','complete');
    const inner=f.d.createElement('div');
    inner.setAttribute('data-message-author-role','assistant');
    inner.setAttribute('data-message-id',id);inner.textContent=text;
    box.append(inner);f.d.querySelector('.thread-scroll-container').append(box);};

  // 1. Обычная доставка без активности пользователя: скорость сохранена.
  let f=browser();
  let started=Date.now();
  await f.runNew().run();
  assert.equal(f.clicks,1,'idle path must still deliver');
  assert.equal(f.calls.at(-1).outcome,'sent');
  assert.ok(Date.now()-started<5000,'idle path must not wait for a timer');
  f.w.close();

  // 2. Пользователь отправил сообщение во время работы агента:
  //    гейт взведён, Bridge не вставляет и не жмёт Send.
  //    ChatGPT очищает composer сразу после Send, но turn ещё не отрисован.
  f=browser({diagnostics:true});
  const runner=f.runNew();
  f.source().value='user question';
  f.userEvent('click',sendButton(f));
  f.source().value='';   // ChatGPT cleared the composer, turn not rendered yet
  const gateHint={trigger:'native',item_id:offer.item_id,queued_at_ms:900,received_at_ms:990};
  await runner.run(gateHint);
  assert.equal(f.clicks,0,'must not Send while the user turn is unproven');
  // The gate holds the item in the queue: it reports a wait, not a terminal refusal.
  const held=f.calls.filter(m=>m.kind==='return_probe')
    .map(m=>m.probe?.reason).filter(Boolean);
  assert.ok(held.some(r=>['user_turn_pending','user_generation_pending'].includes(r)),
    'queue must report the gate wait, got: '+JSON.stringify(held));
  assert.ok(!f.calls.some(m=>m.kind==='return_prepare'),
    'no reservation while the dialog is busy');
  f.w.close();

  // 3. Задержка появления user turn в DOM: пока turn нет — не отправляем.
  f=browser();
  const delayed=f.runNew();
  f.source().value='delayed question';
  f.userEvent('click',sendButton(f));
  f.source().value='';   // composer cleared by ChatGPT
  const delayedHint={trigger:'native',item_id:offer.item_id,queued_at_ms:900,received_at_ms:990};
  await delayed.run(delayedHint);
  assert.equal(f.clicks,0,'missing user turn must block');
  assert.equal(f.calls.findLast(m=>m.kind==='return_probe').probe.reason,'user_turn_pending');

  // 4. Длительная генерация ChatGPT: turn есть, но генерация идёт — ждём.
  addUserTurn(f,'q-1','delayed question');
  await delayed.run(delayedHint);
  assert.equal(f.clicks,0,'generation in progress must block');
  assert.equal(f.calls.findLast(m=>m.kind==='return_probe').probe.reason,
    'user_generation_pending');

  // 5. Генерация завершилась: теперь доставка разрешена автоматически.
  addAssistantTurn(f,'a-1','ChatGPT answer');
  await delayed.run(delayedHint);
  assert.equal(f.clicks,1,'after generation the waiting result is delivered');
  assert.equal(f.calls.at(-1).outcome,'sent');
  f.w.close();

  // 6. Повторный рендер истории (смена id существующих turns) не считается
  //    пользовательской отправкой и не тормозит доставку.
  f=browser();
  f.d.querySelector('[data-message-id="old-user"]').setAttribute('data-message-id','rerendered-user');
  await f.runNew().run();
  assert.equal(f.clicks,1,'history re-render is not a user send');
  assert.equal(f.calls.at(-1).outcome,'sent');
  f.w.close();

  // 7. Новый пользовательский ввод во время ожидания: черновик не затирается,
  //    доставка ждёт, затем идёт сама.
  f=browser();
  const busyRunner=f.runNew();
  f.source().value='user question';
  f.userEvent('click',sendButton(f));
  f.source().value='';   // ChatGPT cleared the composer
  await busyRunner.run();
  f.source().value='typing more';
  f.userEvent('input',f.source());
  await busyRunner.run();
  assert.equal(f.clicks,0);
  assert.equal(f.source().value,'typing more','user draft must be preserved');
  f.source().value='';
  addUserTurn(f,'q-2','user question');
  addAssistantTurn(f,'a-2','answer');
  await busyRunner.run();
  assert.equal(f.clicks,1,'delivery resumes after the dialog settles');
  f.w.close();

  // 8. Защита от повторной доставки: второй run не жмёт Send снова.
  f=browser();
  const once=f.runNew();
  await once.run();
  assert.equal(f.clicks,1);
  await once.run();
  assert.equal(f.clicks,1,'no second Send for the same item');
  assert.equal(f.calls.filter(m=>m.kind==='return_commit').length,1);
  f.w.close();

  // 9. Программная отправка Bridge не считается пользовательской: isTrusted=false
  //    не взводит гейт (иначе Bridge ждал бы сам себя). Нативный .click() в jsdom
  //    недоверенный; снимаем обработчик харнесса, чтобы клик считал только Bridge.
  //    Доказательство: Bridge дошёл до return_prepare, то есть гейт его не задержал.
  f=browser({diagnostics:true});
  const btn=sendButton(f);
  const clean=btn.cloneNode(true);
  btn.replaceWith(clean);
  setModel(f.source(),payload);
  f.source().value=payload;
  clean.dispatchEvent(new f.w.MouseEvent('click',{bubbles:true}));
  f.source().value='';
  await f.runNew().run();
  assert.ok(f.calls.some(m=>m.kind==='return_prepare'),
    'untrusted click must not arm the user-send gate (prepare must be reached)');
  assert.ok(!f.calls.some(m=>m.kind==='return_probe' &&
    ['user_turn_pending','user_generation_pending'].includes(m.probe?.reason)),
    'no user-send gate may be armed by a programmatic click');
  f.w.close();

  // 10. Переключение чата: STOP/rebind сбрасывает ожидание, доставки нет.
  f=browser();
  const stopping=f.runNew();
  f.source().value='question';
  f.userEvent('click',sendButton(f));
  f.source().value='';   // ChatGPT cleared the composer
  await stopping.run();
  stopping.stop('controller_stopped');
  await stopping.run();
  assert.equal(f.clicks,0,'stopped controller must not deliver');
  f.w.close();

  // 11. Гейт не «залипает»: после завершения диалога следующий результат идёт
  //     без ожидания, то есть снятие гейта доказано (нет вечной блокировки).
  f=browser();
  const stuck=f.runNew();
  const stuckHint={trigger:'native',item_id:offer.item_id,queued_at_ms:900,received_at_ms:990};
  f.source().value='question';
  f.userEvent('click',sendButton(f));
  f.source().value='';
  await stuck.run(stuckHint);
  assert.equal(f.clicks,0);
  addUserTurn(f,'q-stuck','question');
  addAssistantTurn(f,'a-stuck','answer');
  await stuck.run(stuckHint);
  assert.equal(f.clicks,1,'gate must clear once the dialog settles');
  assert.equal(f.calls.at(-1).kind,'return_ack');
  assert.equal(f.calls.at(-1).outcome,'sent');
  f.w.close();

  console.log('PASS bdiag3 safe delivery gate (C+A): 11 scenarios');
}
async function rollingDeliveryGateTests(){
  const hint={trigger:'native',item_id:offer.item_id};
  const failures=[];
  for(const scenario of ['constant_window','remounted_constant_window','prepended_history']){
    const f=browser({diagnostics:true});
    const thread=f.d.querySelector('.thread-scroll-container');
    const runner=f.runNew(), button=f.d.querySelector('[data-testid="send-button"]');
    const appendAnswer=(id,text,state='complete')=>{
      const box=f.d.createElement('div'), node=f.d.createElement('div');
      box.dataset.talvtTurnState=state;
      node.dataset.messageAuthorRole='assistant';node.dataset.messageId=id;
      node.textContent=text;box.append(node);thread.append(box);
      return box;
    };
    const prependOldPair=(prefix)=>{
      f.addTurn(prefix+'-user','question');
      appendAnswer(prefix+'-assistant','earlier reply');
      thread.prepend(...[...thread.children].slice(-2));
    };
    const remountHistory=()=>{
      const clone=thread.cloneNode(true);
      for(const row of clone.querySelectorAll('[data-message-id]')) row.dataset.messageId+='-new';
      thread.replaceChildren(...clone.children);
    };
    const observer=new f.w.MutationObserver(()=>runner.retryIfReady());
    observer.observe(thread,{childList:true,subtree:true,attributes:true});
    try {
      prependOldPair('before');
      const before=[...thread.children];
      // Repeating the previous question must still require a genuinely new occurrence.
      f.source().value='question';
      f.userEvent('click',button);
      f.source().value='';
      await runner.run(hint);
      assert.equal(f.calls.findLast(m=>m.kind==='return_probe').probe.reason,'user_turn_pending');
      if(scenario==='prepended_history'){
        remountHistory();
        prependOldPair('loaded');
        await runner.run(hint);
        assert.equal(f.clicks,0,'older history must not prove a trusted send');
        assert.equal(f.calls.findLast(m=>m.kind==='return_probe').probe.reason,'user_turn_pending');
      } else {
        before.slice(0,2).forEach(node=>node.remove());
        if(scenario==='remounted_constant_window') remountHistory();
      }
      f.addTurn('just-sent','question');
      const answer=appendAnswer('just-answered','new reply','in_progress');
      if(scenario!=='prepended_history') assert.equal(thread.children.length,before.length);
      await runner.run(hint);
      assert.equal(f.clicks,0,'the real user turn still needs a finished reply');
      assert.equal(f.calls.findLast(m=>m.kind==='return_probe').probe.reason,'user_generation_pending');
      answer.dataset.talvtTurnState='complete';
      await until(()=>f.calls.some(m=>m.kind==='return_ack' && m.outcome==='sent'));
      await runner.run(hint);
      assert.equal(f.clicks,1,'return must resume once without replaying the item');
      assert.ok(!JSON.stringify(f.calls.filter(m=>m.kind==='return_probe')).includes('question'),
        'send evidence must not enter diagnostics');
    } catch(error) {
      failures.push(new Error(scenario+': '+error.message,{cause:error}));
    } finally {
      observer.disconnect();
      f.w.close();
    }
  }
  if(failures.length) throw new AggregateError(failures,'Safe Delivery Gate window regressions');
  console.log('PASS bdiag4 rolling window and history reconciliation');
}
async function queuedDeliveryGateTest(){
  const secondPayload=payload.replace('answer','second answer');
  const second={...offer,item_id:'item-two',grant:'b'.repeat(64),payload:secondPayload,
    payload_sha256:createHash('sha256').update(secondPayload).digest('hex')};
  const pending=[offer,second], receipts=[];
  let armedDuringPoll=false;
  const f=browser({
    request:async(m,send)=>{
      if(m.kind==='return_poll'){
        if(!armedDuringPoll){
          armedDuringPoll=true;
          f.source().value='submitted during poll';
          f.userEvent('keydown',f.source(),'Enter');
          f.source().value='';
        }
        return {ok:true,scope,offer:pending[0]};
      }
      if(m.kind==='return_prepare') return {ok:true,scope,prepared:true,item_id:m.item_id};
      if(m.kind==='return_commit') return {ok:true,scope,committed:true,item_id:m.item_id,
        send_before_ms:1100,receipt_before_ms:1200};
      if(m.kind==='return_ack' && m.outcome==='sent'){
        assert.equal(m.item_id,pending[0].item_id);
        receipts.push(pending.shift().item_id);
      }
      return send(m);
    },
    onClick:fixture=>{
      fixture.addTurn('delivered-'+fixture.clicks,pending[0].payload);
      fixture.source().value='';
    }
  });
  const runner=f.runNew(), thread=f.d.querySelector('.thread-scroll-container');
  const observer=new f.w.MutationObserver(()=>runner.retryIfReady());
  observer.observe(thread,{childList:true,subtree:true,attributes:true});
  const finishAnswer=id=>{
    const answer=thread.querySelector('[data-talvt-turn-state]').cloneNode(true);
    const message=answer.firstElementChild;
    message.dataset.messageId=id;
    message.textContent='complete '+id;
    thread.append(answer);
  };
  try {
    await runner.run({trigger:'native',item_id:offer.item_id});
    assert.ok(!f.calls.some(m=>m.kind==='return_prepare'),'user Send during poll must block prepare');
    f.addTurn('own-submit','submitted during poll');
    finishAnswer('answer-own-submit');
    await until(()=>receipts.length===1);
    // The usual next-head notification arrives while the first result is being answered.
    await runner.run({trigger:'native',item_id:second.item_id});
    assert.equal(f.clicks,1);
    finishAnswer('answer-first-result');
    await until(()=>receipts.length===2);
    await runner.run({trigger:'native',item_id:second.item_id});
    assert.deepEqual(receipts,[offer.item_id,second.item_id]);
    assert.equal(f.clicks,2);
  } finally {
    observer.disconnect();
    f.w.close();
  }
  console.log('PASS bdiag4 user send during poll and two queued returns');
}
async function attachmentTests(){
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGNgAAIAAAUAAen63NgAAAAASUVORK5CYII=','base64');
  const sha=createHash('sha256').update(png).digest('hex');
  const files=[{name:'check.png',mime:'image/png',sha256:sha,bytes:png.length,parts:2}];
  for(const scenario of ['success','hash_mismatch','stop','user_draft','foreign_attachment','permit_rejected']){
    let f,runner,assigned=0,removed=0;
    f=browser({
      onClick:fixture=>{
        fixture.addTurn('new-user',payload);
        fixture.source().value='';
        fixture.d.querySelector('[data-testid="attachment-chip"]').remove();
      },
      request:async(message,send)=>{
        if(message.kind==='return_poll'){
          const result=await send(message);
          if(result.offer) result.offer.attachments=files;
          return result;
        }
        if(message.kind==='return_chunk'){
          assert.equal(message.item_id,offer.item_id);
          assert.equal(message.grant,offer.grant);
          const middle=20;
          const part=message.index===0?png.subarray(0,middle):Buffer.from(png.subarray(middle));
          if(scenario==='hash_mismatch' && message.index===1) part[0]^=1;
          return {ok:true,index:message.index,total:2,data:part.toString('base64')};
        }
        if(message.kind==='return_attachment_chooser'){
          const {d,w}=f;
          const input=d.createElement('input');
          input.type='file';input.accept='image/png';
          input.setAttribute('data-bridge-return-file',message.token);
          d.body.append(input); // The chooser mounts outside the composer form.
          let selected=[];
          Object.defineProperty(input,'files',{get:()=>selected,set:value=>{assigned++;selected=value;}});
          w.DataTransfer=class {
            files=[];
            items={add:file=>this.files.push(file)};
          };
          if(scenario==='stop') runner.cancel();
          if(scenario==='user_draft') f.source().value='my draft';
          if(scenario==='foreign_attachment'){
            const foreign=d.createElement('div');foreign.dataset.testid='attachment-chip';
            foreign.textContent='user.png';f.source().parentElement.append(foreign);
          }
          input.addEventListener('change',()=>{
            assert.equal(input.files[0].size,png.length);
            assert.equal(input.files[0].type,'image/png');
            const card=d.createElement('div');card.dataset.testid='attachment-chip';
            card.setAttribute('title',input.files[0].name);
            const remove=d.createElement('button');remove.setAttribute('aria-label','Remove image');
            remove.type='button';remove.onclick=()=>{removed++;card.remove();};card.append(remove);
            f.source().parentElement.append(card);
          });
          return {ok:true};
        }
        if(message.kind==='return_commit' && scenario==='permit_rejected') return {ok:false,error:'return_disarmed'};
        return send(message);
      }
    });
    runner=f.runNew();
    await runner.run();
    assert.equal(f.clicks,Number(scenario==='success'),scenario);
    assert.equal(assigned,Number(['success','permit_rejected'].includes(scenario)),scenario);
    assert.equal(removed,Number(scenario==='permit_rejected'),scenario);
    assert.equal(f.source().value,scenario==='user_draft'?'my draft':'',scenario);
    assert.equal(f.d.querySelectorAll('[data-bridge-return-file]').length,0,scenario);
    if(scenario==='foreign_attachment')
      assert.equal(f.d.querySelector('[data-testid="attachment-chip"]').textContent,'user.png');
    if(scenario==='hash_mismatch')
      assert.equal(f.calls.find(msg=>msg.kind==='return_fail')?.reason,'insert_attachment_sha_mismatch');
    f.w.close();
  }
}

function worker(pageUrl=url,{watch=false,manifest}={}){
  const listeners={},calls=[],sent=[],ports=[];
  const data={selected:{tabId:1,pin},session:{tabId:1,pin,documentId:scope.document_id,
    bindingId:scope.binding_id,lease:'lease-one'}}, local={watch:{pin,enabled:true}};
  const storage=values=>({get:async key=>typeof key==='string'?{[key]:values[key]}:{...values},
    set:async patch=>Object.assign(values,patch),clear:async()=>{for(const k of Object.keys(values)) delete values[k];}});
  let native=async message=>({ok:true,pin:message.chat_id}), pageInjection=()=>{}, tabDelivery=()=>({ok:true});
  const chrome={
    runtime:{id:'extension',getURL:p=>'chrome-extension://extension/'+p,
      onMessage:{addListener:f=>listeners.message=f},onStartup:{addListener:f=>listeners.startup=f},
      sendNativeMessage:async(_host,msg)=>{calls.push(msg);return native(msg);}},
    permissions:{contains:async()=>true},storage:{session:storage(data),local:storage(local)},
    scripting:{executeScript:async request=>{if(request.files.includes('content.js')) pageInjection();}},
    webNavigation:{getFrame:async({documentId})=>!documentId||documentId===scope.document_id
      ?{url:pageUrl,documentId:scope.document_id,documentLifecycle:'active'}:null},
    tabs:{query:async()=>[{id:1,url:pageUrl,status:'complete'}],get:async()=>({url:pageUrl,status:'complete'}),
      update:()=>assert.fail('Return must not activate or navigate a tab'),
      sendMessage:async (...args)=>{sent.push(args);return tabDelivery(args[1]);},
      onUpdated:{addListener:f=>listeners.update=f},onRemoved:{addListener:f=>listeners.remove=f}},
    windows:{update:()=>assert.fail('Return must not foreground Chrome')},
    debugger:{attach:()=>assert.fail('Return must not attach a debugger')},
    alarms:{create:()=>{},onAlarm:{addListener:f=>listeners.alarm=f}}
  };
  if(manifest) chrome.runtime.getManifest=()=>manifest;
  if(watch){
    chrome.runtime.connectNative=()=>{
      const callbacks={};
      const port={
        onMessage:{addListener:fn=>{callbacks.message=fn;}},
        onDisconnect:{addListener:fn=>{callbacks.disconnect=fn;}},
        postMessage:msg=>{port.request=msg;},
        disconnect:()=>{callbacks.disconnect();},
        emit:msg=>callbacks.message(msg)
      };
      ports.push(port);
      return port;
    };
    chrome.alarms.get=async()=>({name:'bridge-resume'});
    chrome.alarms.create=()=>assert.fail('an existing alarm must not be recreated');
  }
  const start=()=>{
    const context=vm.createContext({chrome,URL,console,AbortController,setTimeout,clearTimeout,
      crypto:webcrypto,TextEncoder});
    context.importScripts=(...names)=>names.forEach(name=>vm.runInContext(script(name),context));
    vm.runInContext(script('worker.js'),context);
  };
  const sender={id:chrome.runtime.id,tab:{id:1},frameId:0,documentId:scope.document_id,
    documentLifecycle:'active',url:pageUrl};
  const popup={id:chrome.runtime.id,url:chrome.runtime.getURL('popup.html')};
  const send=(msg,from=sender)=>new Promise(resolve=>listeners.message(msg,from,resolve));
  start();
  return {start,listeners,data,calls,sent,ports,sender,popup,send,setNative:fn=>{native=fn;},
    onInject:fn=>{pageInjection=fn;},onTabMessage:fn=>{tabDelivery=fn;}};
}

async function eventDeliveryTest(hidden,busy,reconnect){
  const bridge=worker(url,{watch:true}), page=browser(), received=deferred();
  let ready=false, committed=false, onMessage, expanded=0;
  Object.defineProperty(page.d,'hidden',{value:hidden});
  const thread=page.d.querySelector('.thread-scroll-container');
  thread.insertBefore(ambiguousTurn(page.d,'event-ambiguous'),thread.lastElementChild);
  if(busy) page.source().value='user draft';
  bridge.setNative(async msg=>{
    if(msg.kind==='hello') return {ok:true,lease:'lease-one',binding_id:scope.binding_id};
    if(msg.kind==='return_poll'){
      assert.equal(msg.diagnostics.events.turn_isolation.turn_id,'event-ambiguous');
      return {ok:true,diagnostics_v1:true,offer:ready&&!committed?offer:null};
    }
    if(msg.kind==='return_prepare') return {ok:true,prepared:true,item_id:offer.item_id};
    if(msg.kind==='return_commit'){
      committed=true;expanded++;
      return {ok:true,committed:true,item_id:offer.item_id,send_before_ms:Date.now()+1000};
    }
    if(msg.kind==='return_ack') received.resolve(msg);
    return {ok:true,recorded:true};
  });
  page.w.chrome={runtime:{id:'extension',sendMessage:msg=>bridge.send(msg),
    onMessage:{addListener:fn=>{onMessage=fn;}}}};
  bridge.onTabMessage(msg=>{
    let response;
    onMessage?.(msg,{id:'extension'},value=>{response=value;});
    return response;
  });
  page.w.eval(script('content.js'));
  try {
    await until(()=>bridge.ports.length===1 && bridge.calls.some(m=>m.kind==='return_probe' &&
      ['no_offer','draft_or_composition'].includes(m.probe.reason)));
    if(reconnect){
      bridge.ports[0].disconnect();
      await until(()=>bridge.ports.length===2);
    }
    const port=bridge.ports.at(-1), queued=Date.now();
    ready=true;
    const hint={kind:'return_ready',binding_id:scope.binding_id,item_id:offer.item_id,
      queued_at_ms:queued,notification_at_ms:queued};
    port.emit(hint);port.emit(hint);
    if(busy){
      await until(()=>bridge.calls.some(m=>m.kind==='return_probe' &&
        m.probe.item_id===offer.item_id && m.probe.reason==='draft_or_composition'));
      assert.equal(page.source().value,'user draft');
      assert.equal(page.clicks,0);
      page.source().value='';
      page.d.querySelector('form').appendChild(page.d.createComment('Composer updated'));
    }
    await until(()=>page.clicks===1);
    const receipt=await received.promise;
    assert.equal(receipt.outcome,'sent');
    assert.equal(expanded,1);
    await until(()=>bridge.calls.some(m=>m.kind==='return_probe' && m.probe.reason==='offer_received'));
    const sample=bridge.calls.find(m=>m.kind==='return_probe' &&
      m.probe.item_id===offer.item_id && m.probe.reason==='offer_received').probe;
    assert.equal(sample.hidden,hidden);
    assert.equal(sample.trigger,busy?'editor_ready':'native');
    console.log('Event fixture',JSON.stringify({hidden,busy,reconnect,
      enqueueToOfferMs:sample.at_ms-queued,enqueueToReceiptMs:receipt.diagnostics.events.receipt.at_ms-queued}));
  } finally {
    page.w.bridgeHandoffStop?.();
    await bridge.send({kind:'stop'},bridge.popup);
    page.w.close();
  }
}

async function connectedDocumentTest(pageUrl){
  const manifest=process.argv[2]?JSON.parse(script('manifest.json')):undefined;
  const bridge=worker(pageUrl,{manifest}), page=browser({pageUrl}), received=deferred(), captured=deferred();
  let committed=false,onMessage;
  bridge.setNative(async msg=>{
    if(msg.kind==='rebind') return {ok:true,pin:msg.chat_id};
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
    if(msg.kind==='candidate') captured.resolve(msg);
    return {ok:true};
  });
  page.w.chrome={runtime:{id:'extension',sendMessage:msg=>bridge.send(msg),
    onMessage:{addListener:fn=>{onMessage=fn;}}}};
  bridge.onInject(()=>page.w.eval(script('content.js')));
  assert.equal((await bridge.send({kind:'rebind'},bridge.popup)).ok,true, pageUrl);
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
    ].join('\0').replace(/\r\n/g,'\n')).digest('hex');
    assert.equal(receipt.diagnostics.build,expectedBuild);
    if(process.argv[2]){
      const before=bridge.calls.length;
      const ping=await new Promise(resolve=>onMessage({kind:'ping'},{id:'extension'},resolve));
      assert.equal(ping?.ok,true);
      assert.equal(ping?.build,expectedBuild,'ping must report the code loaded by the document');
      assert.equal(bridge.calls.length,before,'ping must not call Native Messaging');
      assert.equal(JSON.parse(script('build-info.json')).build,expectedBuild);
      assert.equal(bridge.calls.find(msg=>msg.kind==='hello').extension_build.build,expectedBuild);
      assert.equal(bridge.calls.find(msg=>msg.kind==='hello').extension_build.chooser_loaded,true);
    }
    assert.ok(Number.isSafeInteger(bridge.calls.find(msg=>msg.kind==='return_commit').insert_at_ms));
    assert.equal(page.clicks,1);
    assert.equal(bridge.calls.filter(m=>m.kind==='candidate').length,0);
    clearTimeout(timeout);
    const turn=page.d.createElement('div');
    turn.setAttribute('data-talvt-turn-state','in_progress');
    turn.innerHTML='<div data-message-author-role="assistant" data-message-id="project-task"></div>';
    turn.firstChild.textContent='@cursor\nOffline capture';
    page.d.querySelector('.thread-scroll-container').append(turn);
    await new Promise(resolve=>setImmediate(resolve));
    turn.setAttribute('data-talvt-turn-state','complete');
    await new Promise(resolve=>setTimeout(resolve,350));
    turn.setAttribute('data-talvt-turn-state','complete');
    const command=await Promise.race([captured.promise,new Promise((_,reject)=>{
      timeout=setTimeout(()=>reject(Error('document did not capture assistant response')),3500);
    })]);
    assert.equal(command.chat_id,pin);
    assert.equal(command.lease,'lease-one');
    assert.equal(command.response_id,'project-task');
    const before=bridge.calls.length;
    const other={...bridge.sender,documentId:'detached-document'};
    assert.equal((await bridge.send({kind:'return_poll',scope,insert_guard:true},other)).ok,false);
    assert.equal((await bridge.send({kind:'candidate',event:command},other)).ok,false);
    assert.equal(bridge.calls.length,before);
  } finally {
    clearTimeout(timeout);
    page.w.bridgeHandoffStop?.();
    page.w.close();
  }
}

async function workerTests(){
  const chooserWorker=worker();
  const chooserRequest={kind:'return_attachment_chooser',scope,
    token:'0000c003-0000-4000-8000-00000000c003',item_id:offer.item_id,
    grant:offer.grant,payload_sha256:offer.payload_sha256};
  assert.equal((await chooserWorker.send(chooserRequest,{...chooserWorker.sender,documentId:'old'})).error,
    'return_source_changed');
  assert.equal(chooserWorker.calls.length,0);
  chooserWorker.setNative(async()=>({ok:false,error:'return_grant_invalid'}));
  assert.equal((await chooserWorker.send(chooserRequest)).error,'return_grant_invalid');
  assert.deepEqual(JSON.parse(JSON.stringify(chooserWorker.calls.at(-1))),{
    kind:'return_chunk',chat_id:pin,document_id:scope.document_id,binding_id:scope.binding_id,
    lease:'lease-one',grant:offer.grant,item_id:offer.item_id,payload_sha256:offer.payload_sha256,
    attachment:0,index:0,
  });
  assert.ok(!chooserWorker.sent.some(([,message])=>message.kind==='return_attachment_control'));

  const watched=worker(url,{watch:true});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(watched.ports.length,1);
  const first=watched.ports[0];
  assert.equal(first.request.kind,'return_subscribe');
  assert.equal(first.request.document_id,scope.document_id);
  const hint={kind:'return_ready',binding_id:scope.binding_id,
    item_id:offer.item_id,queued_at_ms:1000,notification_at_ms:1001};
  first.emit({...hint,binding_id:'previous-chat'});
  first.emit(hint);first.emit(hint);
  await new Promise(resolve=>setImmediate(resolve));
  const ticks=()=>watched.sent.filter(([,message])=>message.kind==='return_tick');
  assert.equal(ticks().length,1);
  assert.equal(ticks()[0][2].documentId,scope.document_id);
  first.disconnect();
  await new Promise(resolve=>setTimeout(resolve,560));
  assert.equal(watched.ports.length,2);
  const second=watched.ports[1];
  first.emit({...hint,item_id:'discarded-port'});
  second.emit(hint);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ticks().length,2);
  assert.equal((await watched.send({kind:'stop'},watched.popup)).ok,true);
  second.emit({...hint,item_id:'after-stop'});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ticks().length,2);

  let w=worker();
  const request={kind:'return_poll',scope,insert_guard:true};
  for(const sender of [{...w.sender,frameId:1},{...w.sender,documentId:'other'},
    {...w.sender,documentLifecycle:'cached'},{...w.sender,tab:{id:99}}]){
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
  w.setNative(async message=>message.kind==='return_commit'
    ?{ok:true,committed:true,item_id:offer.item_id,send_before_ms:Date.now()+1000,
      commit_trace_ms:{native_frame_ready:Date.now()}}:{ok:true});
  const permit=await w.send({kind:'return_commit',scope,item_id:offer.item_id,grant:offer.grant,
    payload_sha256:offer.payload_sha256});
  assert.equal(permit.committed,true);
  assert.ok(permit.commit_trace_ms.worker_native_received>=permit.commit_trace_ms.native_frame_ready);
  assert.ok(permit.commit_trace_ms.worker_reply_ready>=permit.commit_trace_ms.worker_native_received);
  w.setNative(async()=>{throw Error('native host disconnected');});
  assert.equal((await w.send(request)).error,'return_connection_lost');

  for(const action of ['stop','rebind','document']){
    w=worker();
    const waiting=deferred(),release=deferred();
    w.setNative(async message=>{
      if(message.kind==='hello') return {ok:true,lease:'rotated-lease',binding_id:'new-binding'};
      if(message.kind!=='return_commit') return {ok:true,pin};
      waiting.resolve();await release.promise;
      return {ok:true,committed:true,item_id:offer.item_id,send_before_ms:Date.now()+1000};
    });
    const pending=w.send({kind:'return_commit',scope,item_id:offer.item_id,grant:offer.grant,
      payload_sha256:offer.payload_sha256});
    await waiting.promise;
    assert.equal(w.calls.at(-1).binding_id,scope.binding_id);
    assert.equal(w.calls.at(-1).document_id,scope.document_id);
    if(action==='rebind') w.onInject(()=>{void w.send({kind:'hello',chat_id:pin});});
    if(action==='document') await w.listeners.update(1,{status:'loading'});
    else assert.equal((await w.send({kind:action},w.popup)).ok,true);
    release.resolve();
    assert.equal((await pending).ok,false,action);
    assert.equal((await w.send(request)).ok,false);
  }
}

(async()=>{
  await domTests();
  await deliveryGateTests();
  await rollingDeliveryGateTests();
  await queuedDeliveryGateTest();
  await attachmentTests();
  await workerTests();
  await eventDeliveryTest(false,false,false);
  await eventDeliveryTest(true,false,true);
  await eventDeliveryTest(true,true,false);
  for(const pageUrl of [url,'https://chatgpt.com/g/g-p-example_42/c/'+pin])
    await connectedDocumentTest(pageUrl);
  console.log('Extension return DOM, document binding, STOP/rebind and recovery: PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});
