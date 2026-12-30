(function bridgeReturn(){
  const {pinOf,snapshot}=globalThis.BridgeHandoff;
  const lineEndings=text=>text.replace(/\r\n?/g,'\n');
  // Match the chat's text extractor for this comparison only.
  const userTurnText=text=>lineEndings(text).replace(/\u00a0/g,' ').replace(/\n{3,}/g,'\n\n').trim();
  const sameTurnContent=(row,anchor)=>!!row && !!anchor && row.role===anchor.role &&
    typeof anchor.text==='string' && anchor.text!=='' && row.text===anchor.text;
  const uniqueTail=(rows,previous,last)=>rows.filter((row,i)=>
    sameTurnContent(row,previous) && sameTurnContent(rows[i+1],last)).length===1;
  const timing={readyMs:1500,attachmentReadyMs:15000,ackMs:55000,ackMarginMs:5000,stepMs:100};
  const sameScope=(a,b)=>a?.pin===b.pin && a.binding_id===b.binding_id &&
    a.document_id===b.document_id && a.binding_epoch===b.binding_epoch;
  const trace=(stage,reason)=>console.debug('Bridge return DOM',stage,reason);
  function visible(node){
    if(!node.isConnected || !node.getClientRects().length || node.closest('[aria-hidden="true"],[inert]')) return false;
    for(let parent=node;parent;parent=parent.parentElement){
      const style=getComputedStyle(parent);
      if(style.display==='none' || style.visibility==='hidden' || style.opacity==='0') return false;
    }
    return true;
  }
  function read(el){
    if(el.tagName==='TEXTAREA') return lineEndings(el.value);
    let text=null, responses=0;
    const accept=event=>{
      if(event.target!==el) return;
      responses++;
      if(typeof event.detail==='string') text=event.detail;
    };
    el.addEventListener('bridge-return-model-text',accept);
    try {
      el.dispatchEvent(new Event('bridge-return-read-model',{bubbles:true}));
      return responses===1 && text!==null?lineEndings(text):null;
    } finally {
      el.removeEventListener('bridge-return-model-text',accept);
    }
  }
  const empty=(el,modelText=read(el))=>modelText==='' && (el.tagName==='TEXTAREA' ||
    !el.textContent && [...el.querySelectorAll('*')].every(node=>node.matches('br,p,div')) &&
    el.querySelectorAll('br').length<=1);
  const scopeOf=el=>el.closest('[data-composer-body]') || el.closest('[class*="ComposerLayoutRoot-"]') ||
    el.closest('[data-testid="composer"],[data-testid="composer-container"]') || el.closest('form');
  const sendButtons=root=>[...root.querySelectorAll('button')].filter(button=>{
    if(!visible(button) || button.closest('form')!==root.closest('form')) return false;
    const label=(button.getAttribute('aria-label')||'').trim();
    return button.getAttribute('data-testid')==='send-button' || /^(send( message)?|отправить( сообщение)?)$/i.test(label);
  });
  const enabled=button=>!button.disabled && button.getAttribute('aria-disabled')!=='true';
  const fileMarker='data-bridge-return-file';
  const cardSelector='[class~="group/composer-attachment"],[data-testid="attachment-chip"],'+
    '[data-testid="attachment"],[data-testid*="attachment-preview"],[data-testid*="file-pill"]';
  const removeFile=/^(remove (file|attachment|image|photo)|удалить (файл|вложение|изображение|фото))(?:$|[\s:])/i;
  const uploadAction=/загрузить с компьютера|upload from (?:computer|device)|добавить фото и файлы|add photos and files/i;
  const attachmentRoot=shot=>shot.composer.closest('[class*="ComposerLayoutRoot-"]')||
    shot.composer.closest('form')||shot.root;
  const buttonLabel=node=>[node.getAttribute('aria-label'),node.innerText||node.textContent].filter(Boolean).join(' ').trim();
  function attachmentCards(root){
    const cards=[...root.querySelectorAll(cardSelector)].filter(visible);
    return cards.filter(node=>!cards.some(parent=>parent!==node && parent.contains(node)));
  }
  function matchesFilename(card,name){
    return [card,...card.querySelectorAll('[title],[alt],[aria-label],span')].some(node=>
      ['title','alt','aria-label'].some(attr=>node.getAttribute(attr)===name) ||
      node.textContent?.trim()===name);
  }
  // RETURN.FIX.01: ChatGPT may rewrite PNG/JPEG to WebP while keeping the unique
  // attempt stem (`bridge-<token>-<n>-<name>`). Card count alone is not ownership.
  const imageExt=/\.(png|jpe?g|webp)$/i;
  function attemptFileNames(name){
    const variants=[name];
    const stem=String(name||'').replace(imageExt,'');
    if(stem && stem!==name){
      for(const ext of ['png','jpg','jpeg','webp']){
        const next=stem+'.'+ext;
        if(!variants.includes(next)) variants.push(next);
      }
    }
    return variants;
  }
  function matchesAttemptFile(card,name){
    return attemptFileNames(name).some(candidate=>matchesFilename(card,candidate));
  }
  function inspectAttachments(root,names){
    const cards=attachmentCards(root);
    const matched=names.map(name=>cards.filter(card=>matchesAttemptFile(card,name)));
    const own=matched.flatMap(group=>group.length===1?group:[]);
    if(new Set(own).size!==own.length || cards.length>names.length)
      return {own:[],owned:false,ready:false,uploading:false,reason:'attachment_unexpected'};
    if(own.some(card=>card.matches('[data-state="error"],[data-status="error"]') ||
      card.querySelector('[data-state="error"],[data-status="error"],[role="alert"]') ||
      /upload failed|failed to upload|ошибка загрузки|не удалось загрузить/i.test(card.textContent||'')))
      return {own,owned:false,ready:false,uploading:false,reason:'attachment_upload_failed'};
    // B-IMG.9.6: ownership and upload progress are separate facts. Ownership is
    // exactly one card per declared name; uploading only says the card is still
    // processing. ChatGPT accepts Send while the image is still being processed,
    // so `uploading` must not be reported as a readiness failure on its own.
    const busy='[role="progressbar"],[aria-busy="true"],[class*="uploading"],[class*="animate-spin"]';
    const uploading=own.some(card=>card.matches(busy)||card.querySelector(busy));
    const owned=own.length===names.length;
    return {own,owned,uploading,ready:owned&&!uploading};
  }
  // B-IMG.9.4: facts only, no guesses. Records what the composer actually renders so the
  // next live attempt proves WHY readiness failed instead of inferring it.
  function attachmentReport(root,names){
    try {
      if(!root) return {cards:0,names:names?.length||0,items:[]};
      const all=[...root.querySelectorAll(cardSelector)].filter(visible);
      const items=all.slice(0,4).map(card=>{
        const attrs=[card,...card.querySelectorAll('[title],[alt],[aria-label],span')];
        const pick=attr=>{
          for(const node of attrs){
            const value=node.getAttribute(attr);
            if(value) return String(value).slice(0,96);
          }
          return '';
        };
        const text=(card.textContent||'').trim().slice(0,96);
        const busy='[role="progressbar"],[aria-busy="true"],[class*="uploading"],[class*="animate-spin"]';
        const matched=(names||[]).filter(name=>matchesAttemptFile(card,name));
        return {tag:card.tagName.toLowerCase(),
          title:pick('title'),alt:pick('alt'),label:pick('aria-label'),text,
          busy:card.matches(busy)||!!card.querySelector(busy),
          matched:matched.length,
          matched_index:matched.length===1?names.indexOf(matched[0]):-1};
      });
      return {cards:all.length,names:(names||[]).length,items};
    } catch (_) {
      return {cards:-1,names:names?.length||0,items:[]};
    }
  }
  function imageOffers(offer){
    if(offer.attachments===undefined) return [];
    if(!Array.isArray(offer.attachments)||offer.attachments.length>3) return null;
    return offer.attachments.every(item=>item && typeof item.name==='string' &&
      /^[^\\/:*?"<>|\x00-\x1f]{1,80}$/.test(item.name) &&
      ['image/png','image/jpeg'].includes(item.mime) && /^[a-f0-9]{64}$/.test(item.sha256) &&
      Number.isSafeInteger(item.bytes) && item.bytes>0 && item.bytes<=10*1024*1024 &&
      Number.isSafeInteger(item.parts) && item.parts>0 && item.parts<=4096)?offer.attachments:null;
  }
  async function fetchAttachment(sendChunk,slot,meta){
    const bytes=new Uint8Array(meta.bytes);
    let offset=0;
    for(let index=0;index<meta.parts;index++){
      const part=await sendChunk(slot,index);
      if(!part?.ok || part.index!==index || part.total!==meta.parts || typeof part.data!=='string')
        return {error:'attachment_chunk_failed'};
      let raw;
      try {raw=atob(part.data);} catch (_) {return {error:'attachment_chunk_decode'};}
      if(!raw.length || offset+raw.length>bytes.length) return {error:'attachment_size_mismatch'};
      for(let pos=0;pos<raw.length;pos++) bytes[offset++]=raw.charCodeAt(pos);
    }
    if(offset!==bytes.length) return {error:'attachment_size_mismatch'};
    const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
      .map(byte=>byte.toString(16).padStart(2,'0')).join('');
    return hash===meta.sha256?{bytes}:{error:'attachment_sha_mismatch'};
  }
  const acceptsImage=(input,file)=>{
    const allowed=input.accept.toLowerCase().split(',').map(value=>value.trim()).filter(Boolean);
    return !allowed.length || allowed.some(value=>value==='image/*' || value===file.type ||
      (value.startsWith('.') && file.name.toLowerCase().endsWith(value)));
  };
  const users=rows=>rows.filter(row=>row.role==='user');
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const hashText=async text=>[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text)))]
    .map(byte=>byte.toString(16).padStart(2,'0')).join('');

  const diffLimit=24;
  const textLimit=128000;
  const codePoints=text=>[...text].map(char=>char.codePointAt(0));
  function textDiff(payload,actual){
    const expected=[...payload], observed=[...actual];
    let index=0;
    while(index<expected.length && index<observed.length && expected[index]===observed[index]) index++;
    let tail=0;
    while(tail<Math.min(expected.length,observed.length)-index &&
          expected[expected.length-1-tail]===observed[observed.length-1-tail]) tail++;
    const removed=expected.length-index-tail, added=observed.length-index-tail;
    return {expected_length:expected.length,actual_length:observed.length,
      first_diff_index:index,expected_code_point:expected[index]?.codePointAt(0)??null,
      actual_code_point:observed[index]?.codePointAt(0)??null,
      removed_length:removed,added_length:added,
      removed:codePoints(expected.slice(index,index+Math.min(removed,diffLimit)).join('')),
      added:codePoints(observed.slice(index,index+Math.min(added,diffLimit)).join('')),
      diff_truncated:Math.max(removed,added)>diffLimit};
  }

  function domRegion(root,index){
    if(!root) return [];
    if(root.tagName==='TEXTAREA') return [{kind:'textarea',depth:0,offset:0,length:[...root.value].length}];
    // Approximate the rendered offset from text nodes and BRs. An element's
    // display can add a layout break, so retain neighboring nodes as well.
    let offset=0,visited=0;
    const region=[];
    function walk(node,depth){
      if(++visited>256 || depth>10 || offset>index+24 || region.length>=16) return;
      const start=offset;
      const kind=node.nodeType===3?'text':node.nodeType===1?node.tagName.toLowerCase():'other';
      if(kind==='text') offset+=[...node.data].length;
      else if(kind==='br') offset++;
      if(start<=index+24 && offset>=Math.max(0,index-24)){
        region.push({kind:/^[a-z][a-z0-9]{0,15}$/.test(kind)?kind:'other',
          depth,offset:start,length:offset-start});
      }
      for(let child=node.firstChild;child && visited<256 && region.length<16 && offset<=index+24;child=child.nextSibling)
        walk(child,depth+1);
    }
    walk(root,0);
    return region;
  }

  function captureDiff(op,stage,reason,actual,root,snapshot_reason){
    if(!op.traceEnabled || typeof actual!=='string' || actual.length>textLimit) return;
    try {
      const fields={reason,snapshot_reason,...textDiff(op.payload,actual)};
      const raw=root?.tagName==='TEXTAREA'?root.value:root?.textContent;
      fields.dom_region=domRegion(root,fields.first_diff_index);
      if(typeof raw==='string' && raw.length<=textLimit) fields.source_length=[...raw].length;
      const row=op.record(stage,fields);
      if(fields.source_length!==undefined) op.hash(row,'source_sha256',raw);
      return Promise.all([op.hash(row,'expected_sha256',op.payload),op.hash(row,'actual_sha256',actual)]);
    } catch (_) {
      // A detached or unreadable node only limits diagnostic evidence.
    }
  }

  async function recordMismatch(op,phase,{actual,snapshot_reason}){
    // Retain the existing hash wait on terminal composer refusal only.
    await captureDiff(op,'composer_mismatch',phase,actual,op.composer,snapshot_reason);
  }

  function watchMutations(node,now,options){
    let count=0,last;
    const add=records=>{if(records.length){count=Math.min(10000,count+records.length);last=now();}};
    const observer=new MutationObserver(add);
    observer.observe(node,options);
    return {
      read:()=>{add(observer.takeRecords());return {count,last};},
      stop:()=>observer.disconnect(),
    };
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
    const shot=snapshot(document,location.href,{includeDom:true,returnDelivery:true});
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
    const latest=shot.latestContent?.getBoundingClientRect();
    const latestBottom=latest?.width>0 && latest.bottom>latest.top
      ?latest.bottom-view.getBoundingClientRect().top-view.clientTop:null;
    return {scrollTop,scrollHeight,clientHeight,clientWidth,composerHeight,
      bottomGap:scrollHeight-clientHeight-scrollTop,viewportHeight:innerHeight,viewportWidth:innerWidth,latestBottom};
  }
  function traceGeometry(op,stage,metrics,reason){
    op.record(stage,{metrics,reason});
    console.debug('Bridge return geometry', {itemId:op.itemId,stage,reason,atMs:Date.now(),hidden:document.hidden,metrics});
  }
  function idleBlocker(shot,owned=null,ownUpload=false){
    if(shot.busy) return 'streaming';
    const last=shot.rows.at(-1);
    if(last?.role!=='assistant' || last.state!=='complete') return 'latest_assistant_not_complete';
    // Composer controls may live outside the <main> inspected by the watcher.
    const blockers='[data-testid="stop-button"],[data-is-streaming="true"],[aria-busy="true"],'+cardSelector;
    const root=owned?attachmentRoot(shot):shot.root;
    // B-IMG.9.6: ownership and upload progress are separate. A busy marker that wraps
    // or belongs to OUR OWN card is upload progress, which ChatGPT handles after Send.
    // Stop button, foreign cards, foreign file inputs and foreign remove buttons block.
    const ours=node=>!!owned?.some(card=>card.contains(node) || node.contains(card));
    const uploadBusy=node=>ownUpload && node.matches('[aria-busy="true"],[role="progressbar"]') && ours(node);
    const foreign=node=>!owned?.some(card=>card.contains(node));
    const rootBusy=root.matches('[aria-busy="true"]') && !(ownUpload && owned?.length);
    if(rootBusy || [...root.querySelectorAll(blockers)].some(node=>!uploadBusy(node) && foreign(node) && visible(node)) ||
       [...root.querySelectorAll('input[type="file"]')].some(node=>node.files?.length &&
         [...node.files].some(file=>!owned?.some(card=>matchesAttemptFile(card,file.name))))) return 'composer_blocker';
    const stop=/^(stop (?:generation|generating|streaming)|остановить генерацию)(?:$|[\s:])/i;
    return [...root.querySelectorAll('button[aria-label]')].some(node=>{
      const label=node.getAttribute('aria-label')||'';
      return visible(node) && (stop.test(label) || (foreign(node) && removeFile.test(label)));
    })?'composer_blocker':'';
  }

  const resultHeader=payload=>payload.match(/^<<<BRIDGE_RESULT>>>\nproject_id: [^\n]+\nchat_id: [^\n]+\ntask_id: (?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|bridge-control-[0-9a-f]{32})\nalias: [^\n]*\n/)?.[0];
  function matchesResultEnvelope(text,payload){
    // The pinned user turn can render the report body differently from the draft.
    // Recognize only the complete envelope and its exact, unique task identity.
    const header=resultHeader(payload);
    const divider='---\n';
    const footer='\n<<<END_BRIDGE_RESULT>>>';
    if(!header || !payload.startsWith(header+divider) || !payload.endsWith(footer) ||
       !text.startsWith(header) || !text.endsWith(footer)) return false;
    const body=text.slice(header.length,-footer.length);
    // The DOM extractor renders an HR as an empty line.
    const separator=body.startsWith(divider)?divider:'\n';
    return body.startsWith(separator) && !!body.slice(separator.length).trim();
  }

  function existingResult(shot,payload){
    // An existing user turn can justify withholding Send, but cannot supply a receipt.
    return shot.rows.findLast(row=>row.role==='user' && row.text?.startsWith('<<<BRIDGE_RESULT>>>') &&
      matchesResultEnvelope(lineEndings(row.text),payload));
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
    const previous=baseline.slice(dropped);
    if(prefix.some((row,index)=>row.id!==previous[index].id))
      return {turn_id,reason:'user_prefix_changed',snapshot_reason:'user_prefix_id_changed'};
    let readableAnchor=false;
    for(const [index,row] of prefix.entries()){
      const prior=previous[index];
      if(row.text===null || prior.text===null) continue;
      if(row.text!==prior.text)
        return {turn_id,reason:'user_prefix_changed',snapshot_reason:'user_prefix_text_changed'};
      readableAnchor=true;
    }
    if(prefix.length && !readableAnchor)
      return {turn_id,reason:'user_prefix_content_unproven'};
    if(last.text===null)
      return {turn_id,reason:'user_turn_content_unproven',snapshot_reason:last.contentReason};
    const text=lineEndings(last.text);
    if(text===operation.payload) return {turn_id,reason:'matched'};
    if(matchesResultEnvelope(text,operation.payload)) return {turn_id,reason:'matched_task_id'};
    return {turn_id,reason:'user_turn_text_mismatch'};
  }

  function create(scope,{request,sleep=wait,now=Date.now,limits=timing,build=()=>''}={}){
    let active=true, revision=0, running=false, operation=null, trustedEdit=0, composing=false;
    let attachmentTicket;
    let invalidation='',lastEdit;
    const spent=new Set();
    let waitEvents={};
    let waitingHint, pendingHint, retryQueued=false;
    let deliveryRetry, probeInFlight=false;
    // Send evidence stays in this document's controller. Diagnostics only use wait codes.
    let userSend=null;
    const probes=[];
    async function flushProbes(){
      if(probeInFlight || !active) return;
      probeInFlight=true;
      try {
        while(probes.length && active && pinOf(location.href)===scope.pin){
          const entry=probes[0];
          const result=await call('return_probe',{probe:entry});
          if(!result?.ok) break;
          if(probes[0]===entry) probes.shift();
        }
      } catch (_) {
        // Keep the measurements for the next tick if Native Messaging was lost.
      } finally {
        probeInFlight=false;
      }
    }
    function focusState(editor){
      try {
        return {document_focused:document.hasFocus(),
          ...(editor?{composer_focused:editor.contains(document.activeElement)}:{})};
      } catch (_) {return {};}
    }
    const noteWait=(stage,reason,shot)=>{
      waitEvents[stage]={at_ms:now(),hidden:document.hidden,reason,...focusState(shot?.composer)};
      trace(stage==='wait_dom'?'before_poll':'return_poll',reason);
    };
    const onInput=event=>{
      if(!event.isTrusted) return;
      const el=event.target;
      if (!el?.closest || !scopeOf(el)) return;
      trustedEdit++;
      lastEdit={at_ms:now(),reason:event.type};
      if(event.type==='compositionstart') composing=true;
      if(event.type==='compositionend') composing=false;
      if(event.type==='input' || event.type==='compositionend') retryIfReady();
    };
    const watched=['beforeinput','input','compositionstart','compositionend','paste','drop'];
    watched.forEach(type=>document.addEventListener(type,onInput,true));
    // B-DIAG.3 C: capture the user's own send at the gesture, before ChatGPT clears
    // the composer. `isTrusted` is the discriminator: Bridge's own Send is a
    // programmatic element.click(), which is never trusted, so it cannot arm this.
    const onUserSend=event=>{
      if(!event.isTrusted || !active) return;
      let looksLikeSend=false;
      if(event.type==='keydown'){
        if(event.key!=='Enter' || event.shiftKey || event.isComposing) return;
        looksLikeSend=!!event.target?.closest && !!scopeOf(event.target);
      }
      const shot=looksLikeSend?surface(scope):null;
      if(!looksLikeSend){
        const button=event.target?.closest?.('button');
        if(!button || !visible(button)) return;
        const probeShot=surface(scope);
        if(!probeShot || !sendButtons(probeShot.root).includes(button)) return;
        looksLikeSend=true;
      }
      const live=shot || surface(scope);
      const text=live?read(live.composer):null;
      if(text===null || text==='') return;  // empty composer is not a real send
      const last=live.rows.at(-1), previous=live.rows.at(-2);
      userSend={text:userTurnText(text),ids:new Set(live.rows.map(row=>row.id)),last,previous,
        uniqueTail:uniqueTail(live.rows,previous,last)};
      trace('user_send','captured');
      retryIfReady();
    };
    document.addEventListener('click',onUserSend,true);
    document.addEventListener('keydown',onUserSend,true);
    const current=token=>active && revision===token && pinOf(location.href)===scope.pin;
    const call=(kind,fields={})=>request({kind,scope,...fields});
    const sameEditor=(shot,op)=>shot?.composer===op.composer && shot.root===op.root && shot.main===op.main;
    const sameDraft=(shot,op)=>current(op.revision) && trustedEdit===op.edits &&
      !composing && sameEditor(shot,op) && empty(op.composer);
    function attachmentControl(token,kind){
      const op=attachmentTicket;
      const shot=op && token===op.token?surface(scope):null;
      if(!shot || !sameDraft(shot,op) || idleBlocker(shot,[]) || existingResult(shot,op.payload))
        return {error:'attachment_draft_changed'};
      const root=attachmentRoot(shot);
      const enabledVisible=node=>visible(node)&&enabled(node);
      const uploads=[...document.querySelectorAll('button,[role="menuitem"],[role="button"]')]
        .filter(node=>enabledVisible(node)&&uploadAction.test(buttonLabel(node)));
      const menuItems=uploads.filter(node=>!uploads.some(parent=>parent!==node && parent.contains(node)));
      let candidates;
      if(kind==='plus'){
        if(menuItems.length) return {error:'attachment_menu_already_open'};
        candidates=[...root.querySelectorAll('button')].filter(node=>enabledVisible(node) &&
          (node.getAttribute('data-testid')==='composer-plus-btn' ||
            /add files and more|добавить файлы и другое/i.test(buttonLabel(node))) &&
          node.getAttribute('aria-expanded')!=='true');
      } else if(kind==='upload'){
        if(!menuItems.length) return {error:'attachment_menu_pending'};
        candidates=menuItems;
      } else return {error:'attachment_control_invalid'};
      if(candidates.length!==1) return {error:'attachment_control_unverified'};
      const chosen=candidates[0], box=chosen.getBoundingClientRect();
      const x=box.x+box.width/2,y=box.y+box.height/2;
      const hit=document.elementFromPoint(x,y);
      return hit && chosen.contains(hit)?{x,y}:{error:'attachment_control_obscured'};
    }

    async function attachImages(op,images,sendChunk,openChooser){
      const resolved=[];
      for(const [slot,meta] of images.entries()){
        const result=await fetchAttachment(sendChunk,slot,meta);
        if(result.error) return result.error;
        resolved.push({meta,bytes:result.bytes});
      }
      const shot=surface(scope);
      if(!shot || !sameDraft(shot,op) || idleBlocker(shot,[])) return 'attachment_draft_changed';
      const token=crypto.randomUUID();
      const files=resolved.map(({meta,bytes},index)=>
        new File([bytes],`bridge-${token}-${index+1}-${meta.name}`,{type:meta.mime}));
      attachmentTicket={...op,token};
      const inputNodes=()=>[...document.querySelectorAll('input['+fileMarker+']')]
        .filter(node=>node.getAttribute(fileMarker)===token);
      try {
        const result=await openChooser(token);
        if(!result?.ok) return result?.error||'attachment_chooser_failed';
        const live=surface(scope);
        if(!live || !sameDraft(live,op) || idleBlocker(live,[]) || existingResult(live,op.payload))
          return 'attachment_draft_changed';
        const inputs=inputNodes();
        const input=inputs[0];
        if(inputs.length!==1 || input.type!=='file' || input.disabled || input.files?.length ||
           (!input.multiple && files.length>1) || files.some(file=>!acceptsImage(input,file)))
          return 'attachment_input_unverified';
        const transfer=new DataTransfer();
        for(const file of files) transfer.items.add(file);
        op.attachmentNames=files.map(file=>file.name);
        input.files=transfer.files;
        input.dispatchEvent(new Event('input',{bubbles:true}));
        input.dispatchEvent(new Event('change',{bubbles:true}));
      } finally {
        attachmentTicket=undefined;
        for(const input of inputNodes()) input.removeAttribute(fileMarker);
      }
      const deadline=now()+(limits.attachmentReadyMs??15000);
      let settled=false,last=null;
      do {
        const live=surface(scope);
        if(!live || !sameDraft(live,op)) return 'attachment_draft_changed';
        const state=last=inspectAttachments(attachmentRoot(live),op.attachmentNames);
        if(state.reason) return state.reason;
        // B-IMG.9.6: stop waiting at OWNERSHIP, not at upload completion. The upload
        // keeps running while the report text is inserted and Send is pressed.
        // RETURN.FIX.01: conversion or a still-processing card can hide the unique
        // name for a bounded time; wait, then fail closed if identity is unproven.
        if(state.owned && settled) return '';
        settled=state.owned;
        await sleep(limits.stepMs);
      } while(now()<deadline);
      return last?.reason || 'attachment_ownership_unconfirmed';
    }
    function check(op,probe={}){
      if(!current(op.revision)) return {reason:'document_or_stop_changed'};
      if(trustedEdit!==op.edits || composing) return {reason:'user_edit_or_composition'};
      let reason;
      const shot=surface(scope,value=>{reason=value;});
      probe.shot=shot;
      if(!shot) return {reason};
      if(!sameEditor(shot,op)) return {reason:'composer_replaced'};
      const manual=op.manualCandidate ||= existingResult(shot,op.payload);
      if(manual){
        op.record('manual_candidate',{turn_id:manual.id,reason:'manual_delivery_unconfirmed'});
        return {reason:'manual_delivery_unconfirmed'};
      }
      // B-DIAG.3: a captured user send outranks every other readiness signal. Waiting
      // cannot be replaced by a timer — only the DOM proves the turn is done.
      const pending=userSendBlocker(shot);
      if(pending){
        probe.user_send=pending;
        return {reason:pending,user_send:pending};
      }
      if(op.attachmentNames){
        const state=inspectAttachments(attachmentRoot(shot),op.attachmentNames);
        // B-IMG.9.6: ownership must be proven before Send. Upload progress is a fact
        // we report, not a gate: ChatGPT lets Send be pressed while the image is
        // still processing and finishes the upload itself.
        probe.attachment_state=state;
        if(!state.owned) return {reason:state.reason||'attachment_ownership_unconfirmed',attachment_state:state};
        reason=idleBlocker(shot,state.own,state.uploading);
      } else reason=idleBlocker(shot);
      if(reason) return {reason};
      const actual=read(op.composer);
      probe.actual=actual;
      if(actual===null) return {reason:'editor_model_unavailable'};
      if(actual!==op.payload) return {reason:'composer_text_mismatch',actual};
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
           read(op.composer)!==op.payload) return false;
        traceGeometry(op,'before_cleanup',geometry(shot));
        setComposer(op.composer,'',op.initialNodes);
        const after=surface(scope);
        traceGeometry(op,'after_cleanup',geometry(after));
        return sameEditor(after,op) && trustedEdit===op.edits && !composing && empty(op.composer);
      } catch (_) {
        // An unreadable or disconnected editor is left untouched.
        return false;
      }
    }
    function cleanupAttachments(op){
      if(!op?.attachmentNames || op.clicked) return;
      const shot=surface(scope);
      if(!sameEditor(shot,op) || trustedEdit!==op.edits || composing) return;
      const cards=attachmentCards(attachmentRoot(shot));
      for(const name of op.attachmentNames){
        const matching=cards.filter(card=>matchesAttemptFile(card,name));
        if(matching.length!==1 || !matching[0].isConnected) continue;
        const buttons=[...matching[0].querySelectorAll('button[aria-label]')].filter(node=>
          visible(node) && enabled(node) && removeFile.test(node.getAttribute('aria-label')||''));
        if(buttons.length===1) buttons[0].click();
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
    function captureView(op,stage,shot,actual,reason){
      if(!op.traceEnabled) return;
      try {
        const editor=shot?.composer;
        const composer=op.composerWatch?.read(),thread=op.threadWatch?.read();
        const editor_state=!editor?'unavailable':!sameEditor(shot,op)?'replaced':
          trustedEdit!==op.edits || composing?'user_edited':
          typeof actual==='string'?(!actual?'empty':actual===op.payload?'expected_text':'other_text'):
          receiptEditorState(shot,op);
        const row=op.record(stage,{reason,editor_state,
          ...focusState(editor||op.composer),composing,
          composer_kind:editor?.tagName==='TEXTAREA'?'textarea':editor?'contenteditable':'unavailable',
          ...(shot?{same_editor:sameEditor(shot,op),same_main:shot.main===op.main,
            turn_count:shot.rows.length,at_latest:shot.atLatest,
            latest_node_changed:shot.latestContent!==op.latestContent}:{}),
          ...(composer?{composer_mutations:composer.count,composer_mutation_at_ms:composer.last}:{}),
          ...(thread?{thread_mutations:thread.count,thread_mutation_at_ms:thread.last}:{}),
          ...(op.attachmentNames&&shot?{attachment_region:attachmentReport(attachmentRoot(shot),op.attachmentNames)}:{}),
          draft_changes:op.draftChanges||0});
        if(typeof actual==='string' && actual.length<=textLimit && trustedEdit===op.edits && !composing){
          row.text_length=actual.length;
          op.hash(row,'text_sha256',actual);
        }
      } catch (_) {
        // This capture must never affect delivery.
      }
    }

    function trackDraft(op,actual){
      if(!op.traceEnabled || typeof actual!=='string') return;
      if(op.lastDraft!==undefined && op.lastDraft!==actual) op.draftChanges=(op.draftChanges||0)+1;
      op.lastDraft=actual.length<=textLimit?actual:undefined;
    }
    async function observeReceipt(op, untilMs){
      // Wait for user-turn proof until the Bridge receipt budget, leaving
      // ackMarginMs to deliver return_ack before receipt_deadline. Never re-clicks.
      const margin=Number.isFinite(limits.ackMarginMs)?limits.ackMarginMs:5000;
      const fallback=now()+(Number.isFinite(limits.ackMs)?limits.ackMs:55000);
      const deadline=Math.max(now(), Number.isFinite(untilMs)?(untilMs-margin):fallback);
      // B-IMG.9.6: text proof and attachment proof are separate. Once the text turn is
      // pinned, give our own card the same existing attachment budget (bounded by the
      // receipt deadline, no new timer) to leave the composer. A card that never
      // leaves means the attachment is not proven: report uncertain, never re-click.
      let attachmentGrace=null;
      do {
        if(!current(op.revision)){
          if(op.traceEnabled) op.record('receipt_observation',{reason:'document_or_stop_changed',
            editor_state:'unavailable'});
          break;
        }
        let snapshot_reason;
        const shot=surface(scope,reason=>{snapshot_reason=reason;});
        const check=shot?inspectTurn(shot,op):{reason:'snapshot_unavailable',snapshot_reason};
        const matched=check.reason==='matched' || check.reason==='matched_task_id';
        if(op.traceEnabled){
          const editor_state=receiptEditorState(shot,op);
          op.record('receipt_observation',{...check,editor_state,...focusState(shot?.composer)});
          if(check.turn_id && !matched) op.record('receipt_rejection',{...check,editor_state,...focusState(shot?.composer)});
          if(!op.receiptDiff && ['matched_task_id','user_turn_text_mismatch'].includes(check.reason)){
            const latest=shot.rows.at(-1);
            const header=resultHeader(op.payload);
            if(header && latest.id===check.turn_id && latest.text?.startsWith(header)){
              op.receiptDiff=true;
              captureDiff(op,'receipt_mismatch',check.reason,lineEndings(latest.text),shot.latestContent);
            }
          }
          if(check.turn_id && !op.observedUserTurn){
            op.observedUserTurn=true;
            op.record('receipt_user_turn',{...check,editor_state,...focusState(shot?.composer)});
            captureView(op,'receipt_view',shot);
            if(!matched && now()+limits.stepMs<deadline) op.flushTrace();
          }
        }
        if(matched){
          // B-IMG.9.6: text delivery is proven by the pinned user turn (inspectTurn).
          // The attachment's delivery is proven by our card leaving the composer with
          // the message we sent. A card may still be animating out right after the
          // click, so keep observing within the SAME deadline instead of deciding
          // immediately; only a card that never leaves is reported as uncertain.
          if(op.attachmentNames && shot){
            const left=attachmentCards(attachmentRoot(shot)).filter(card=>
              op.attachmentNames.some(name=>matchesAttemptFile(card,name)));
            const proof=left.length?'still_in_composer':'left_with_message';
            if(op.traceEnabled && op.attachmentProof!==proof){
              op.attachmentProof=proof;
              op.record('receipt_attachment',{reason:proof,
                attachment_region:attachmentReport(attachmentRoot(shot),op.attachmentNames)});
            }
            if(left.length){
              // Bounded by the existing attachment limit AND the receipt deadline.
              // No new timer, and never a second click.
              if(attachmentGrace===null)
                attachmentGrace=Math.min(now()+(limits.attachmentReadyMs??15000),deadline);
              if(now()<attachmentGrace && current(op.revision)){
                await sleep(limits.stepMs);
                continue;
              }
              return {outcome:'uncertain',turn_id:check.turn_id,
                reason:'send_attachment_still_in_composer'};
            }
          }
          return {outcome:'sent',turn_id:check.turn_id};
        }
        await sleep(limits.stepMs);
      } while(now()<deadline);
      return {outcome:'uncertain',turn_id:'',reason:current(op.revision)?'send_receipt_timeout':'send_document_or_stop_changed'};
    }
    function userTurnAfterTail(rows){
      const index=rows.findLastIndex(row=>row.role==='user');
      if(index<1) return false;
      const turn=rows[index], prior=rows[index-1], {last,previous}=userSend;
      if(!userSend.text || turn.text===null || userTurnText(turn.text)!==userSend.text ||
        userSend.ids.has(turn.id)) return false;
      if(prior.id===last.id) return prior.role===last.role &&
        (last.state==='in_progress' || last.text===null || prior.text===last.text);
      // On remount, two consecutive turn contents identify the old tail without IDs.
      // Prepending older history cannot advance that tail. Ambiguity stays held.
      return !rows.some(row=>row.id===last.id) && userSend.uniqueTail &&
        sameTurnContent(rows[index-2],previous) && sameTurnContent(prior,last) &&
        uniqueTail(rows,previous,last);
    }
    function userSendBlocker(shot){
      if(!userSend || !shot) return '';
      if(!userTurnAfterTail(shot.rows)) return 'user_turn_pending';
      const busy=idleBlocker(shot);
      if(busy) return 'user_generation_pending';
      if(!empty(shot.composer)) return 'user_generation_pending';
      userSend=null;  // proven resolved: safe to deliver the waiting result
      return '';
    }
    function editorBlocker(shot){
      // B-DIAG.3 C+A: the user's own send outranks every other signal, so the most
      // specific reason wins. A user turn with no answer yet is reported as
      // user_turn_pending / user_generation_pending, not as a generic assistant state.
      const pending=userSendBlocker(shot);
      if(pending) return pending;
      const blocker=idleBlocker(shot);
      if(blocker) return blocker;
      const draft=read(shot.composer);
      if(draft===null) return 'editor_model_unavailable';
      return !empty(shot.composer,draft) || composing?'draft_or_composition':'';
    }
    function retryIfReady(){
      if(!waitingHint || !active || running || retryQueued) return;
      retryQueued=true;
      queueMicrotask(()=>{
        retryQueued=false;
        if(!waitingHint || !active || running) return;
        const shot=surface(scope);
        if(shot && !editorBlocker(shot)) void run({...waitingHint,trigger:'editor_ready'});
      });
    }
    async function run(hint){
      if(!active || !scope.binding_id || !scope.document_id || (hint?.item_id && spent.has(hint.item_id))) return;
      if(running){
        if(hint?.trigger==='native') pendingHint=hint;
        return;
      }
      running=true;
      clearTimeout(deliveryRetry);deliveryRetry=null;
      // Keep the durable item identity and original signal timestamps if the alarm also fires.
      if(waitingHint?.item_id && !hint?.item_id) hint={...waitingHint,trigger:hint?.trigger||waitingHint.trigger};
      waitingHint=null;
      const started=now();
      const reportProbe=(reason,item_id=hint?.item_id)=>{
        if(!hint || pinOf(location.href)!==scope.pin) return;
        const fields={trigger:hint.trigger,reason,at_ms:now(),started_at_ms:started,hidden:document.hidden,
          notification_at_ms:hint.notification_at_ms,worker_at_ms:hint.worker_at_ms,
          document_at_ms:hint.document_at_ms ?? hint.received_at_ms,...(item_id?{item_id}:{})};
        probes.push(fields);
        if(probes.length>16) probes.shift();
        void flushProbes();
      };
      const blocked=(stage,reason,shot)=>{
        if(stage==='wait_dom' && hint) waitingHint=hint;
        noteWait(stage,reason,shot);
        reportProbe(reason);
      };
      const token=revision, edits=trustedEdit;
      let identity, insertTiming={}, prepared=false, phase='poll';
      let traceEnabled=false;
      let attemptStarted;
      const events={};
      const hashes=new Set();
      const byText=new Map();
      const record=(stage,fields={})=>events[stage]={at_ms:now(),hidden:document.hidden,
        ...(attemptStarted===undefined?{}:{attempt_started_ms:attemptStarted}),...focusState(operation?.composer),...fields};
      const hash=(row,key,value)=>{
        let digest=byText.get(value);
        if(!digest){
          digest=Promise.resolve().then(()=>hashText(value));
          if(byText.size<8) byText.set(value,digest);
        }
        const job=digest.then(value=>{row[key]=value;}).catch(()=>{});
        hashes.add(job);
        void job.then(()=>hashes.delete(job));
        return job;
      };
      const send=(kind,fields={})=>call(kind,{...identity,...fields,
        ...(traceEnabled?{diagnostics:{build:build(),events:{...events}}}:{})});
      const flushTrace=()=>{
        if(traceEnabled && prepared && pinOf(location.href)===scope.pin)
          void Promise.resolve().then(()=>send('return_trace')).catch(()=>{});
      };
      const fail=async reason=>{
        trace('held',reason);
        if(traceEnabled) record('failure',{reason});
        try {
          if(prepared && pinOf(location.href)===scope.pin){
            const result=await send('return_fail',{...insertTiming,reason});
            if(result?.ok && result.recorded && result.deferred===true){
              spent.delete(identity.item_id);
              if(hint && current(token)) waitingHint=hint;
            }
          }
        } catch (_) {
          // The durable reservation still prevents another insertion.
        }
      };
      try {
        const before=surface(scope,reason=>blocked('wait_dom',reason));
        if(!before) return;
        const isolated=before.rows.findLast(row=>row.contentReason);
        if(isolated) waitEvents.turn_isolation={at_ms:now(),hidden:document.hidden,
          reason:isolated.contentReason,turn_id:isolated.id,role:isolated.role};
        const blocker=editorBlocker(before);
        if(blocker) return blocked('wait_dom',blocker,before);
        reportProbe('poll_started');
        const reply=await call('return_poll',{insert_guard:true,
          ...(Object.keys(waitEvents).length?{diagnostics:{build:build(),events:waitEvents}}:{})});
        const offer=reply?.offer;
        if(!reply?.ok || !offer){
          const reason=reply?.error||'no_offer';
          if(hint?.item_id && current(token) && (hint.retries||0)<3 &&
             ['return_bridge_busy','return_connection_lost','native_timeout'].includes(reason)){
            deliveryRetry=setTimeout(()=>void run({...hint,retries:(hint.retries||0)+1}),1000);
          }
          return blocked('wait_poll',reason,before);
        }
        reportProbe('offer_received',offer.item_id);
        const isolation=waitEvents.turn_isolation;
        waitEvents={};
        phase='prepare';
        traceEnabled=reply.diagnostics_v1===true;
        if(!sameScope(reply.scope,scope) || offer.binding_id!==scope.binding_id ||
           offer.binding_epoch!==scope.binding_epoch ||
           typeof offer.payload!=='string' || !offer.payload ||
           typeof offer.item_id!=='string' || !/^[A-Za-z0-9_-]{1,80}$/.test(offer.item_id) ||
           typeof offer.grant!=='string' || !/^[0-9a-f]{64}$/.test(offer.grant) ||
           spent.has(offer.item_id)){
          trace('return_poll','offer_unusable');
          return reportProbe('offer_unusable');
        }
        const payloadHash=await hashText(offer.payload);
        if(payloadHash!==offer.payload_sha256 || !current(token))
          return reportProbe('payload_scope_or_edit_changed');
        if(edits!==trustedEdit || composing)
          return blocked('wait_dom','payload_scope_or_edit_changed',before);
        if(traceEnabled) byText.set(offer.payload,Promise.resolve(payloadHash));
        const candidate=surface(scope);
        if(!sameEditor(candidate,before))
          return blocked('wait_dom','composer_unavailable_or_busy',candidate);
        const userSendPending=userSendBlocker(candidate);
        if(userSendPending) return blocked('wait_dom',userSendPending,candidate);
        if(idleBlocker(candidate) || !empty(candidate.composer))
          return blocked('wait_dom','composer_unavailable_or_busy',candidate);
        const payload=lineEndings(offer.payload);
        const manualBeforePrepare=existingResult(candidate,payload);
        identity={item_id:offer.item_id,grant:offer.grant,payload_sha256:payloadHash};
        if(traceEnabled){
          attemptStarted=now();
          record('payload',{text_length:offer.payload.length,text_sha256:payloadHash,
            ...focusState(candidate.composer)});
          if(isolation) events.turn_isolation=isolation;
        }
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
        const manual=manualBeforePrepare || existingResult(confirm,payload);
        if(manual){
          record('manual_candidate',{turn_id:manual.id,reason:'manual_delivery_unconfirmed'});
          return await fail('manual_delivery_unconfirmed');
        }
        const insertBlocker=userSendBlocker(confirm)||idleBlocker(confirm);
        if(insertBlocker) return await fail('insert_'+insertBlocker);
        if(!empty(confirm.composer)) return await fail('insert_draft_present');
        const images=imageOffers(offer);
        if(!images) return await fail('insert_attachment_offer_invalid');
        phase=images.length?'attachment':'insert';
        const op=operation={composer:confirm.composer,root:confirm.root,main:confirm.main,
          payload,revision:token,edits,itemId:offer.item_id,record,traceEnabled,flushTrace,
          userIds:new Set(users(confirm.rows).map(row=>row.id)),
           initialNodes:[...confirm.composer.childNodes],clicked:false,inserted:false,hash};
        if(images.length){
          const error=await attachImages(op,images,
            (attachment,index)=>current(token)&&trustedEdit===edits&&!composing?
              call('return_chunk',{...identity,attachment,index}):null,
            token=>call('return_attachment_chooser',{...identity,token}));
          if(error) return await fail('insert_'+(error.startsWith('attachment_')?error:'attachment_'+error));
          // B-IMG.9.6: ownership of the card is what must be settled here. ChatGPT
          // finishes processing a multi-MiB image after Send, so upload progress is
          // not a precondition. The readiness window below still observes Send.
          const ownedDeadline=now()+(limits.attachmentReadyMs??15000);
          let live=null,state=null;
          do {
            if(!current(token) || trustedEdit!==edits || composing)
              return await fail('insert_attachment_draft_changed');
            live=surface(scope);
            if(!live || !sameDraft(live,op)) return await fail('insert_attachment_draft_changed');
            state=inspectAttachments(attachmentRoot(live),op.attachmentNames);
            if(state.reason) return await fail('insert_'+state.reason);
            if(state.owned && !idleBlocker(live,state.own,state.uploading)) break;
            await sleep(limits.stepMs);
          } while(now()<ownedDeadline);
          if(!state?.owned) return await fail('insert_'+(state?.reason||'attachment_ownership_unconfirmed'));
          const blocked=idleBlocker(live,state.own,state.uploading);
          if(blocked) return await fail(blocked==='composer_blocker'?'insert_attachment_not_ready':'insert_'+blocked);
          if(existingResult(live,payload)) return await fail('manual_delivery_unconfirmed');
        }
        phase='insert';
        if(traceEnabled){
          try {
            op.composerWatch=watchMutations(op.composer,now,{childList:true,characterData:true,subtree:true});
            op.threadWatch=watchMutations(op.main,now,{childList:true,subtree:true});
          } catch (_) {
            // Mutation counts are optional.
          }
          captureView(op,'insert_view_before',confirm,'');
        }
        traceGeometry(op,'before_insert',geometry(confirm));
        op.inserted=true;
        setComposer(op.composer,op.payload);
        const after=surface(scope);
        traceGeometry(op,'after_insert',geometry(after));
        if(traceEnabled && sameEditor(after,op) && trustedEdit===edits && !composing){
          try {
            const actual=read(op.composer);
            trackDraft(op,actual);
            captureView(op,'insert_view_after',after,actual);
          } catch (_) {
            captureView(op,'insert_view_after',after,undefined,'composer_unreadable');
          }
        } else captureView(op,'insert_view_after',after);
        if(reservation.record_insert_time===true) insertTiming={insert_at_ms:now()};
        flushTrace();
        phase='preflight';
        // Give the editor one turn to process input/enable its existing Send button.
        await sleep(limits.stepMs);
        let probe={};
        let checked=check(op,probe);
        trackDraft(op,probe.actual);
        // B-IMG.9.6: while our OWN image is still processing, Send may need longer than
        // the normal preflight window to become usable. Bound that wait by the existing
        // attachment limit instead of the short one; no new timer is introduced.
        const readyMs=op.attachmentNames?
          Math.max(limits.readyMs,limits.attachmentReadyMs??15000):limits.readyMs;
        const readyUntil=now()+readyMs;
        captureView(op,'preflight_first',probe.shot,probe.actual,checked.reason);
        while(!checked.button && current(token) && trustedEdit===edits && read(op.composer)===op.payload && now()<readyUntil){
          // Foreign cards and failed uploads stay fail-closed. Temporary loss of the
          // unique name during processing/conversion may recover inside this bound.
          if(['attachment_unexpected','attachment_upload_failed'].includes(checked.reason) ||
             ['attachment_unexpected','attachment_upload_failed'].includes(checked.attachment_state?.reason))
            break;
          await sleep(limits.stepMs);
          probe={};
          checked=check(op,probe);
          trackDraft(op,probe.actual);
        }
        captureView(op,'preflight_last',probe.shot,probe.actual,checked.reason);
        if(traceEnabled && probe.actual===op.payload && op.composer.tagName!=='TEXTAREA'){
          const rendered=lineEndings(op.composer.innerText);
          if(rendered!==op.payload) captureDiff(op,'composer_layout_difference','composer_model_matches',rendered,op.composer);
        }
        if(!checked.button){
          if(checked.reason==='composer_text_mismatch') await recordMismatch(op,'preflight',checked);
          const reason='preflight_'+checked.reason;
          if(current(token) && ['streaming','latest_assistant_not_complete','composer_blocker'].includes(checked.reason)
             && !cleanup(op)) return await fail('preflight_draft_cleanup_unverified');
          return await fail(reason);
        }
        phase='permit';
        if(traceEnabled) record('permit_request');
        const permit=await send('return_commit',insertTiming);
        trace('return_commit',permit?.committed===true?'committed':permit?.error||'reply_missing');
        if(traceEnabled){
          record('permit_reply',{reason:permit?.committed===true?'committed':permit?.error||'reply_missing'});
          for(const boundary of ['commit_durable','commit_http_ready','native_http_received',
            'native_frame_ready','worker_native_received','worker_reply_ready']){
            const at=permit?.commit_trace_ms?.[boundary];
            if(Number.isSafeInteger(at) && at>0) events[boundary]={at_ms:at};
          }
        }
        if(!permit?.ok || permit.committed!==true || permit.item_id!==offer.item_id ||
           !sameScope(permit.scope,scope)) return await fail('permit_'+(permit?.error||'reply_unusable'));
        phase='send';
        let receipt={outcome:'not_attempted',turn_id:''};
        let sendPhase='preflight';
        try {
          // No await between the last checks and click.
          const sendProbe={};
          const final=check(op,sendProbe);
          const expired=!Number.isFinite(permit.send_before_ms) || now()>=permit.send_before_ms;
          traceGeometry(op,'before_send',geometry(sendProbe.shot),expired?'send_permit_expired':final.reason);
          trackDraft(op,sendProbe.actual);
          captureView(op,'send_view',sendProbe.shot,sendProbe.actual,expired?'send_permit_expired':final.reason);
          if(expired || now()>=permit.send_before_ms){
            receipt.reason='send_permit_expired';
          } else if(final.button!==checked.button){
            receipt.reason='send_'+(final.reason||'button_replaced');
          } else {
            sendPhase='click';
            op.users=users(sendProbe.shot.rows);
            for(const row of op.users) op.userIds.add(row.id);
            op.clicked=true;
            record('click');
            final.button.click();
            flushTrace();
            sendPhase='receipt';
            receipt=await observeReceipt(op, permit.receipt_before_ms);
          }
          if(final.reason==='composer_text_mismatch') await recordMismatch(op,'send',final);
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
        if(phase==='poll') blocked('wait_poll','poll_request_failed');
        await fail(phase+'_exception');
      } finally {
        cleanup(operation);
        cleanupAttachments(operation);
        operation?.composerWatch?.stop();
        operation?.threadWatch?.stop();
        if(events.before_cleanup)flushTrace();
        if(prepared && hashes.size) void Promise.all([...hashes]).then(flushTrace).catch(()=>{});
        operation=null;running=false;
        const next=pendingHint;
        pendingHint=null;
        if(next && next.item_id!==waitingHint?.item_id) void run(next);
        else if(waitingHint) retryIfReady();
      }
    }
    const cancel=(reason='controller_cancelled')=>{
      invalidation=reason;revision++;waitingHint=null;pendingHint=null;
      // STOP/rebind/document change invalidates the captured evidence.
      userSend=null;
      clearTimeout(deliveryRetry);deliveryRetry=null;probes.length=0;
      cleanup(operation);cleanupAttachments(operation);
    };
    return {run,retryIfReady,attachmentControl,cancel,stop:(reason='controller_stopped')=>{
      active=false;cancel(reason);
      watched.forEach(type=>document.removeEventListener(type,onInput,true));
      document.removeEventListener('click',onUserSend,true);
      document.removeEventListener('keydown',onUserSend,true);
    }};
  }

  globalThis.BridgeHandoffReturn={create,sameScope,buildSource:()=>bridgeReturn.toString()};
})();
