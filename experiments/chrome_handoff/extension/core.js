/* Strict experiment: an explicit native streaming -> complete transition is required. */
(function bridgeCore(root) {
  // Mirrors command_format.py. Markers inside prose are not delimiters.
  const CURSOR_TASK_START='<<<CURSOR_TASK>>>', CURSOR_TASK_END='<<<END_CURSOR_TASK>>>';
  const blocks=new Map([['@bridge','@endbridge'],[CURSOR_TASK_START,CURSOR_TASK_END]]);
  const footers=new Set(blocks.values());
  const fenceLine=/^ {0,3}(`{3,}|~{3,})(.*)$/;
  const codeOrQuote=/^(?: {4}| {0,3}[\t>])/;
  const missing={body:null,incomplete:false};
  const invalid=reason=>({body:null,incomplete:reason==='marker_incomplete',reason});
  function payload(text, requiresTarget) {
    const lines=text.split('\n');
    const first=lines[0].trim();
    // Keep parity with command_format.py: local bridge: controls need no executor target.
    if(/^bridge:\s*\S+/i.test(first) && lines.slice(1).every(line=>!line.trim()))
      return {body:text.trim(),incomplete:false};
    const target=/^target:[ \t]*([A-Za-z0-9][A-Za-z0-9_.-]{0,63})[ \t]*$/i.exec(first);
    if(!target && (requiresTarget || /^target:/i.test(first))) return missing;
    const metadata=new Map();
    let i=target?1:0;
    while(i<lines.length){
      if(!lines[i].trim()) { i++; continue; }
      const field=/^(model|mode|session):(.*)$/i.exec(lines[i].trim());
      if(!field) break;
      const key=field[1].toLowerCase(), value=field[2].trim();
      if(!value||metadata.has(key)) return missing;
      metadata.set(key,value); i++;
    }
    const model=metadata.get('model'), mode=metadata.get('mode')?.toLowerCase(), session=metadata.get('session');
    if(model&&!/^[A-Za-z0-9][A-Za-z0-9._\[\]=,+-]{0,127}$/.test(model)) return missing;
    if((mode||session)&&(!target||(mode!=='ask'&&mode!=='agent'))) return missing;
    if(session&&(mode!=='agent'||!/^[A-Za-z0-9_-]{1,128}$/.test(session)||session.toLowerCase()==='new')) return missing;
    if(mode==='agent'&&!session) return missing;
    const body=lines.slice(i).join('\n').trim();
    return body?{body,incomplete:false}:missing;
  }
  function scanCommand(text) {
    const s=String(text??''), lines=s.split(/\r?\n/);
    const cursorHeader=lines[0].toLowerCase()==='@cursor';
    let fence;
    const markers=[];
    for(const [index,line] of lines.entries()){
      const match=fenceLine.exec(line);
      if(fence){
        if(match && match[1][0]===fence[0] && match[1].length>=fence.length && !match[2].trim())
          fence=null;
        continue;
      }
      if(match){fence=match[1];continue;}
      if(codeOrQuote.test(line)) continue;
      const trimmed=line.trim();
      const marker=trimmed.startsWith('@')?trimmed.toLowerCase():trimmed;
      if(blocks.has(marker)||footers.has(marker)) markers.push([marker,index]);
    }
    if(markers.filter(([marker])=>blocks.has(marker)).length+Number(cursorHeader)>1)
      return invalid('marker_ambiguous');
    if(markers.length){
      const [marker,begin]=markers[0];
      if(cursorHeader||!blocks.has(marker)) return invalid('marker_invalid');
      if(markers.length===1) return invalid('marker_incomplete');
      if(markers.length!==2||markers[1][0]!==blocks.get(marker)) return invalid('marker_invalid');
      return payload(lines.slice(begin+1,markers[1][1]).join('\n').trim(),marker==='@bridge');
    }
    const compact=s.trim();
    if(!codeOrQuote.test(lines.find(line=>line.trim())||'') &&
       compact.startsWith(CURSOR_TASK_START)&&compact.endsWith(CURSOR_TASK_END)){
      if(compact.split(CURSOR_TASK_START).length!==2||compact.split(CURSOR_TASK_END).length!==2) return missing;
      return payload(compact.slice(CURSOR_TASK_START.length,-CURSOR_TASK_END.length).trim(),false);
    }
    const m=/^@cursor\r?\n([\s\S]+)$/i.exec(s);
    return m&&m[1].trim()&&!/^@[A-Za-z]/m.test(m[1])?{body:m[1],incomplete:false}:missing;
  }
  const addressedBody=text=>scanCommand(text).body;
  const pinOf = value => {
    try {
      const u = new URL(value);
      // The project identifies the container. Only the canonical conversation UUID is pinned.
      if (u.origin !== 'https://chatgpt.com' || u.username || u.password) return null;
      const match = u.pathname.match(/^(?:\/g\/g-p-[A-Za-z0-9_-]+)?\/c\/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\/?$/);
      return match ? match[1].toLowerCase() : null;
    } catch (_) { return null; }
  };
  class Tracker {
    // Matches the worker's witness window. A proof older than this is not a proof.
    static WITNESS_TTL_MS = 10*60*1000;
    constructor(pin) { this.pin=pin; this.seen=new Set(); this.started=new Set(); this.pending=new Map(); this.awaitingMarkup=null; this.anchor=null; this.blocked=false; this.lastNote=null; this.witnessed=new Map(); }
    // Witness entries are {id, at}. A bare id list keeps the previous behaviour and is
    // treated as freshly observed at seed time.
    seed(s, witnessed, now) {
      if (!s || s.ok!==true) throw Error((s && s.reason) || 'baseline_or_DOM_unproven');
      if (s.pin!==this.pin) throw Error('pin_mismatch');
      if (!s.rows.length) throw Error('no_turns');
      // Everything already on screen is baseline, including a reply that is still streaming
      // and rows mounted while the reader is away from the bottom. None of them is a command.
      // Exception: a response this observer already saw streaming before it was re-injected.
      // That proof is scoped by the worker to tab/document/chat/binding/epoch, so a carried
      // id can only recover the current tail, never earlier history.
      const stamp=Number.isFinite(now)?now:Date.now();
      const carried=new Map();
      for(const item of Array.isArray(witnessed)?witnessed:[]){
        if(typeof item==='string' && item) carried.set(item,stamp);
        else if(item && typeof item.id==='string' && item.id)
          carried.set(item.id,Number.isFinite(item.at)?item.at:stamp);
      }
      this.seen=new Set(s.rows.map(r=>r.id).filter(id=>id!==s.rows.at(-1).id || !carried.has(id)));
      this.started.clear();
      this.pending.clear();
      this.awaitingMarkup=null;
      this.witnessed=carried;
      this.anchor=s.rows.at(-1).id; this.blocked=false;
    }
    // A witness stays usable only inside the window the worker also enforces.
    witnessedAt(id, now) {
      const at=this.witnessed.get(id);
      if(!Number.isFinite(at)) return null;
      return now-at<=Tracker.WITNESS_TTL_MS?at:null;
    }
    update(s, now, trace) {
      // A virtualized thread unmounts the anchor, and layout moves the scroll gap.
      // That is not a reordered conversation. Keep watching and do not emit history.
      // Decision traces contain IDs and structural details only.
      const note=(reason,extra)=>{
        this.lastNote={reason,at:now,...extra};
        trace?.push(this.lastNote);      };
      if (!s || s.ok!==true || s.pin!==this.pin) { note('snapshot_unproven',{detail:s&&s.reason}); return []; }
      const events=[];
      const latestAssistant=s.rows.findLast(r=>r.role==='assistant')?.id;
      const tail=s.rows.at(-1)?.id;
      if(this.awaitingMarkup && this.awaitingMarkup!==tail) {
        this.seen.add(this.awaitingMarkup);
        this.started.delete(this.awaitingMarkup);
        this.pending.delete(this.awaitingMarkup);
        this.awaitingMarkup=null;
      }
      for(const r of s.rows) {
        if(this.seen.has(r.id)) continue;
        if(r.role!=='assistant') { this.seen.add(r.id); continue; }
        // Only a live transition seen here may finish behind a newer row.
        // An inherited witness is provisional until the final stable scan.
        if(r.id!==tail && !this.started.has(r.id)){
          this.seen.add(r.id); this.pending.delete(r.id); this.witnessed.delete(r.id);
          note('no_streaming_seen',{id:r.id}); continue;
        }
        // A new in_progress turn is itself proof of live streaming. Do not require the
        // global Stop/busy flag: ChatGPT can show data-talvt-turn-state=in_progress while
        // the Stop control is briefly absent, and that used to skip started → no emit.
        if(r.state==='in_progress') {
          this.started.add(r.id);
          if(r.contentReason) this.pending.delete(r.id);
          note(r.contentReason?'snapshot_unproven':'streaming',
            {id:r.id,busy:!!s.busy,...(r.contentReason?{detail:r.contentReason}:{})});
          continue;
        }
        if(r.state!=='complete') { note('state_pending',{id:r.id,state:r.state,busy:!!s.busy}); continue; }
        if(r.contentReason) {
          this.pending.delete(r.id);
          // A complete row without observed streaming is history even if its text is unavailable.
          if(!this.started.has(r.id)) this.seen.add(r.id);
          note('snapshot_unproven',{id:r.id,detail:r.contentReason});
          continue;
        }
        // Per-turn complete is the source of truth. A lingering "Stop …" tip elsewhere on
        // the page must not keep busy=true and block capture after generation ends.
        const witnessedAt=this.witnessedAt(r.id,now);
        if(!this.started.has(r.id) && witnessedAt===null) { this.seen.add(r.id); note('no_streaming_seen',{id:r.id}); continue; }
        const prior=this.pending.get(r.id);
        if(!prior || prior.text!==r.text) { this.pending.set(r.id,{text:r.text,at:now}); note('stabilizing',{id:r.id}); continue; }
        if(now-prior.at<300) { note('stabilizing_wait',{id:r.id}); continue; }
        const command=scanCommand(r.text);
        const markerOk=command.body!==null;
        if(command.incomplete && r.id===latestAssistant){
          // A footer can mount after complete. Keep waiting only for this latest turn.
          const dom=s.latestAssistantDom;
          note('marker_incomplete',{id:r.id,detail:footerDom(dom?.id===r.id?dom.content:null)});
          continue;
        }
        // ChatGPT can replace the last turn's markup after it reports complete.
        // Keep only this live turn eligible, and require the new text to stabilize.
        if(!markerOk && !command.reason && r.id===tail) {
          this.awaitingMarkup=r.id;
          note('marker_missing',{id:r.id});
          continue;
        }
        if(this.awaitingMarkup===r.id) this.awaitingMarkup=null;
        this.seen.add(r.id); this.started.delete(r.id); this.pending.delete(r.id);
        // A witnessed row can legitimately be the anchor: it was already on screen when the
        // observer was re-injected, but this observer saw it stream before that.
        const witnessedHere=this.witnessedAt(r.id,now)!==null;
        this.witnessed.delete(r.id);
        if(this.anchor && markerOk && (this.anchor!==r.id || witnessedHere)) {
          note('emitted',{id:r.id});
          events.push({chat_id:this.pin,response_id:r.id,text:r.text,complete:true,
            anchor_id:this.anchor,transition:'streaming_to_complete',completed_at_ms:prior.at});
        }
        else if(this.anchor===r.id) note('is_baseline_anchor',{id:r.id});
        else if(!markerOk && !command.incomplete) note(command.reason||'marker_missing',{id:r.id});
        else note('anchor_unset',{id:r.id});
      }
      return events;
    }
  }
  const fail=(reason,detail)=>detail?{ok:false,reason,detail}:{ok:false,reason};
  const diagnosticTags=new Set(['P','PRE','CODE','BLOCKQUOTE','DIV','SPAN','A','EM','STRONG','UL','OL','LI','TABLE','TR','TD']);
  function footerDom(root){
    if(!root) return 'unavailable';
    // Sample only the tail of this turn. Raw text is transient and never leaves this function.
    const walker=root.ownerDocument.createTreeWalker(root,4); // SHOW_TEXT
    let node=root;
    while(node.lastChild) node=node.lastChild;
    walker.currentNode=node;
    const pieces=[];
    let budget=4096;
    for(; node && budget && pieces.length<96;node=walker.previousNode()){
      if(node.nodeType!==3 || !node.nodeValue) continue;
      const text=node.nodeValue.slice(-budget);
      pieces.unshift({node,text});
      budget-=text.length;
    }
    const path=piece=>{
      const tags=[];
      for(let el=piece?.node.parentElement;el && el!==root && tags.length<6;el=el.parentElement)
        tags.push(diagnosticTags.has(el.tagName)?el.tagName:'OTHER');
      return tags.join('/')||'ROOT';
    };
    const text=pieces.map(piece=>piece.text).join('');
    const marker=[...text.matchAll(/@endbridge|<<<END_CURSOR_TASK>>>/gi)].at(-1);
    if(!marker) return 'tail '+path(pieces.at(-1));
    let offset=0;
    let first,last,before=0,after=0;
    const end=marker.index+marker[0].length;
    for(const piece of pieces){
      const next=offset+piece.text.length;
      if(marker.index>=offset && marker.index<next){
        first=piece;
        before=Number(/\S/.test(piece.text.slice(0,marker.index-offset).split(/\r?\n/).at(-1)));
      }
      if(end>offset && end<=next){
        last=piece;
        after=Number(/\S/.test(piece.text.slice(end-offset).split(/\r?\n/)[0]));
        break;
      }
      offset=next;
    }
    return `footer ${path(first)}${last!==first?' '+path(last):''} before=${before} after=${after}`;
  }
  // ChatGPT renders each markdown block as its own element. textContent concatenates
  // siblings without breaks, so "@cursor" + next <p> becomes "@cursorDo X" and the
  // legacy header regex fails; CURSOR_TASK fences lose line boundaries the same way.
  // Walk the visible message DOM and restore newlines at block/BR/pre boundaries.
  // Buttons (Copy code, etc.) stay out of the captured text.
  const BLOCK_TAGS=new Set(['P','DIV','LI','UL','OL','PRE','H1','H2','H3','H4','H5','H6',
    'TR','TABLE','THEAD','TBODY','BLOCKQUOTE','SECTION','ARTICLE','HEADER','FOOTER',
    'FIGURE','FIGCAPTION','HR']);
  function extractMessageText(root, {protectCommands=false}={}) {
    if(!root) return '';
    const parts=[];
    const pushBreak=()=>{ if(!parts.length) return; if(!parts[parts.length-1].endsWith('\n')) parts.push('\n'); };
    const walk=(node, inPre)=>{
      if(!node) return;
      if(node.nodeType===3) { // text
        const value=node.nodeValue||'';
        if(value) parts.push(inPre?value:value.replace(/\u00a0/g,' '));
        return;
      }
      if(node.nodeType!==1) return;
      const el=node;
      const tag=el.tagName;
      if(tag==='SCRIPT'||tag==='STYLE'||tag==='NOSCRIPT'||tag==='SVG'||tag==='IMG') return;
      if(el.getAttribute('aria-hidden')==='true'||el.hasAttribute('inert')) return;
      if(el.matches && el.matches('button, [role="button"], [data-testid*="copy"]')) return;
      if(tag==='BR') { parts.push('\n'); return; }
      if(tag==='HR') { pushBreak(); parts.push('\n'); return; }
      const nextPre=inPre || tag==='PRE' || (tag==='CODE' && el.closest && el.closest('pre'));
      if(protectCommands && !inPre && ['PRE','CODE','BLOCKQUOTE'].includes(tag)){
        const block=tag!=='CODE';
        if(block) pushBreak();
        const start=parts.length;
        for(const child of el.childNodes) walk(child,nextPre);
        const chunks=parts.splice(start).join('');
        const captured=block?chunks:chunks.replace(/\r?\n/g,' ');
        if(tag==='BLOCKQUOTE'){
          parts.push(captured.trim().split('\n').map(line=>'> '+line).join('\n'));
        } else {
          let length=block?3:1;
          for(const run of captured.match(/`+/g)||[]) length=Math.max(length,run.length+1);
          const fence='`'.repeat(length);
          parts.push(block?fence+'\n'+captured.replace(/\n$/,'')+'\n'+fence:fence+captured+fence);
        }
        if(block) pushBreak();
        return;
      }
      const block=!nextPre && BLOCK_TAGS.has(tag);
      if(block) pushBreak();
      for(const child of el.childNodes) walk(child, nextPre);
      if(block) pushBreak();
    };
    walk(root, false);
    return parts.join('').replace(/\r\n/g,'\n').replace(/\r/g,'\n').replace(/\n{3,}/g,'\n\n').trim();
  }
  // A late ChatGPT shell is not a foreign chat. Only a wrong page or another pin stops
  // the watcher; composer and thread gaps are retried by the content script.
  function snapshotRetryable(reason) {
    return reason!=='not_gpt_conversation'
      && reason!=='conversation_scope_pin_mismatch'
      && reason!=='message_pin_mismatch';
  }
  function snapshot(doc, url, {includeDom=false,protectCommands=false,capture=false,returnDelivery=false}={}) {
    const pin=pinOf(url),visible=e=>!!e && e.getClientRects().length && !e.closest('[aria-hidden="true"],[inert]') &&
      getComputedStyle(e).display!=='none' && getComputedStyle(e).visibility!=='hidden';
    if(!pin) return fail('not_gpt_conversation');
    if(doc.readyState!=='complete') return fail('page_not_ready');
    // ChatGPT can keep more than one <main> on screen at once: a view-transition snapshot,
    // a freshly-mounted surface during SPA navigation, or a leftover from a chat we switched
    // away from. "Exactly one <main>" then wrongly blocked a healthy pinned chat. Instead,
    // pick the surface that positively owns the pinned conversation. Hidden mains are already
    // excluded by visible(); a main carrying only another chat's id is ignored (not a failure);
    // a main with no conversation identity is a transient/empty surface used only as a last
    // resort when it is the lone candidate. The per-scope and per-message pin checks below are
    // unchanged, so a foreign or mixed chat can never be observed.
    const scopeAttr='data-chatgpt-conversation-selection-target',idAttr='data-chatgpt-selection-conversation-id';
    const allMains=[...doc.querySelectorAll('main')].filter(visible);
    const ownersOf=m=>{const vals=new Set();for(const e of m.querySelectorAll('['+scopeAttr+'],['+idAttr+']')){
      const v=e.getAttribute(scopeAttr)||e.getAttribute(idAttr);if(v)vals.add(v);}return vals;};
    const tagged=allMains.map(m=>({m,vals:ownersOf(m)}));
    const candidates=tagged.filter(x=>!(x.vals.size && !x.vals.has(pin))); // drop other-chat surfaces
    const pinned=candidates.filter(x=>x.vals.has(pin));
    let main;
    if(pinned.length===1) main=pinned[0].m;
    else if(pinned.length>1) return fail('conversation_surface_ambiguous','mains='+allMains.length+' pinned='+pinned.length);
    else if(candidates.length===1) main=candidates[0].m; // one unlabeled surface, no foreign main
    else return fail(allMains.length?'conversation_surface_ambiguous':'conversation_surface_missing',
      'mains='+allMains.length+' candidates='+candidates.length);
    const scopes=[...main.querySelectorAll('['+scopeAttr+']')].filter(visible);
    if(scopes.length>1) return fail('conversation_scope_ambiguous');
    if(scopes.length && scopes[0].getAttribute(scopeAttr)!==pin) return fail('conversation_scope_pin_mismatch');
    if([...main.querySelectorAll('['+idAttr+']')].some(e=>e.getAttribute(idAttr)!==pin)) return fail('message_pin_mismatch');
    // Editors inside an answer are not the chat composer. The live page has several of them.
    const inMessage='[data-markdown-copy-content],[data-turn-key],[data-testid="chatgpt-writing-block"],[data-message-id],[data-user-message-bubble]';
    const raw=[...doc.querySelectorAll('#prompt-textarea,#mobile-composer-prompt,[data-composer-markdown][contenteditable="true"],.ProseMirror[contenteditable="true"][role="textbox"]')];
    const composers=raw.filter(e=>visible(e) && !e.closest(inMessage) && !raw.some(other=>other!==e && visible(other) && !other.closest(inMessage) && e.contains(other)));
    if(composers.length!==1) return fail(composers.length?'composer_ambiguous':'composer_missing');
    const normalize=r=>({human:'user',ai:'assistant',user:'user',assistant:'assistant'})[String(r||'').toLowerCase()]||null;
    const roleOf=e=>normalize(e.getAttribute('data-conversation-role')||e.getAttribute('data-message-author-role')||e.getAttribute('data-message-role'));
    const roleSelector='[data-conversation-role],[data-message-author-role],[data-message-role]';
    const roleNodes=[...main.querySelectorAll(roleSelector)].filter(roleOf);
    const outer=roleNodes.filter(node=>!roleNodes.some(other=>other!==node && other.contains(node)));
    const idNames=['data-message-id','data-chatgpt-selection-message-id','data-dil-message-id','data-dil-source-message-id','data-chatgpt-search-message-ids'];
    const rows=[],ids=new Set();
    let lastContent=null, latestAssistantDom;
    for(const node of outer) {
      const role=roleOf(node),header=node.hasAttribute('data-conversation-role');
      let unit=node;
      for(let n=node.parentElement;n&&main.contains(n);n=n.parentElement) {
        if([...n.querySelectorAll(roleSelector)].filter(roleOf).length!==1) break;
        unit=n;
      }
      const values=[];
      const take=e=>{for(const name of idNames){const value=e.getAttribute(name);if(!value) continue;
        if(name==='data-chatgpt-search-message-ids') values.push(...value.split(/\s+/).filter(Boolean)); else values.push(value);}};
      take(unit);
      for(const e of unit.querySelectorAll(idNames.map(name=>'['+name+']').join(','))) take(e);
      const unique=[...new Set(values)];
      if(unique.length!==1 || !/^[A-Za-z0-9_-]{1,80}$/.test(unique[0])) return fail(unique.length?'message_id_ambiguous':'message_id_missing');
      if(ids.has(unique[0])) return fail('message_id_duplicate');
      ids.add(unique[0]);
      const state=(node.closest('[data-talvt-turn-state]')||unit.closest('[data-talvt-turn-state]'))?.getAttribute('data-talvt-turn-state')||null;
      if(role==='assistant' && !['in_progress','complete'].includes(state)) return fail('assistant_state_missing');
      let content=header?null:node,contentReason;
      if(header) {
        const selectors=role==='user'?['[data-user-message-bubble]','[data-chatgpt-search-message-ids]']:
          ['[data-markdown-text-style="assistant-message"]','[data-markdown-copy-content]','[data-chatgpt-selection-message-id]'];
        for(const selector of selectors) {
          const matches=[...unit.querySelectorAll(selector)].filter(e=>e!==node);
          const top=matches.filter(e=>!matches.some(other=>other!==e && other.contains(e)));
          if(top.length>1) {contentReason='message_content_ambiguous';break;}
          if(top.length===1) {content=top[0];break;}
        }
        if(!content) {
          contentReason=contentReason||'message_content_missing';
          if(!capture && !returnDelivery) return fail(contentReason);
        }
      }
      // Capture and delivery can use a proven message ID/state without guessing its text.
      // A malformed text container in one turn must not hide another turn's streaming state.
      rows.push({id:unique[0],role,state,
        ...(contentReason?{text:null,contentReason}:
          {text:extractMessageText(content,{protectCommands:protectCommands&&role==='assistant'})})});
      lastContent=content;
      if(capture && includeDom && role==='assistant') latestAssistantDom={id:unique[0],content};
    }
    if(!rows.length) return fail('no_turns');
    // Real generation only. Do not treat human-message "Stop Ctrl+…" tips or other
    // Stop* labels as busy — that regression kept complete answers uncaptured.
    const busy=[...main.querySelectorAll('[data-testid="stop-button"],[data-is-streaming="true"]')].some(visible)||
      [...main.querySelectorAll('button')].some(e=>{
        if(!visible(e)||e.disabled) return false;
        const a=(e.getAttribute('aria-label')||'').trim();
        return /^(stop generation|stop streaming|остановить генерацию)$/i.test(a);
      });
    const view=(lastContent || (returnDelivery?outer.at(-1):null))?.closest('.thread-scroll-container');
    const atLatest=!!view && view.clientHeight>0 && Math.abs(view.scrollHeight-view.clientHeight-view.scrollTop)<=2;
    return {ok:true,pin,rows,busy,atLatest,...(includeDom?{main,composer:composers[0],scrollView:view,
      latestContent:lastContent,latestAssistantDom}:{})};
  }
  root.BridgeHandoff={pinOf,Tracker,snapshot,snapshotRetryable,addressedBody,extractMessageText,
    buildSource:()=>bridgeCore.toString()};
  if(typeof module!=='undefined') module.exports=root.BridgeHandoff;
})(globalThis);
