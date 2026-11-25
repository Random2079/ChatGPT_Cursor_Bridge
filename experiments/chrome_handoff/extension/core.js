/* Strict experiment: an explicit native streaming -> complete transition is required. */
(function (root) {
  const pinOf = value => {
    try {
      const u = new URL(value);
      // ChatGPT keeps the conversation in the path and adds tracking query or a UI hash.
      // Those do not change the chat. A project path, extra segment, or other host still fails.
      if (u.origin !== 'https://chatgpt.com' || u.username || u.password) return null;
      const match = u.pathname.match(/^\/c\/([0-9a-f-]{36})\/?$/i);
      return match ? match[1] : null;
    } catch (_) { return null; }
  };
  class Tracker {
    constructor(pin) { this.pin=pin; this.seen=new Set(); this.started=new Set(); this.pending=new Map(); this.anchor=null; this.blocked=false; this.lastNote=null; }
    seed(s) {
      if (!s || s.ok!==true) throw Error((s && s.reason) || 'baseline_or_DOM_unproven');
      if (s.pin!==this.pin) throw Error('pin_mismatch');
      if (!s.rows.length) throw Error('no_turns');
      // Everything already on screen is baseline, including a reply that is still streaming
      // and rows mounted while the reader is away from the bottom. None of them is a command.
      this.seen=new Set(s.rows.map(r=>r.id)); this.anchor=s.rows.at(-1).id; this.blocked=false;
    }
    update(s, now) {
      // A virtualized thread unmounts the anchor, and layout moves the scroll gap.
      // That is not a reordered conversation. Keep watching and do not emit history.
      // lastNote is a read-only decision trace: it never changes any gate below and
      // its truncated text stays in the browser (never transmitted).
      const prefix=t=>String(t||'').slice(0,48).replace(/\s+/g,' ').trim();
      const note=(reason,extra)=>{this.lastNote={reason,at:now,...extra};};
      if (!s || s.ok!==true || s.pin!==this.pin) { note('snapshot_unproven',{detail:s&&s.reason}); return []; }
      const events=[];
      for(const r of s.rows) {
        if(this.seen.has(r.id)) continue;
        if(r.role!=='assistant') { this.seen.add(r.id); continue; }
        if(r.state==='in_progress') { if(s.busy) this.started.add(r.id); note('streaming',{id:r.id}); continue; }
        if(r.state!=='complete' || s.busy) { note('state_pending',{id:r.id,state:r.state,busy:!!s.busy}); continue; }
        if(!this.started.has(r.id)) { this.seen.add(r.id); note('no_streaming_seen',{id:r.id,prefix:prefix(r.text)}); continue; }
        const prior=this.pending.get(r.id);
        if(!prior || prior.text!==r.text) { this.pending.set(r.id,{text:r.text,at:now}); note('stabilizing',{id:r.id}); continue; }
        if(now-prior.at<300) { note('stabilizing_wait',{id:r.id}); continue; }
        this.seen.add(r.id); this.started.delete(r.id); this.pending.delete(r.id);
        const markerOk=/^@cursor\r?\n[^]*\S[^]*$/i.test(r.text);
        if(this.anchor && this.anchor!==r.id && markerOk) {
          note('emitted',{id:r.id});
          events.push({chat_id:this.pin,response_id:r.id,text:r.text,complete:true,
            anchor_id:this.anchor,transition:'streaming_to_complete',completed_at_ms:prior.at});
        }
        else if(this.anchor===r.id) note('is_baseline_anchor',{id:r.id});
        else if(!markerOk) note('marker_missing',{id:r.id,prefix:prefix(r.text)});
        else note('anchor_unset',{id:r.id});
      }
      return events;
    }
  }
  const fail=reason=>({ok:false,reason});
  function snapshot(doc, url) {
    const pin=pinOf(url),visible=e=>!!e && e.getClientRects().length && !e.closest('[aria-hidden="true"],[inert]') &&
      getComputedStyle(e).display!=='none' && getComputedStyle(e).visibility!=='hidden';
    if(!pin) return fail('not_gpt_conversation');
    if(doc.readyState!=='complete') return fail('page_not_ready');
    const mains=[...doc.querySelectorAll('main')].filter(visible);
    if(mains.length!==1) return fail('conversation_surface_ambiguous');
    const main=mains[0],scopes=[...main.querySelectorAll('[data-chatgpt-conversation-selection-target]')].filter(visible);
    if(scopes.length>1) return fail('conversation_scope_ambiguous');
    if(scopes.length && scopes[0].getAttribute('data-chatgpt-conversation-selection-target')!==pin) return fail('conversation_scope_pin_mismatch');
    if([...main.querySelectorAll('[data-chatgpt-selection-conversation-id]')].some(e=>e.getAttribute('data-chatgpt-selection-conversation-id')!==pin)) return fail('message_pin_mismatch');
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
    let lastContent=null;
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
      let content=header?null:node;
      if(header) {
        const selectors=role==='user'?['[data-user-message-bubble]','[data-chatgpt-search-message-ids]']:
          ['[data-markdown-text-style="assistant-message"]','[data-markdown-copy-content]','[data-chatgpt-selection-message-id]'];
        for(const selector of selectors) {
          const matches=[...unit.querySelectorAll(selector)].filter(e=>e!==node);
          const top=matches.filter(e=>!matches.some(other=>other!==e && other.contains(e)));
          if(top.length>1) return fail('message_content_ambiguous');
          if(top.length===1) {content=top[0];break;}
        }
        if(!content) return fail('message_content_missing');
      }
      rows.push({id:unique[0],role,state,text:(content.textContent||'').trim()});
      lastContent=content;
    }
    if(!rows.length) return fail('no_turns');
    const busy=[...main.querySelectorAll('[data-testid="stop-button"],[data-is-streaming="true"]')].some(visible)||
      [...main.querySelectorAll('button')].some(e=>visible(e)&&!e.disabled&&/^(stop|остановить)/i.test(e.getAttribute('aria-label')||''));
    const view=lastContent.closest('.thread-scroll-container');
    const atLatest=!!view && view.clientHeight>0 && Math.abs(view.scrollHeight-view.clientHeight-view.scrollTop)<=2;
    return {ok:true,pin,rows,busy,atLatest};
  }
  root.BridgeHandoff={pinOf,Tracker,snapshot};
  if(typeof module!=='undefined') module.exports=root.BridgeHandoff;
})(globalThis);
