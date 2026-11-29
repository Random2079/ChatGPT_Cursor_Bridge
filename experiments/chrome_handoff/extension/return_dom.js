(function bridgeReturn(){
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
  function composerMatches(el,payload,displayText=read(el)){
    if(displayText===payload) return true;
    if(el.tagName==='TEXTAREA' || !payload.includes('](http')) return false;

    // A rendered URL decoration can introduce a line break in innerText. Prove
    // the unbroken source independently, preserving every text-node LF and BR.
    let plain='', rendered='', decorated=false;
    const append=(text,layoutBreak='')=>{plain+=text;rendered+=layoutBreak+text;};
    function readNodes(nodes){
      for(const node of nodes){
        if(node.nodeType===3){append(lineEndings(node.data));continue;}
        if(node.nodeType!==1 || !visible(node) || node.hasAttribute('contenteditable')) return false;
        if(node.tagName==='BR'){append('\n');continue;}
        if(node.tagName==='SPAN'){
          if(!readNodes(node.childNodes)) return false;
          continue;
        }
        if(node.tagName!=='A' || node.childNodes.length!==1 || node.firstChild.nodeType!==3) return false;
        const url=node.firstChild.data;
        if(!/^https?:\/\/[^\s]+$/.test(url) || !plain.endsWith('](')) return false;
        try {
          if(new URL(url).href!==node.href) return false;
        } catch (_) {return false;}
        decorated=true;
        append(url,'\n');
      }
      return true;
    }
    const children=[...el.childNodes];
    if(children.every(node=>node.nodeType===1 && node.matches('p,div'))){
      for(const [index,block] of children.entries()){
        if(!visible(block) || block.hasAttribute('contenteditable')) return false;
        if(index) append('\n');
        if(block.childNodes.length===1 && block.firstChild.nodeName==='BR') continue;
        if(!readNodes(block.childNodes)) return false;
      }
    } else if(!readNodes(children)) return false;
    return decorated && plain===payload && rendered===displayText;
  }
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
  const hashText=async text=>[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text)))]
    .map(byte=>byte.toString(16).padStart(2,'0')).join('');

  async function recordMismatch(op,phase,actual){
    if(!op.traceEnabled || typeof actual!=='string') return;
    const expected=[...op.payload], observed=[...actual];
    let index=0;
    while(index<expected.length && index<observed.length && expected[index]===observed[index]) index++;
    const fields={reason:phase,expected_length:expected.length,actual_length:observed.length,
      first_diff_index:index,expected_code_point:expected[index]?.codePointAt(0)??null,
      actual_code_point:observed[index]?.codePointAt(0)??null};
    // Only a terminal refusal awaits these hashes. The path to click stays synchronous.
    try {
      [fields.expected_sha256,fields.actual_sha256]=await Promise.all([hashText(op.payload),hashText(actual)]);
    } catch (_) {
      // Refusal still gets recorded if Web Crypto becomes unavailable.
    }
    op.record('composer_mismatch',fields);
  }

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
  function geometry(shot){
    const view=shot?.scrollView;
    if(!view) return null;
    const composerHeight=shot.root.getBoundingClientRect().height;
    const {scrollTop,scrollHeight,clientHeight,clientWidth}=view;
    return {scrollTop,scrollHeight,clientHeight,clientWidth,composerHeight,
      bottomGap:scrollHeight-clientHeight-scrollTop,viewportHeight:innerHeight,viewportWidth:innerWidth};
  }
  function traceGeometry(op,stage,metrics,reason){
    op.record(stage,{metrics,reason});
    console.debug('Bridge return geometry', {itemId:op.itemId,stage,reason,atMs:Date.now(),hidden:document.hidden,metrics});
  }
  function atEdgeAfterInsert(shot,op,after){
    if(shot.atLatest) return true;
    const before=op.beforeInsert;
    if(!before || !after || shot.scrollView!==op.scrollView || op.scrollMoved) return false;
    const growth=after.composerHeight-before.composerHeight;
    // A larger composer can increase scrollHeight or reduce the visible chat
    // height without moving the scroll position or changing the conversation.
    return growth>2 && after.scrollTop===before.scrollTop &&
      after.clientHeight>0 && after.clientHeight<=before.clientHeight && after.scrollHeight>=before.scrollHeight &&
      after.clientWidth===before.clientWidth && after.viewportWidth===before.viewportWidth &&
      after.viewportHeight===before.viewportHeight &&
      Math.abs(after.bottomGap-before.bottomGap-growth)<=2;
  }
  function idleBlocker(shot,atLatest=shot.atLatest){
    if(shot.busy) return 'streaming';
    if(!atLatest) return 'not_at_latest';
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

  function inspectTurn(shot,operation){
    if(shot.main!==operation.main) return {reason:'main_replaced'};
    const current=users(shot.rows), baseline=operation.users;
    const last=current.at(-1), prefix=current.slice(0,-1), dropped=baseline.length-prefix.length;
    const candidate=current.findLast(row=>!operation.userIds.has(row.id));
    if(!candidate) return {reason:'no_new_user_turn'};
    const turn_id=candidate.id;
    if(candidate!==last) return {turn_id,reason:'new_user_turn_not_latest'};
    if(dropped<0) return {turn_id,reason:'user_prefix_expanded'};
    if(baseline.length && !prefix.length) return {turn_id,reason:'user_prefix_missing'};
    if(!sameRows(prefix,baseline.slice(dropped))) return {turn_id,reason:'user_prefix_changed'};
    if(lineEndings(last.text)!==operation.payload) return {turn_id,reason:'user_turn_text_mismatch'};
    return {turn_id,reason:'matched'};
  }

  function create(scope,{request,sleep=wait,now=Date.now,limits=timing,build=()=>''}={}){
    let active=true, revision=0, running=false, operation=null, trustedEdit=0, composing=false;
    let invalidation='',lastEdit;
    const spent=new Set();
    const onInput=event=>{
      if(!event.isTrusted) return;
      const el=event.target;
      if (!el?.closest || !scopeOf(el)) return;
      trustedEdit++;
      lastEdit={at_ms:now(),reason:event.type};
      if(event.type==='compositionstart') composing=true;
      if(event.type==='compositionend') composing=false;
    };
    const watched=['beforeinput','input','compositionstart','compositionend','paste','drop'];
    watched.forEach(type=>document.addEventListener(type,onInput,true));
    const scrollEvents=['wheel','touchmove','pointerdown','keydown','scroll'];
    const scrollKeys=new Set(['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' ']);
    const onScroll=event=>{
      if(!event.isTrusted || !operation?.scrollView) return;
      const view=operation.scrollView;
      if(event.type==='scroll'){
        if(event.target===view && view.scrollTop!==operation.beforeInsert?.scrollTop) operation.scrollMoved=true;
      } else if(event.type==='keydown'?scrollKeys.has(event.key):view.contains(event.target)){
        operation.userScroll=true;
      }
    };
    scrollEvents.forEach(type=>document.addEventListener(type,onScroll,{capture:true,passive:true}));
    const current=token=>active && revision===token && pinOf(location.href)===scope.pin;
    const call=(kind,fields={})=>request({kind,scope,...fields});
    const sameEditor=(shot,op)=>shot?.composer===op.composer && shot.root===op.root && shot.main===op.main;
    function check(op,observe=()=>{}){
      if(!current(op.revision)) return {reason:'document_or_stop_changed'};
      if(trustedEdit!==op.edits || composing) return {reason:'user_edit_or_composition'};
      let reason;
      const shot=surface(scope,value=>{reason=value;});
      if(!shot) return {reason};
      if(!sameEditor(shot,op)) return {reason:'composer_replaced'};
      const metrics=geometry(shot);
      observe(metrics);
      if(op.userScroll) return {reason:'user_scroll'};
      reason=idleBlocker(shot,atEdgeAfterInsert(shot,op,metrics));
      if(reason) return {reason};
      const actual=read(op.composer);
      if(!composerMatches(op.composer,op.payload,actual)) return {reason:'composer_text_mismatch',actual};
      if(!sameRows(shot.rows,op.rows)) return {reason:'thread_changed'};
      const buttons=sendButtons(shot.root);
      if(!buttons.length) return {reason:'send_button_missing'};
      if(buttons.length!==1) return {reason:'send_button_ambiguous'};
      return enabled(buttons[0])?{button:buttons[0]}:{reason:'send_button_disabled'};
    }
    function cleanup(op){
      // Only restore our own unchanged draft in the original composer.
      try {
        const shot=op?.inserted&&!op.clicked?surface(scope):null;
        if(!shot || trustedEdit!==op.edits || !sameEditor(shot,op) ||
           read(op.composer)!==op.payload) return;
        traceGeometry(op,'before_cleanup',geometry(shot));
        setComposer(op.composer,'',op.initialNodes);
        traceGeometry(op,'after_cleanup',geometry(surface(scope)));
      } catch (_) {
        // An unreadable or disconnected editor is left untouched.
      }
    }
    function receiptEditorState(shot,op){
      if(!op.composer.isConnected) return 'detached';
      if(shot && !sameEditor(shot,op)) return 'replaced';
      if(trustedEdit!==op.edits || composing) return 'user_edited';
      try {
        if(empty(op.composer)) return 'empty';
        return read(op.composer)===op.payload?'expected_text':'other_text';
      } catch (_) {
        return 'unreadable';
      }
    }
    async function observeReceipt(op, untilMs){
      // Wait for the exact user-turn proof until the Bridge receipt budget, leaving
      // ackMarginMs to deliver return_ack before receipt_deadline. Never re-clicks.
      const margin=Number.isFinite(limits.ackMarginMs)?limits.ackMarginMs:5000;
      const fallback=now()+(Number.isFinite(limits.ackMs)?limits.ackMs:55000);
      const deadline=Math.max(now(), Number.isFinite(untilMs)?(untilMs-margin):fallback);
      do {
        if(!current(op.revision)){
          if(op.traceEnabled) op.record('receipt_observation',{reason:'document_or_stop_changed',
            editor_state:'unavailable'});
          break;
        }
        let snapshot_reason;
        const shot=surface(scope,reason=>{snapshot_reason=reason;});
        const check=shot?inspectTurn(shot,op):{reason:'snapshot_unavailable',snapshot_reason};
        if(op.traceEnabled){
          const editor_state=receiptEditorState(shot,op);
          op.record('receipt_observation',{...check,editor_state});
          if(check.turn_id && check.reason!=='matched') op.record('receipt_rejection',{...check,editor_state});
          if(check.turn_id && !op.observedUserTurn){
            op.observedUserTurn=true;
            op.record('receipt_user_turn',{turn_id:check.turn_id,editor_state});
            if(check.reason!=='matched' && now()+limits.stepMs<deadline) op.flushTrace();
          }
        }
        if(check.reason==='matched') return {outcome:'sent',turn_id:check.turn_id};
        await sleep(limits.stepMs);
      } while(now()<deadline);
      return {outcome:'uncertain',turn_id:'',reason:current(op.revision)?'send_receipt_timeout':'send_document_or_stop_changed'};
    }
    async function run(){
      if(running || !active || !scope.binding_id || !scope.document_id) return;
      running=true;
      const token=revision, edits=trustedEdit;
      let identity, insertTiming={}, prepared=false, phase='prepare';
      let traceEnabled=false;
      const events={};
      const record=(stage,fields={})=>{events[stage]={at_ms:now(),hidden:document.hidden,...fields};};
      const send=(kind,fields={})=>call(kind,{...identity,...fields,
        ...(traceEnabled?{diagnostics:{build:build(),events:{...events}}}:{})});
      const flushTrace=()=>{
        if(traceEnabled && prepared && pinOf(location.href)===scope.pin)
          void Promise.resolve().then(()=>send('return_trace')).catch(()=>{});
      };
      const fail=async reason=>{
        trace('held',reason);
        try {
          if(prepared && pinOf(location.href)===scope.pin) await send('return_fail',{...insertTiming,reason});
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
        traceEnabled=reply.diagnostics_v1===true;
        if(!sameScope(reply.scope,scope) || offer.binding_id!==scope.binding_id ||
           typeof offer.payload!=='string' || !offer.payload ||
           typeof offer.item_id!=='string' || !/^[A-Za-z0-9_-]{1,80}$/.test(offer.item_id) ||
           typeof offer.grant!=='string' || !/^[0-9a-f]{64}$/.test(offer.grant) ||
           spent.has(offer.item_id)) return trace('return_poll','offer_unusable');
        const hash=await hashText(offer.payload);
        if(hash!==offer.payload_sha256 || !current(token) || edits!==trustedEdit || composing)
          return trace('after_poll','payload_scope_or_edit_changed');
        const candidate=surface(scope);
        if(!sameEditor(candidate,before) || idleBlocker(candidate) || !empty(candidate.composer) ||
           !sameRows(before.rows,candidate.rows)) return trace('before_prepare','composer_or_thread_changed');
        identity={item_id:offer.item_id,grant:offer.grant,payload_sha256:hash};
        const reservation=await send('return_prepare');
        if(!reservation?.ok || reservation.prepared!==true || reservation.item_id!==offer.item_id ||
           !sameScope(reservation.scope,scope)) return trace('prepare',reservation?.error||'reply_unusable');
        prepared=true;
        spent.add(offer.item_id);
        if(spent.size>128) spent.delete(spent.values().next().value);
        record('prepare_reply');
        if(trustedEdit!==edits && lastEdit)events.trusted_edit=lastEdit;
        if(pinOf(location.href)!==scope.pin) return await fail('insert_document_changed');
        if(!active || revision!==token) return await fail('insert_'+invalidation);
        if(composing) return await fail('insert_composition_active');
        if(trustedEdit!==edits) return await fail('insert_trusted_edit_changed');
        let surfaceReason;
        const confirm=surface(scope,reason=>{surfaceReason=reason;});
        if(!confirm) return await fail('insert_'+surfaceReason);
        if(!sameEditor(confirm,before)) return await fail('insert_composer_replaced');
        const insertBlocker=idleBlocker(confirm);
        if(insertBlocker) return await fail('insert_'+insertBlocker);
        if(!empty(confirm.composer)) return await fail('insert_draft_present');
        if(!sameRows(before.rows,confirm.rows)) return await fail('insert_thread_changed');
        phase='insert';
        const baselineUsers=users(confirm.rows);
        const op=operation={...confirm,payload:lineEndings(offer.payload),users:baselineUsers,
          userIds:new Set(baselineUsers.map(row=>row.id)),
          revision:token,edits,itemId:offer.item_id,beforeInsert:geometry(confirm),record,traceEnabled,flushTrace,
          initialNodes:[...confirm.composer.childNodes],clicked:false,inserted:true};
        traceGeometry(op,'before_insert',op.beforeInsert);
        setComposer(op.composer,op.payload);
        traceGeometry(op,'after_insert',geometry(surface(scope)));
        if(reservation.record_insert_time===true) insertTiming={insert_at_ms:now()};
        flushTrace();
        phase='preflight';
        // Give the editor one turn to process input/enable its existing Send button.
        await sleep(limits.stepMs);
        const readyUntil=now()+limits.readyMs;
        let checked=check(op);
        while(!checked.button && current(token) && trustedEdit===edits && composerMatches(op.composer,op.payload) && now()<readyUntil){
          await sleep(limits.stepMs);
          checked=check(op);
        }
        if(!checked.button){
          if(checked.reason==='composer_text_mismatch') await recordMismatch(op,'preflight',checked.actual);
          return await fail('preflight_'+checked.reason);
        }
        phase='permit';
        const permit=await send('return_commit',insertTiming);
        trace('return_commit',permit?.committed===true?'committed':permit?.error||'reply_missing');
        if(!permit?.ok || permit.committed!==true || permit.item_id!==offer.item_id ||
           !sameScope(permit.scope,scope)) return await fail('permit_'+(permit?.error||'reply_unusable'));
        phase='send';
        let receipt={outcome:'not_attempted',turn_id:''};
        let sendPhase='preflight';
        try {
          // No await between the last checks and click.
          let metrics=null;
          const final=check(op,value=>{metrics=value;});
          const expired=!Number.isFinite(permit.send_before_ms) || now()>=permit.send_before_ms;
          traceGeometry(op,'before_send',metrics,expired?'send_permit_expired':final.reason);
          if(expired || now()>=permit.send_before_ms){
            receipt.reason='send_permit_expired';
          } else if(final.button!==checked.button){
            receipt.reason='send_'+(final.reason||'button_replaced');
          } else {
            sendPhase='click';
            op.clicked=true;
            record('click');
            final.button.click();
            flushTrace();
            sendPhase='receipt';
            receipt=await observeReceipt(op, permit.receipt_before_ms);
          }
          if(final.reason==='composer_text_mismatch') await recordMismatch(op,'send',final.actual);
        } catch (_) {
          receipt={outcome:op.clicked?'uncertain':'not_attempted',turn_id:'',
            reason:'send_'+sendPhase+'_exception'};
        }
        record('receipt',{reason:receipt.reason||receipt.outcome});
        if(pinOf(location.href)===scope.pin){
          phase='send_ack';
          const ack=await send('return_ack',receipt);
          if(!ack?.recorded) await fail('send_ack_'+(ack?.error||'reply_unusable'));
        }
      } catch (_) {
        await fail(phase+'_exception');
      } finally {
        cleanup(operation);
        if(events.before_cleanup)flushTrace();
        operation=null;running=false;
      }
    }
    const cancel=(reason='controller_cancelled')=>{invalidation=reason;revision++;cleanup(operation);};
    return {run,cancel,stop:(reason='controller_stopped')=>{
      active=false;cancel(reason);
      watched.forEach(type=>document.removeEventListener(type,onInput,true));
      scrollEvents.forEach(type=>document.removeEventListener(type,onScroll,true));
    }};
  }

  globalThis.BridgeHandoffReturn={create,sameScope,buildSource:()=>bridgeReturn.toString()};
})();
