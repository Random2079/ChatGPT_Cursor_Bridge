(() => {
  const {pinOf,snapshot}=globalThis.BridgeHandoff;
  const lineEndings=text=>text.replace(/\r\n?/g,'\n');
  const timing={readyMs:1500,ackMs:55000,ackMarginMs:5000,stepMs:100};
  const sameScope=(a,b)=>a?.pin===b.pin && a.binding_id===b.binding_id && a.document_id===b.document_id;
  const sameRows=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const trace=(stage,reason)=>console.debug('Bridge return DOM',stage,reason);
  function visible(node){
    if(!node.isConnected || !node.getClientRects().length || node.closest('[aria-hidden="true"],[inert]')) return false;
    for(let parent=node;parent;parent=parent.parentElement){
      const style=getComputedStyle(parent);
      if(style.display==='none' || style.visibility==='hidden' || style.opacity==='0') return false;
    }
    return true;
  }
  const read=el=>lineEndings(el.tagName==='TEXTAREA'?el.value:el.innerText);
  const empty=el=>el.tagName==='TEXTAREA'?el.value==='':
    !el.textContent && [...el.querySelectorAll('*')].every(node=>node.matches('br,p,div')) &&
    el.querySelectorAll('br').length<=1;
  const scopeOf=el=>el.closest('[data-composer-body]') || el.closest('[class*="ComposerLayoutRoot-"]') ||
    el.closest('[data-testid="composer"],[data-testid="composer-container"]') || el.closest('form');
  const sendButtons=root=>[...root.querySelectorAll('button')].filter(button=>{
    if(!visible(button) || button.closest('form')!==root.closest('form')) return false;
    const label=(button.getAttribute('aria-label')||'').trim();
    return button.getAttribute('data-testid')==='send-button' || /^(send( message)?|отправить( сообщение)?)$/i.test(label);
  });
  const enabled=button=>!button.disabled && button.getAttribute('aria-disabled')!=='true';
  const users=rows=>rows.filter(row=>row.role==='user').map(({id,text})=>({id,text}));
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));

  function setComposer(el,payload,initialNodes){
    if(el.tagName==='TEXTAREA'){
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(el,payload);
    } else if(initialNodes) {
      el.replaceChildren(...initialNodes);
    } else {
      const nodes=[];
      payload.split('\n').forEach((line,index)=>{
        if(index) nodes.push(document.createElement('br'));
        nodes.push(document.createTextNode(line));
      });
      el.replaceChildren(...nodes);
    }
    el.dispatchEvent(new InputEvent('input',{bubbles:true,data:payload,inputType:'insertText'}));
  }

  function surface(scope,blocked=()=>{}){
    if(pinOf(location.href)!==scope.pin) { blocked('pin_changed'); return null; }
    const shot=snapshot(document,location.href,{includeDom:true});
    if(!shot.ok || shot.pin!==scope.pin) { blocked(shot.reason||'pin_changed'); return null; }
    const composer=shot.composer, root=scopeOf(composer);
    if(!root || root===document.body || !visible(root) || composer.disabled || composer.readOnly ||
       composer.getAttribute('contenteditable')==='false') { blocked('composer_root_unavailable'); return null; }
    const editorMain=composer.closest('main');
    if(editorMain && editorMain!==shot.main) { blocked('composer_outside_chat'); return null; }
    for(const attr of ['data-chatgpt-conversation-selection-target','data-chatgpt-selection-conversation-id']){
      const owner=composer.closest('['+attr+']');
      if(owner && owner.getAttribute(attr)!==scope.pin) { blocked('composer_owner_changed'); return null; }
    }
    return {...shot,root};
  }
  function idleBlocker(shot){
    if(shot.busy) return 'streaming';
    if(!shot.atLatest) return 'not_at_latest';
    if(shot.rows.at(-1)?.role!=='assistant' || shot.rows.at(-1).state!=='complete') return 'latest_assistant_not_complete';
    // Composer controls may live outside the <main> inspected by the watcher.
    const blockers='[data-testid="stop-button"],[data-is-streaming="true"],'+
      '[data-testid="attachment"],[data-testid*="attachment-preview"],[data-testid*="file-pill"],[aria-busy="true"]';
    if(shot.root.matches('[aria-busy="true"]') || [...shot.root.querySelectorAll(blockers)].some(visible) ||
       [...shot.root.querySelectorAll('input[type="file"]')].some(node=>node.files?.length)) return 'composer_blocker';
    const stopOrFile=/^(stop (generation|streaming)|остановить генерацию|remove (file|attachment)|удалить (файл|вложение))(?:$|[\s:])/i;
    return [...shot.root.querySelectorAll('button[aria-label]')].some(
      node=>visible(node) && stopOrFile.test(node.getAttribute('aria-label')||''))?'composer_blocker':'';
  }

  function matchingTurn(shot,operation){
    if(!shot || shot.main!==operation.main) return '';
    const current=users(shot.rows), baseline=operation.users;
    const last=current.at(-1), prefix=current.slice(0,-1), dropped=baseline.length-prefix.length;
    if(!last || dropped<0 || (baseline.length && !prefix.length) ||
       !sameRows(prefix,baseline.slice(dropped)) || baseline.some(row=>row.id===last.id)) return '';
    return lineEndings(last.text)===operation.payload?last.id:'';
  }

  function create(scope,{request,sleep=wait,now=Date.now,limits=timing}={}){
    let active=true, revision=0, running=false, operation=null, trustedEdit=0, composing=false;
    const spent=new Set();
    const onInput=event=>{
      if(!event.isTrusted) return;
      const el=event.target;
      if (!el?.closest || !scopeOf(el)) return;
      trustedEdit++;
      if(event.type==='compositionstart') composing=true;
      if(event.type==='compositionend') composing=false;
    };
    const watched=['beforeinput','input','compositionstart','compositionend','paste','drop'];
    watched.forEach(type=>document.addEventListener(type,onInput,true));
    const current=token=>active && revision===token && pinOf(location.href)===scope.pin;
    const call=(kind,fields={})=>request({kind,scope,...fields});
    const sameEditor=(shot,op)=>shot?.composer===op.composer && shot.root===op.root && shot.main===op.main;
    function check(op){
      if(!current(op.revision)) return {reason:'document_or_stop_changed'};
      if(trustedEdit!==op.edits || composing) return {reason:'user_edit_or_composition'};
      let reason;
      const shot=surface(scope,value=>{reason=value;});
      if(!shot) return {reason};
      if(!sameEditor(shot,op)) return {reason:'composer_replaced'};
      reason=idleBlocker(shot);
      if(reason) return {reason};
      if(read(op.composer)!==op.payload) return {reason:'composer_text_mismatch'};
      if(!sameRows(shot.rows,op.rows)) return {reason:'thread_changed'};
      const buttons=sendButtons(shot.root);
      if(!buttons.length) return {reason:'send_button_missing'};
      if(buttons.length!==1) return {reason:'send_button_ambiguous'};
      return enabled(buttons[0])?{button:buttons[0]}:{reason:'send_button_disabled'};
    }
    function cleanup(op){
      // Only restore our own unchanged draft in the original composer.
      try {
        if(!op?.inserted || op.clicked || trustedEdit!==op.edits || !sameEditor(surface(scope),op) ||
           read(op.composer)!==op.payload) return;
        setComposer(op.composer,'',op.initialNodes);
      } catch (_) {
        // An unreadable or disconnected editor is left untouched.
      }
    }
    async function observeReceipt(op, untilMs){
      // Wait for the exact user-turn proof until the Bridge receipt budget, leaving
      // ackMarginMs to deliver return_ack before receipt_deadline. Never re-clicks.
      const margin=Number.isFinite(limits.ackMarginMs)?limits.ackMarginMs:5000;
      const fallback=now()+(Number.isFinite(limits.ackMs)?limits.ackMs:55000);
      const deadline=Math.max(now(), Number.isFinite(untilMs)?(untilMs-margin):fallback);
      do {
        if(!current(op.revision)) break;
        const turnId=matchingTurn(surface(scope),op);
        if(turnId) return {outcome:'sent',turn_id:turnId};
        await sleep(limits.stepMs);
      } while(now()<deadline);
      return {outcome:'uncertain',turn_id:'',reason:current(op.revision)?'send_receipt_timeout':'send_document_or_stop_changed'};
    }
    async function run(){
      if(running || !active || !scope.binding_id || !scope.document_id) return;
      running=true;
      const token=revision, edits=trustedEdit;
      let identity, insertTiming={}, prepared=false, phase='prepare';
      const fail=async reason=>{
        trace('held',reason);
        try {
          if(prepared && pinOf(location.href)===scope.pin) await call('return_fail',{...identity,...insertTiming,reason});
        } catch (_) {
          // The durable reservation still prevents another insertion.
        }
      };
      try {
        const before=surface(scope,reason=>trace('before_poll',reason));
        if(!before) return;
        const blocker=idleBlocker(before);
        if(blocker) return trace('before_poll',blocker);
        if(!empty(before.composer) || composing) return trace('before_poll','draft_or_composition');
        const reply=await call('return_poll',{insert_guard:true});
        const offer=reply?.offer;
        if(!reply?.ok || !offer) return trace('return_poll',reply?.error||'no_offer');
        if(!sameScope(reply.scope,scope) || offer.binding_id!==scope.binding_id ||
           typeof offer.payload!=='string' || !offer.payload ||
           typeof offer.item_id!=='string' || !/^[A-Za-z0-9_-]{1,80}$/.test(offer.item_id) ||
           typeof offer.grant!=='string' || !/^[0-9a-f]{64}$/.test(offer.grant) ||
           spent.has(offer.item_id)) return trace('return_poll','offer_unusable');
        const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(offer.payload)))]
          .map(byte=>byte.toString(16).padStart(2,'0')).join('');
        if(hash!==offer.payload_sha256 || !current(token) || edits!==trustedEdit || composing)
          return trace('after_poll','payload_scope_or_edit_changed');
        const candidate=surface(scope);
        if(!sameEditor(candidate,before) || idleBlocker(candidate) || !empty(candidate.composer) ||
           !sameRows(before.rows,candidate.rows)) return trace('before_prepare','composer_or_thread_changed');
        identity={item_id:offer.item_id,grant:offer.grant,payload_sha256:hash};
        const reservation=await call('return_prepare',identity);
        if(!reservation?.ok || reservation.prepared!==true || reservation.item_id!==offer.item_id ||
           !sameScope(reservation.scope,scope)) return trace('prepare',reservation?.error||'reply_unusable');
        prepared=true;
        spent.add(offer.item_id);
        if(spent.size>128) spent.delete(spent.values().next().value);
        if(!current(token) || trustedEdit!==edits || composing) return await fail('insert_document_or_user_edit_changed');
        let surfaceReason;
        const confirm=surface(scope,reason=>{surfaceReason=reason;});
        if(!confirm) return await fail('insert_'+surfaceReason);
        if(!sameEditor(confirm,before)) return await fail('insert_composer_replaced');
        const insertBlocker=idleBlocker(confirm);
        if(insertBlocker) return await fail('insert_'+insertBlocker);
        if(!empty(confirm.composer)) return await fail('insert_draft_present');
        if(!sameRows(before.rows,confirm.rows)) return await fail('insert_thread_changed');
        phase='insert';
        const op=operation={...confirm,payload:lineEndings(offer.payload),users:users(confirm.rows),
          revision:token,edits,initialNodes:[...confirm.composer.childNodes],clicked:false,inserted:true};
        setComposer(op.composer,op.payload);
        if(reservation.record_insert_time===true) insertTiming={insert_at_ms:now()};
        phase='preflight';
        // Give the editor one turn to process input/enable its existing Send button.
        await sleep(limits.stepMs);
        const readyUntil=now()+limits.readyMs;
        let checked=check(op);
        while(!checked.button && current(token) && trustedEdit===edits && read(op.composer)===op.payload && now()<readyUntil){
          await sleep(limits.stepMs);
          checked=check(op);
        }
        if(!checked.button) return await fail('preflight_'+checked.reason);
        phase='permit';
        const permit=await call('return_commit',{...identity,...insertTiming});
        trace('return_commit',permit?.committed===true?'committed':permit?.error||'reply_missing');
        if(!permit?.ok || permit.committed!==true || permit.item_id!==offer.item_id ||
           !sameScope(permit.scope,scope)) return await fail('permit_'+(permit?.error||'reply_unusable'));
        phase='send';
        let receipt={outcome:'not_attempted',turn_id:''};
        let sendPhase='preflight';
        try {
          // No await between the last checks and click.
          const final=check(op);
          if(!Number.isFinite(permit.send_before_ms) || now()>=permit.send_before_ms){
            receipt.reason='send_permit_expired';
          } else if(final.button!==checked.button){
            receipt.reason='send_'+(final.reason||'button_replaced');
          } else {
            sendPhase='click';
            op.clicked=true;
            final.button.click();
            sendPhase='receipt';
            receipt=await observeReceipt(op, permit.receipt_before_ms);
          }
        } catch (_) {
          receipt={outcome:op.clicked?'uncertain':'not_attempted',turn_id:'',
            reason:'send_'+sendPhase+'_exception'};
        }
        if(pinOf(location.href)===scope.pin){
          phase='send_ack';
          const ack=await call('return_ack',{...identity,...receipt});
          if(!ack?.recorded) await fail('send_ack_'+(ack?.error||'reply_unusable'));
        }
      } catch (_) {
        await fail(phase+'_exception');
      } finally {
        cleanup(operation);
        operation=null;running=false;
      }
    }
    const cancel=()=>{revision++;cleanup(operation);};
    return {run,cancel,stop:()=>{active=false;cancel();watched.forEach(type=>document.removeEventListener(type,onInput,true));}};
  }

  globalThis.BridgeHandoffReturn={create,sameScope};
})();
