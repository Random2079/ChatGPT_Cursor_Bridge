const assert=require('node:assert/strict');
const {createHash,webcrypto}=require('node:crypto');
const fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require('../../desktop_ui/node_modules/jsdom');
const extensionDir=process.argv[2]?path.resolve(process.argv[2]):path.join(__dirname,'extension');
const script=name=>fs.readFileSync(path.join(extensionDir,name),'utf8');
const pin='0000c003-0000-4000-8000-00000000c003';
const url='https://chatgpt.com/c/'+pin;
const scope={pin,binding_id:'binding-one',document_id:'doc-one'};
const payload='<<<BRIDGE_RESULT>>>\nanswer\n<<<END_BRIDGE_RESULT>>>';
const offer={item_id:'item-one',binding_id:scope.binding_id,grant:'a'.repeat(64),payload,
  payload_sha256:createHash('sha256').update(payload).digest('hex')};
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGNgAAIAAAUAAen63NgAAAAASUVORK5CYII=','base64');
const sha=createHash('sha256').update(png).digest('hex');
const files=[
  {name:'one.png',mime:'image/png',sha256:sha,bytes:png.length,parts:2},
  {name:'two.png',mime:'image/png',sha256:sha,bytes:png.length,parts:2}
];
const turns='<div class="thread-scroll-container">'+
  '<div data-message-author-role="user" data-message-id="old-user">question</div>'+
  '<div data-talvt-turn-state="complete"><div data-message-author-role="assistant" data-message-id="old-agent">answer</div></div>'+
'</div>';
const composer='<form data-testid="composer"><textarea id="prompt-textarea"></textarea>'+
  '<button data-testid="send-button" type="button">Send</button></form>';

function stem(name){return name.replace(/\.(png|jpe?g|webp)$/i,'');}
function webpName(name){return stem(name)+'.webp';}

function browser({onAdvance,request,limits}={}){
  const dom=new JSDOM('<main>'+turns+'</main>'+composer,{url,runScripts:'outside-only'});
  const w=dom.window,d=w.document,calls=[];
  w.HTMLElement.prototype.getClientRects=()=>[{}];
  Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get:()=>400});
  Object.defineProperty(w.HTMLElement.prototype,'scrollHeight',{get:()=>400});
  Object.defineProperty(d,'readyState',{value:'complete'});
  Object.defineProperty(d,'hidden',{value:true,configurable:true});
  Object.defineProperty(w,'crypto',{value:webcrypto});
  w.TextEncoder=TextEncoder;
  w.HTMLElement.prototype.focus=()=>{throw Error('focus is forbidden');};
  w.eval(script('core.js'));w.eval(script('return_model.js'));w.eval(script('return_dom.js'));
  let clock=1000,clicks=0,reserved=false,committed=false;
  const source=()=>d.querySelector('#prompt-textarea');
  const addTurn=(id,text)=>{
    const node=d.createElement('div');
    node.setAttribute('data-message-author-role','user');node.setAttribute('data-message-id',id);
    node.textContent=text;d.querySelector('.thread-scroll-container').append(node);
  };
  const send=async msg=>{
    if(msg.kind==='return_poll') return {ok:true,scope,offer:reserved?null:offer};
    if(msg.kind==='return_prepare'){
      reserved=true;
      return {ok:true,scope,prepared:true,item_id:offer.item_id};
    }
    if(msg.kind==='return_commit'){
      if(committed) return {ok:false,error:'return_grant_invalid'};
      committed=true;
      return {ok:true,scope,committed:true,item_id:offer.item_id,
        send_before_ms:clock+40,receipt_before_ms:clock+80};
    }
    return {ok:true,recorded:true};
  };
  const advance=async ms=>{clock+=ms;onAdvance?.(fixture);};
  const runNew=()=>w.BridgeHandoffReturn.create(scope,{
    request:msg=>{calls.push(msg);return request?request(msg,send):send(msg);},
    now:()=>clock,sleep:advance,build:()=>'a'.repeat(64),
    limits:limits||{readyMs:15,ackMs:25,ackMarginMs:5,stepMs:5,attachmentReadyMs:120}
  });
  const fixture={w,d,calls,source,addTurn,runNew,get clicks(){return clicks;}};
  d.querySelector('[data-testid="send-button"]').addEventListener('click',()=>{
    clicks++;addTurn('new-user',payload);source().value='';
    d.querySelectorAll('[data-testid="attachment-chip"]').forEach(card=>card.remove());
  });
  return fixture;
}

function mountCard(d,name,{busy=false,label}={}){
  const card=d.createElement('div');
  card.dataset.testid='attachment-chip';
  card.setAttribute('title',label||name);
  if(busy){
    card.setAttribute('aria-busy','true');
    const spin=d.createElement('span');spin.setAttribute('role','progressbar');
    card.append(spin);
  }
  const text=d.createElement('span');text.textContent=label||name;card.append(text);
  const remove=d.createElement('button');remove.setAttribute('aria-label','Remove image');
  remove.type='button';remove.onclick=()=>card.remove();card.append(remove);
  d.querySelector('#prompt-textarea').parentElement.append(card);
  return card;
}

function chooser(f,{onChange}={}){
  return async message=>{
    const {d,w}=f;
    const input=d.createElement('input');
    input.type='file';input.accept='image/png,image/jpeg';input.multiple=true;
    input.setAttribute('data-bridge-return-file',message.token);
    d.body.append(input);
    let selected=[];
    Object.defineProperty(input,'files',{get:()=>selected,set:value=>{selected=value;}});
    w.DataTransfer=class{
      files=[];
      items={add:file=>this.files.push(file)};
    };
    input.addEventListener('change',()=>onChange(input,f));
    return {ok:true};
  };
}

function failReason(f){
  return f.calls.find(msg=>msg.kind==='return_fail')?.reason||'';
}

async function runScenario(scenario){
  let names=[],runner,f;
  const conversion={ticks:0,converted:false};
  const limits={readyMs:15,ackMs:25,ackMarginMs:5,stepMs:5,attachmentReadyMs:80};
  f=browser({
    limits,
    onAdvance:fixture=>{
      conversion.ticks++;
      const cards=[...fixture.d.querySelectorAll('[data-testid="attachment-chip"]')]
        .filter(card=>card.dataset.foreign!=='1');
      if(scenario==='live_798' && !conversion.converted && fixture.source().value===payload){
        conversion.converted=true;
        conversion.convertedAt=conversion.ticks;
        if(cards[0] && names[0]){
          cards[0].setAttribute('title',webpName(names[0]));
          if(cards[0].querySelector('span')) cards[0].querySelector('span').textContent=webpName(names[0]);
        }
        if(cards[1]){
          cards[1].setAttribute('aria-busy','true');
          cards[1].setAttribute('title','Обработка');
          if(cards[1].querySelector('span')) cards[1].querySelector('span').textContent='Обработка';
          if(!cards[1].querySelector('[role="progressbar"]')){
            const spin=fixture.d.createElement('span');spin.setAttribute('role','progressbar');
            cards[1].append(spin);
          }
        }
      }
      if(scenario==='live_798' && conversion.converted && conversion.ticks>conversion.convertedAt+3 && names[1] && cards[1] &&
         cards[1].getAttribute('title')==='Обработка'){
        cards[1].removeAttribute('aria-busy');
        cards[1].querySelector('[role="progressbar"]')?.remove();
        cards[1].setAttribute('title',webpName(names[1]));
        if(cards[1].querySelector('span')) cards[1].querySelector('span').textContent=webpName(names[1]);
      }
      if(scenario==='delayed_second' && names[1] && cards[1] && conversion.ticks===3){
        cards[1].removeAttribute('aria-busy');
        cards[1].querySelector('[role="progressbar"]')?.remove();
        cards[1].setAttribute('title',names[1]);
        if(cards[1].querySelector('span')) cards[1].querySelector('span').textContent=names[1];
      }
      if(scenario==='convert_during_wait' && names[0] && cards[0] && conversion.ticks>=2 &&
         cards[0].getAttribute('title')===names[0]){
        cards[0].setAttribute('title',webpName(names[0]));
        if(cards[0].querySelector('span')) cards[0].querySelector('span').textContent=webpName(names[0]);
      }
      if(scenario==='stop_during_wait' && conversion.converted!==true && fixture.source().value===payload){
        conversion.converted=true;
        runner.cancel();
      }
      if(scenario==='chat_change_during_wait' && fixture.source().value===payload){
        fixture.d.querySelector('form').setAttribute('data-chatgpt-selection-conversation-id','wrong-pin');
      }
      if(scenario==='foreign_during_wait' && fixture.source().value===payload &&
         !fixture.d.querySelector('[data-foreign="1"]')){
        const foreign=fixture.d.createElement('div');
        foreign.dataset.testid='attachment-chip';foreign.dataset.foreign='1';
        foreign.textContent='user.png';fixture.source().parentElement.append(foreign);
      }
    },
    request:async(message,send)=>{
      if(message.kind==='return_poll'){
        const result=await send(message);
        if(result.offer) result.offer={...result.offer,attachments:files};
        return result;
      }
      if(message.kind==='return_chunk'){
        const middle=20;
        const part=message.index===0?png.subarray(0,middle):Buffer.from(png.subarray(middle));
        return {ok:true,index:message.index,total:2,data:part.toString('base64')};
      }
      if(message.kind==='return_attachment_chooser'){
        return chooser(f,{onChange:(input,fixture)=>{
          names=[...input.files].map(file=>file.name);
          assert.equal(names.length,2,scenario);
          if(scenario==='count_only'){
            mountCard(fixture.d,'photo.webp');
            mountCard(fixture.d,'shot.webp');
            return;
          }
          names.forEach((name,index)=>{
            if((scenario==='delayed_second' || scenario==='processing_timeout') && index===1)
              mountCard(fixture.d,name,{busy:true,label:'Обработка'});
            else mountCard(fixture.d,name);
          });
        }})(message);
      }
      return send(message);
    }
  });
  runner=f.runNew();
  await runner.run();
  if(scenario==='repeat_send') await runner.run();
  return {f,names};
}

(async()=>{
  {
    const {f}=await runScenario('two_png');
    assert.equal(f.clicks,1,'two_png');
    assert.equal(f.calls.filter(msg=>msg.kind==='return_commit').length,1,'two_png commit once');
    f.w.close();
    console.log('PASS two_png');
  }

  {
    const {f}=await runScenario('live_798');
    assert.equal(failReason(f),'','live_798 must not stop at ownership: '+failReason(f));
    assert.equal(f.clicks,1,'live_798 send');
    f.w.close();
    console.log('PASS live_798');
  }

  {
    const {f}=await runScenario('delayed_second');
    assert.equal(failReason(f),'','delayed_second: '+failReason(f));
    assert.equal(f.clicks,1,'delayed_second send');
    f.w.close();
    console.log('PASS delayed_second');
  }

  {
    const {f}=await runScenario('processing_timeout');
    assert.equal(f.clicks,0,'processing_timeout');
    assert.match(failReason(f),/attachment_ownership_unconfirmed/);
    f.w.close();
    console.log('PASS processing_timeout');
  }

  {
    const {f}=await runScenario('convert_during_wait');
    assert.equal(failReason(f),'','convert_during_wait: '+failReason(f));
    assert.equal(f.clicks,1,'convert_during_wait send');
    f.w.close();
    console.log('PASS convert_during_wait');
  }

  {
    const {f}=await runScenario('count_only');
    assert.equal(f.clicks,0,'count_only');
    assert.match(failReason(f),/attachment_(unexpected|ownership_unconfirmed)/);
    f.w.close();
    console.log('PASS count_only');
  }

  {
    const {f}=await runScenario('foreign_during_wait');
    assert.equal(f.clicks,0,'foreign_during_wait');
    assert.equal(f.d.querySelector('[data-foreign="1"]')?.textContent,'user.png');
    assert.match(failReason(f),/attachment_unexpected|insert_attachment_draft_changed|preflight_/);
    f.w.close();
    console.log('PASS foreign_during_wait');
  }

  {
    const {f}=await runScenario('stop_during_wait');
    assert.equal(f.clicks,0,'stop_during_wait');
    f.w.close();
    console.log('PASS stop_during_wait');
  }

  {
    const {f}=await runScenario('chat_change_during_wait');
    assert.equal(f.clicks,0,'chat_change_during_wait');
    f.w.close();
    console.log('PASS chat_change_during_wait');
  }

  {
    const {f}=await runScenario('repeat_send');
    assert.equal(f.clicks,1,'repeat_send clicks');
    assert.equal(f.calls.filter(msg=>msg.kind==='return_commit').length,1,'repeat_send commit once');
    f.w.close();
    console.log('PASS repeat_send');
  }

  console.log('Attachment conversion isolated stand: PASS');
})().catch(error=>{console.error(error);process.exitCode=1;});
