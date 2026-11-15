"""Read-only DOM contracts for pinned Auto Transfer; no synthetic chat/turn IDs."""


def snapshot_js(kind, expected_cursor_pin=None):
    import json
    common = r"""
      const visible=e=>{
        if(!e||!e.getClientRects().length)return false;
        for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);
          if(n.hidden||n.hasAttribute('inert')||n.hasAttribute('data-keep-alive-hidden')||n.getAttribute('aria-hidden')==='true'||s.display==='none'||s.visibility==='hidden'||s.opacity==='0')return false;
        }return true;
      };
      const editable=e=>!e.disabled&&!e.readOnly&&(e.matches('textarea,input')||e.getAttribute('contenteditable')==='true');
      const normalize=r=>({human:'user',ai:'assistant',user:'user',assistant:'assistant'})[r]||null;
      const roleOf=e=>normalize(e.getAttribute('data-conversation-role')||e.getAttribute('data-message-author-role')||e.getAttribute('data-message-role')||e.getAttribute('data-role'));
      const roleSelector='[data-conversation-role],[data-message-author-role],[data-message-role],[data-role="assistant"],[data-role="user"],[data-role="human"],[data-role="ai"]';
    """
    common='const cursorSnapshot='+json.dumps(kind=='cursor')+';'+common
    identity = r"""
      const url=new URL(location.href);
      if(!['chatgpt.com','chat.openai.com'].includes(url.hostname))return {ok:false,reason:'not_chatgpt'};
      const pin=(url.pathname.match(/^\/c\/([\w-]+)\/?$/)||[])[1];
      if(!pin)return {ok:false,reason:'not_authorized_conversation'};
      const surfaces=[...document.querySelectorAll('main')].filter(visible);
      if(surfaces.length!==1)return {ok:false,reason:'conversation_surface_ambiguous',expectedPin:pin};
      const surface=surfaces[0];
      const scopes=[...surface.querySelectorAll('[data-chatgpt-conversation-selection-target]')].filter(visible);
      if(scopes.length>1)return {ok:false,reason:'conversation_scope_ambiguous',expectedPin:pin};
      if(scopes.length&&scopes[0].getAttribute('data-chatgpt-conversation-selection-target')!==pin)return {
        ok:false,reason:'conversation_scope_pin_mismatch',expectedPin:pin,actualPin:scopes[0].getAttribute('data-chatgpt-conversation-selection-target')};
      const root=scopes[0]||surface;
      const activityRoot=surface;
      const inputs=[...document.querySelectorAll('#prompt-textarea,#mobile-composer-prompt,.ProseMirror[contenteditable="true"][role="textbox"]')].filter(e=>{
        if(!visible(e)||!editable(e)||e.closest('[data-markdown-copy-content],[data-message-id],[data-turn-key],[data-user-message-bubble]'))return false;
        const owner=e.closest('[data-map-composer-conversation]');
        if(owner)return owner.getAttribute('data-map-composer-conversation')===pin;
        if(scopes.length)return surface.contains(e)&&!root.contains(e);
        return !e.closest('main')||e.closest('main')===surface;
      });
      const composers=inputs.filter(e=>!inputs.some(child=>child!==e&&e.contains(child)));
      if(composers.length!==1)return {ok:false,reason:composers.length?'composer_ambiguous':'composer_missing',composerCount:composers.length};
      const prompt=composers[0];
    """ if kind=='chatgpt' else r"""
      const prompts=[...document.querySelectorAll('[aria-label="Prompt"]')].filter(e=>editable(e));
      const side='[data-chat-surface="side"],[data-chat-type="side"],[data-testid="side-chat"],[aria-label="Side Chat"],.side-chat,.sidechat';
      const expectedCursorPin=__BRIDGE_EXPECTED_CURSOR_PIN__;
      let prompt,root,cursorSurface='active';
      if(expectedCursorPin){
        const shells=[...document.querySelectorAll('.agent-panel-conversation-shell')].filter(s=>s.getAttribute('data-glass-agent-id')===expectedCursorPin&&!s.closest(side));
        if(shells.length!==1)return {ok:false,reason:shells.length?'cursor_prompt_ambiguous':'cursor_main_chat_missing',promptCount:prompts.length,mainCount:shells.length};
        root=shells[0];
        const owned=prompts.filter(p=>root.contains(p)&&!p.closest(side));
        if(owned.length!==1)return {ok:false,reason:owned.length?'cursor_prompt_ambiguous':'cursor_main_chat_missing',promptCount:prompts.length,mainCount:owned.length};
        prompt=owned[0];
        cursorSurface=root.closest('[data-keep-alive-hidden]')||!visible(prompt)?'cached':'active';
      }else{
        const main=prompts.filter(p=>visible(p)&&p.closest('.agent-panel-conversation-shell')&&!p.closest(side));
        if(main.length!==1)return {ok:false,reason:main.length?'cursor_prompt_ambiguous':'cursor_main_chat_missing',promptCount:prompts.length,mainCount:main.length};
        prompt=main[0];root=prompt.closest('.agent-panel-conversation-shell');
      }
      const activityRoot=root;
      const attributes=['data-conversation-id','data-composer-id','data-chat-id','data-glass-agent-id'];
      const ids=attributes.map(k=>root.getAttribute(k)).filter(Boolean);
      const editorId=prompt.getAttribute('data-sidebar-file-drop-editor-agent-id');
      const glassId=root.getAttribute('data-glass-agent-id');
      if(glassId){
        const tab=root.closest('[role="tabpanel"][data-tab-id]');
        const panel=root.closest('.agent-panel[data-glass-agent-id]');
        if(editorId!==glassId||!panel||panel.getAttribute('data-glass-agent-id')!==glassId||
          (tab&&tab.getAttribute('data-tab-id')!==glassId))return {ok:false,reason:'cursor_chat_id_mismatch'};
      }
      if(editorId)ids.push(editorId);
      if(!ids.length||new Set(ids).size!==1||(!glassId&&!attributes.some(k=>root.hasAttribute(k))))return {ok:false,reason:'cursor_chat_id_unavailable'};
      const pin=ids[0];
    """
    body = r"""
      if(!root||!prompt)return {ok:false,reason:'composer_missing'};
      const foreignMessage=[...root.querySelectorAll('[data-chatgpt-selection-conversation-id]')].find(e=>e.getAttribute('data-chatgpt-selection-conversation-id')!==pin);
      if(foreignMessage)return {ok:false,reason:'message_pin_mismatch',expectedPin:pin,actualPin:foreignMessage.getAttribute('data-chatgpt-selection-conversation-id'),messageId:foreignMessage.getAttribute('data-chatgpt-selection-message-id')};
      const contentFailure=(reason,detail={})=>({ok:false,pin,identity_verified:true,reason,...detail});
      const loading=/^(Загрузка более ранних сообщений|Loading earlier messages)(?:\.{3}|…)?$/i;
      const historyLoading=[...root.querySelectorAll('*')].some(e=>!e.children.length&&visible(e)&&loading.test((e.textContent||'').trim()));
      let streaming=[...activityRoot.querySelectorAll('[data-is-streaming="true"],[data-testid="stop-button"],[aria-busy="true"]')].some(visible)||
        [...activityRoot.querySelectorAll('button')].some(e=>visible(e)&&!e.disabled&&/^(stop|остановить)/i.test(e.getAttribute('aria-label')||''));
      if(cursorSnapshot&&root.closest('[data-keep-alive-hidden]'))streaming=streaming||
        [...root.querySelectorAll('button')].some(e=>!e.disabled&&/^(stop|остановить)/i.test(e.getAttribute('aria-label')||''));
      // Native tool cards carry role=ai but are activity metadata, not messages.
      // In the real DOM several cards inherit one work-group message ID.
      const toolCard='[data-message-kind="tool"][data-tool-call-id]';
      if(cursorSnapshot&&[...root.querySelectorAll('[data-message-kind="tool"]')].some(e=>!e.getAttribute('data-tool-call-id')))
        return contentFailure('cursor_tool_id_missing');
      if(cursorSnapshot&&[...root.querySelectorAll(toolCard)].some(e=>e.getAttribute('data-tool-status')!=='completed'))streaming=true;
      const nodes=[...root.querySelectorAll(roleSelector)].filter(e=>roleOf(e)&&!(cursorSnapshot&&e.closest(toolCard)));
      const rows=[];
      const idAttrs=['data-message-id','data-chatgpt-selection-message-id','data-dil-message-id','data-dil-source-message-id'];
      const idSelector=idAttrs.map(a=>'['+a+']').join(',')+',[data-chatgpt-search-message-ids]';
      const mediaSelector='img,video,audio,[data-testid="attachment-chip"],[data-testid="file-attachment"],[data-dil-attachment]';
      for(const node of nodes){
        if(nodes.some(p=>p!==node&&p.contains(node)))continue;
        const role=roleOf(node),isHeader=node.hasAttribute('data-conversation-role');
        const selectors=role==='user'?['[data-user-message-bubble]']:['[data-markdown-text-style="assistant-message"]','[data-markdown-copy-content]','.agent-transcript-row-markdown','.markdown','.anysphere-markdown-container-root','[data-chatgpt-selection-message-id]'];
        let unit=node,content=null,nonText=false;
        if(isHeader){
          for(let n=node.parentElement;n&&root.contains(n);n=n.parentElement){
            if([...n.querySelectorAll(roleSelector)].filter(e=>roleOf(e)).length!==1)break;
            if(selectors.some(s=>n.querySelector(s))||n.matches(idSelector)||n.querySelector(idSelector)){unit=n;break;}
          }
        }
        for(const selector of selectors){
          const matches=[...unit.querySelectorAll(selector)].filter(e=>!node.contains(e)||e!==node);
          const outer=matches.filter(e=>!matches.some(p=>p!==e&&p.contains(e)));
          if(outer.length>1)return contentFailure('message_content_ambiguous');
          if(outer.length===1){content=outer[0];if(selector==='[data-chatgpt-selection-message-id]'&&content.querySelector(mediaSelector))nonText=true;break;}
        }
        if(!content&&isHeader){
          const attachment=[unit,...unit.querySelectorAll(idSelector)].find(e=>e.matches(idSelector)&&e.querySelector(mediaSelector));
          if(attachment){content=attachment;nonText=true;}
        }
        if(!content&&!isHeader){content=node;if(node.querySelector(mediaSelector))nonText=true;}
        if(!content){
          const ids=[unit,...unit.querySelectorAll(idSelector)].flatMap(e=>idAttrs.map(a=>e.getAttribute(a)).filter(Boolean).concat((e.getAttribute('data-chatgpt-search-message-ids')||'').split(/\s+/).filter(Boolean)));
          return contentFailure('message_content_missing',{messageId:[...new Set(ids)].length===1?ids[0]:null,role});
        }
        const foreign=[...unit.querySelectorAll('[data-chatgpt-selection-conversation-id]')].find(e=>e.getAttribute('data-chatgpt-selection-conversation-id')!==pin);
        if(foreign)return {ok:false,reason:'message_pin_mismatch',expectedPin:pin,actualPin:foreign.getAttribute('data-chatgpt-selection-conversation-id'),messageId:foreign.getAttribute('data-chatgpt-selection-message-id')};
        let text=nonText?'':content.innerText||content.textContent||'';
        if(!text.trim()){nonText=true;text='';}
        if(loading.test(text.trim()))continue; // UI placeholder is not a native conversation turn.
        const ids=[];
        const add=e=>{for(const name of idAttrs){const value=e.getAttribute(name);if(value)ids.push(value);}
          const list=e.getAttribute('data-chatgpt-search-message-ids');if(list)ids.push(...list.split(/\s+/).filter(Boolean));};
        add(unit);
        for(const e of unit.querySelectorAll(idSelector))add(e);
        if(!isHeader){const wrapper=node.closest('[data-message-id]');if(wrapper)add(wrapper);}
        const unique=[...new Set(ids)];
        if(unique.length!==1||/^fallback-|^conversation-turn-/i.test(unique[0]))return contentFailure('native_turn_id_missing_or_ambiguous');
        const state=(node.closest('[data-talvt-turn-state]')||content.closest('[data-talvt-turn-state]'))?.getAttribute('data-talvt-turn-state');
        // A cancelled user submission is terminal, not an active assistant
        // stream. Never treat a cancelled assistant command as complete.
        const complete=!streaming&&(!state||state==='complete'||(!cursorSnapshot&&role==='user'&&state==='cancelled'));
        if(!complete)streaming=true;
        rows.push({id:unique[0],role,text,complete,...(nonText?{non_text:true}:{})});
      }
      if(!rows.length)return contentFailure(historyLoading?'history_loading':'turn_ids_missing_or_ambiguous');
      if(new Set(rows.map(r=>r.id)).size!==rows.length)return contentFailure('turn_ids_missing_or_ambiguous');
      if(streaming)for(const row of rows)row.complete=false;
      let draft=prompt.matches('textarea,input')?prompt.value:(prompt.innerText||prompt.textContent||'');
      const block=prompt.firstElementChild;
      if(prompt.getAttribute('contenteditable')==='true'&&!prompt.textContent&&prompt.children.length===1&&
        block?.matches('p')&&block.children.length===1&&block.firstElementChild.matches('br.ProseMirror-trailingBreak'))draft='';
      const readSurface=cursorSnapshot&&typeof cursorSurface!=='undefined'?cursorSurface:'active';
      return {ok:true,pin,identity_verified:true,streaming,history_loading:historyLoading,draft,rows,surface:readSurface};
    """
    identity=identity.replace('__BRIDGE_EXPECTED_CURSOR_PIN__',json.dumps(expected_cursor_pin))
    return '(()=>{/* bridge_auto_snapshot_v1 */'+common+identity+body+'})()'
