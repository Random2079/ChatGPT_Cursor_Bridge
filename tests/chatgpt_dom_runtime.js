
// Offline DOM fixture. Real production snippets are evaluated unchanged in one Node context.
const readline = require('readline');
let state, html, main, form, prompt, send, userBox, selected;
function matches(el, selector) {
  return selector.split(',').some(raw => {
    let s=raw.trim().replace(/^:scope > /,'');
    const tag=s.match(/^[a-zA-Z][a-zA-Z0-9]*/); if(tag && el.tagName!==tag[0].toUpperCase()) return false;
    const id=s.match(/#([\w-]+)/); if(id && el.id!==id[1]) return false;
    const cls=s.match(/\.([\w-]+)/); if(cls && !(el.attrs.class||'').split(/\s+/).includes(cls[1])) return false;
    for(const a of s.matchAll(/\[([^\]=^]+)(?:(\^?=)"?([^"\]]*)"?)?\]/g)) {
      const v=el.getAttribute(a[1]);
      if(v===null) return false;
      if(a[2]==='=' && v!==a[3]) return false;
      if(a[2]==='^=' && !v.startsWith(a[3])) return false;
    }
    return !!(tag || id || cls || s.includes('['));
  });
}
class El {
  constructor(tag, attrs={},text='') {this.tagName=tag.toUpperCase();this.attrs={...attrs};this.children=[];
    this.parentElement=null;this._text=text;this.offsetWidth=100;this.offsetHeight=25;
    this.disabled=false;this.value='';this.readOnly=false;
    this.nodeType = tag === '#text' ? 3 : 1;}
  get id(){return this.attrs.id||''} get className(){return this.attrs.class||''}
  getAttribute(n){return Object.hasOwn(this.attrs,n)?this.attrs[n]:null}
  hasAttribute(n){return Object.hasOwn(this.attrs,n)}
  // Chrome-ish: BR → \n; text nodes → data; block DIVs (insertText mimic) join with \n\n.
  get innerText(){
    if (this.tagName === 'BR') return '\n';
    if (this.tagName === '#TEXT') return this._text || '';
    if (this._text && !this.children.length) return this._text;
    if (!this.children.length) return this._text || '';
    const blocks = this.children.filter(c => c.tagName === 'DIV' || c.tagName === 'P');
    if (blocks.length && blocks.length === this.children.length) {
      return blocks.map(c => c.innerText).join('\n\n');
    }
    return this.children.map(c => c.innerText).join('');
  }
  set innerText(s){this._text=s;this.children=[]}
  get textContent(){
    if (this.tagName === 'BR') return '';
    if (this.tagName === '#TEXT') return this._text || '';
    if (this._text && !this.children.length) return this._text;
    return this.children.map(c => c.textContent).join('');
  }
  set textContent(s){this.innerText=s}
  get firstChild(){return this.children[0] || null}
  appendChild(e){return this.append(e)}
  removeChild(e){this.remove(e);return e}
  append(e){e.parentElement=this;this.children.push(e);return e}
  remove(e){this.children=this.children.filter(c=>c!==e);e.parentElement=null}
  contains(e){for(let p=e;p;p=p.parentElement)if(p===this)return true;return false}
  closest(s){for(let p=this;p;p=p.parentElement)if(matches(p,s))return p;return null}
  querySelectorAll(s){const direct=s.split(',').every(x=>x.trim().startsWith(':scope >'));
    const all=[];const visit=n=>{for(const c of n.children){if(matches(c,s))all.push(c);if(!direct)visit(c)}};visit(this);return all;}
  querySelector(s){return this.querySelectorAll(s)[0]||null}
  focus(){document.activeElement=this}
  dispatchEvent(e){if(e.type==='input') {
    state.inserts++;
    if(state.opts.truncate) {if(this.tagName==='TEXTAREA')this.value=this.value.slice(0,1);else this.innerText=this.innerText.slice(0,1)}
    if(state.opts.replaceOnInput) replacePrompt();
  } return true;}
  click(){state.clicks++;state.receipts.push(prompt.tagName==='TEXTAREA'?prompt.value:prompt.innerText);
    state.pending=state.receipts.at(-1);if(prompt.tagName==='TEXTAREA')prompt.value='';else prompt.innerText='';
    if(state.opts.clickError)throw Error('CDP/handler lost click response');}
}
function textNode(s){return new El('#text',{},s)}
function brNode(){return new El('br')}
function button(root=form){const b=root.append(new El('button',{'data-testid':'send-button','aria-label':'Send',type:'submit'}));return b}
function addUser(text,id='u'+state.users,role=true,root=userBox) {
  state.users++;
  if(state.opts.h4Labels){
    const block=root.append(new El('div',{class:'block-fixture'}));
    block.append(new El('h4',{class:'sr-only'},'You said:'));
    const bubble=block.append(new El('div',{class:'group/user-message'}));
    const content=bubble.append(new El('div',{class:'whitespace-pre-wrap'},state.opts.nestedUserContent?'':text));
    if(state.opts.nestedUserContent) content.append(new El('span',{class:'whitespace-pre-wrap'},text));
    if(state.opts.ambiguousUserContent) bubble.append(new El('div',{class:'whitespace-pre-wrap'},text));
    return block;
  }
  const a=root.append(new El('article',{'data-turn-id':id,'data-testid':'conversation-turn-'+state.users}));
  const h=a.append(new El('h5',{class:'sr-only'},'You said:'));
  const content=a.append(new El('div',role?{'data-message-author-role':'user','data-message-id':id}:{}));
  content.append(new El('div',{class:'whitespace-pre-wrap'},text));return a;
}
function replacePrompt(){const old=prompt;const p=new El(old.tagName,{...old.attrs});p.value=old.value;p.innerText=old._text;
  form.remove(old);form.append(p);prompt=p;}
function init(opts={}) {
  state={opts,clicks:0,inserts:0,probes:0,acks:0,users:0,receipts:[],pending:null};
  html=new El('html');const body=html.append(new El('body'));main=body.append(new El('main'));
  userBox=main.append(new El('section'));const outer=main.append(new El(opts.noForm?'div':'form',opts.noForm?{}:{'data-testid':'composer'}));
  form=opts.modernLayout?outer.append(new El('div',{'data-composer-body':''})):outer;
  if(opts.foreignFormSend)button(outer);
  prompt=form.append(new El(opts.contenteditable?'div':'textarea',opts.contenteditable?
    {id:'prompt-textarea',contenteditable:'true',role:'textbox'}:{id:'prompt-textarea'}));
  prompt.value=opts.draft||'';if(opts.contenteditable)prompt.innerText=opts.draft||'';
  send=opts.missingSend?null:button();if(send)send.disabled=!!opts.delayed;
  if(opts.twoSend)button();
  if(opts.unknownSubmit){if(send)form.remove(send);send=null;form.append(new El('button',{type:'submit','aria-label':'Cancel'}));}
  if(opts.twoComposers)form.append(new El('textarea',{id:'mobile-composer-prompt'}));
  if(opts.foreignSend)button(body);
  for(const [i,text] of (opts.oldTexts||[]).entries())addUser(text,'old-'+i,!opts.labels);
  if(opts.noUserIds){for(const a of userBox.children){delete a.attrs['data-turn-id'];delete a.attrs['data-testid'];delete a.children[1].attrs['data-message-id'];}}
  if(opts.outsideUser)addUser('unrelated','outside',true,body);
  global.location={href:'https://chatgpt.com/c/PINNED-ID-111'};
  global.document={title:'Bridge test',body,documentElement:html,activeElement:null,
    querySelectorAll:s=>html.querySelectorAll(s),querySelector:s=>html.querySelector(s),
    createRange:()=>({selectNodeContents(el){selected=el}}),
    createTextNode:s=>textNode(s),
    createElement:tag=>new El(tag),
    // Default insertText mimics Chrome contenteditable: one DIV per line → innerText
    // joins with \n\n (not identity). writeComposerExact must fall back to text+<br>.
    execCommand(cmd,unused,text){
      if(cmd!=='insertText')throw Error('unexpected mutation command');
      selected._text='';
      selected.children=[];
      String(text).split('\n').forEach(part=>{
        selected.append(new El('div',{'data-chrome-line':'1'},part));
      });
      selected.dispatchEvent({type:'input'});
      return true;
    }};
  global.window={getComputedStyle:e=>({display:'block',visibility:'visible',opacity:e.attrs.hidden?'0':'1'}),
    getSelection:()=>({removeAllRanges(){},addRange(){}}),HTMLTextAreaElement:function(){}};
  Object.defineProperty(window.HTMLTextAreaElement.prototype,'value',{set(t){this.value=t}});
  global.Event=class{constructor(type){this.type=type}};global.InputEvent=global.Event;
}
function before(phase){const o=state.opts;
  if(phase==='probe_send') {
    state.probes++;
    if(o.delayed && state.probes>=3) {if(!send)send=button();send.disabled=false;}
    if(o.replaceBeforeProbe)replacePrompt();
    if(o.pinChange)location.href='https://chatgpt.com/c/OTHER';
    if(o.contextLoss)delete window.__bridgeChatGptSendOp;
  }
  if(phase==='click_send'){
    if(o.removeBeforeClick && send){form.remove(send);send=null;}
    if(o.replaceButton && send){form.remove(send);send=button();}
    if(o.changeDraft){if(prompt.tagName==='TEXTAREA')prompt.value='personal draft';else prompt.innerText='personal draft'}
    if(o.transcriptBeforeClick)addUser('manual text','manual');
  }
  if(phase==='ack'){
    state.acks++;
    if(state.pending!==null && !o.noAck && (!o.ackDelay || state.acks>=3)){
      addUser(state.pending,'new-'+state.users,!o.labels);state.pending=null;
      if(o.extraAck)addUser('extra text','extra');
      if(o.rewriteHistory){const first=userBox.children[0];if(first)first.attrs['data-turn-id']='replaced-old';}
    }
    if(o.recreateOldTurn && !state.recreated){state.recreated=true;const old=userBox.children[0];if(old)userBox.remove(old);addUser('same','old-recreated');}
    if(o.spoofLabels && !state.spoofed){state.spoofed=true;main.append(new El('div',{},'You said:\n'+state.receipts.at(-1)));}
  }
}
readline.createInterface({input:process.stdin,crlfDelay:Infinity}).on('line',line=>{
  try{const req=JSON.parse(line);let result;
    if(req.cmd==='init'){init(req.options);result=true}
    else if(req.cmd==='stats')result={clicks:state.clicks,inserts:state.inserts,receipts:state.receipts,probes:state.probes,acks:state.acks,
      draft:prompt.tagName==='TEXTAREA'?prompt.value:prompt.innerText};
    else if(req.cmd==='quit'){process.stdout.write(JSON.stringify({result:true})+'\n');process.exit(0);return;}
    else{const phase=(req.js.match(/BRIDGE_CG_PHASE=(\w+)/)||[])[1]||'read';before(phase);result=eval(req.js);}
    process.stdout.write(JSON.stringify({result})+'\n');
  }catch(e){process.stdout.write(JSON.stringify({error:String(e)})+'\n')}
});
