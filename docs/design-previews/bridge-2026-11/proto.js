// Static design prototype only: no backend, no RPC, no sends. Shared by concepts A/B/C.
const icons={
 plus:'<svg viewBox="0 0 16 16"><path d="M8 3v10M3 8h10"/></svg>',
 check:'<svg viewBox="0 0 16 16"><path class="draw" d="M3.5 8.5l3 3 6-7"/></svg>',
 dot:'<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.5"/></svg>',
 ring:'<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5"/></svg>',
 spin:'<svg viewBox="0 0 16 16" class="spin"><circle cx="8" cy="8" r="5.5" pathLength="100"/></svg>',
 stop:'<svg viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1.5"/></svg>',
 history:'<svg viewBox="0 0 16 16"><path d="M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.5v2.6h2.6M8 5v3.2l2 1.3"/></svg>',
 logs:'<svg viewBox="0 0 16 16"><path d="M3 4h10M3 8h10M3 12h6"/></svg>',
 close:'<svg viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
 folder:'<svg viewBox="0 0 16 16"><path d="M2 4.5h4l1.5 1.5H14v6.5H2z"/></svg>',
 copy:'<svg viewBox="0 0 16 16"><rect x="5" y="5" width="8" height="8" rx="1.5"/><path d="M3 10V3h7"/></svg>',
};
const projects=[
 {id:'pn',name:'Portfolio_News',initials:'PN',hue:168,origin:'C:\\Dev\\DS\\Portfolio_News',scene:'running',meta:'Выполняется',tone:'run',tasks:[
  ['Добавить фильтр новостей по тикеру в дайджест','Выполняется','run'],['Исправить дубли в RSS-ленте','Работа завершена','ok'],['Обновить README под новый запуск','Черновик','idle']]},
 {id:'yt',name:'YouTube_Translator',initials:'YT',hue:32,origin:'C:\\Dev\\DS\\YouTube_Translator',scene:'done',meta:'Готово к приёмке',tone:'ok',tasks:[
  ['Сохранять таймкоды при склейке субтитров','Работа завершена','ok'],['Ускорить загрузку длинных роликов','Остановлено','warn']]},
 {id:'sr',name:'SubRipper',initials:'SR',hue:205,origin:'C:\\Dev\\DS\\SubRipper',scene:'new',meta:'Нет активной задачи',tone:'idle',tasks:[]},
];
const stagesTpl=[
 ['Контекст проекта собран','12 файлов · инструкции AGENTS.md'],
 ['GPT составил план','3 шага · 2 файла · в пределах разрешения'],
 ['Cursor выполняет задание','digest/filters.py, tests/test_filters.py'],
 ['Проверка на компьютере','python -m pytest -q'],
 ['GPT проверяет результат','сверка с целью задачи'],
];
const logRows=[
 ['19:02:11','host','Контекст: 12 файлов, 41 КБ, пропусков нет'],
 ['19:02:40','gpt','План принят: внутри разрешённой области'],
 ['19:03:05','cursor','Запуск 1 из 6 · новая сессия'],
 ['19:05:52','cursor','Изменено: digest/filters.py (+48 −6)'],
];
const S={project:'pn',scene:null,conn:{gpt:'ok',cursor:'run'},stage:2,history:false,timer:null};
const $=(q,el=document)=>el.querySelector(q);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function cur(){return projects.find(p=>p.id===S.project);}
function scene(){return S.scene||cur()?.scene||'empty';}
function pill(kind,label){
 const st=S.conn[kind];
 const text={ok:'подключён',run:'работает',wait:'подключение…',bad:'нет связи',idle:'доступен'}[st];
 return `<span class="conn-pill is-${st}" data-kind="${kind}"><span class="led"></span><b>${label}</b><span class="conn-text">${text}</span></span>`;
}
function header(){
 return `<header class="titlebar"><div class="brand"><span class="logo"><i></i><i></i></span><span>Bridge</span><span class="brand-sub">основной</span></div>
 <div class="mode">Отправка агентам — только по разрешению задачи</div>
 <div class="conn" aria-label="Подключения">${pill('gpt','GPT')}${pill('cursor','Cursor')}</div></header>`;
}
function sidebar(){
 return `<aside class="sidebar"><button class="add-project" title="Добавить проект">${icons.plus}<span>Добавить проект</span></button>
 <div class="section-label">Проекты <span>${projects.length}</span></div>
 <nav class="projects"><span class="sel-indicator"></span>${projects.map(p=>`<button class="project ${p.id===S.project?'is-selected':''}" data-project="${p.id}" style="--hue:${p.hue}" title="${esc(p.name)}">
  <span class="avatar">${p.initials}</span><span class="pmeta"><b>${esc(p.name)}</b><small class="tone-${p.tone}"><span class="sdot"></span>${p.meta}</small></span></button>`).join('')}</nav>
 <div class="sidebar-foot">${icons.folder}<span>Каждый проект — в своей рабочей копии. Оригинал не меняется.</span></div></aside>`;
}
function steps(){
 const sc=scene(),now=sc==='empty'?0:sc==='new'?1:sc==='permission'?2:3;
 return `<ol class="steps" style="--now:${now}">${['Проект','Задача','Разрешение','Результат'].map((s,i)=>`<li class="${i<now?'past':i===now?'now':''}"><span class="num">${i<now?icons.check:i+1}</span>${s}</li>`).join('')}<span class="steps-fill"></span></ol>`;
}
function stageList(){
 return `<ul class="stages">${stagesTpl.map(([t,m],i)=>{const st=i<S.stage?'done':i===S.stage?'active':'pending';
  return `<li class="stage is-${st}"><span class="sicon">${st==='done'?icons.check:st==='active'?icons.spin:icons.ring}</span><span class="stext"><b>${t}</b><small>${m}</small></span><span class="stime">${st==='done'?['0:18','0:29','',''][i]||'0:41':st==='active'?'идёт':'—'}</span></li>`;}).join('')}</ul>`;
}
function running(){
 const pct=Math.min(100,Math.round((S.stage+(S.stage<5?.5:0))/5*100));
 return `<section class="card task-card"><div class="card-head"><div><div class="eyebrow"><span class="live"></span>Текущая задача</div>
 <h2>Добавить фильтр новостей по тикеру в дайджест</h2></div><button class="btn danger">${icons.stop}Остановить</button></div>
 <div class="progress"><div class="bar" style="width:${pct}%"></div></div>
 <div class="progress-meta"><span>Этап ${Math.min(S.stage+1,5)} из 5</span><span>6 мин 12 с</span><span>Cursor: запуск 1 из 6</span><span>лимит 60 мин</span></div>
 ${stageList()}
 <details class="activity"><summary>Активность агентов <span class="count">${logRows.length}</span></summary><ol class="log">${logRows.map(r=>`<li><time>${r[0]}</time><span class="src src-${r[1]}">${r[1]}</span><span>${r[2]}</span></li>`).join('')}</ol></details></section>`;
}
function permission(){
 return `<section class="card consent-card"><div class="eyebrow">Шаг 3 · разрешение</div><h2>Контекст готов. Разрешите работу над задачей</h2>
 <div class="target"><span class="avatar" style="--hue:${cur().hue}">${cur().initials}</span><div><small>Изменения будут в проекте</small><b>${esc(cur().name)}</b><code>${esc(cur().origin)} → рабочая копия</code></div></div>
 <p class="goal">«Добавить фильтр новостей по тикеру в дайджест»</p>
 <div class="facts"><div><small>Разрешённые файлы</small><b>digest/, tests/</b></div><div><small>Проверка</small><b>python -m pytest -q</b></div><div><small>Пределы</small><b>60 мин · 6 запусков</b></div></div>
 <p class="muted">Одно разрешение на эту задачу, чат и копию. Крупное или опасное изменение снова потребует решения.</p>
 <div class="row"><button class="btn primary">Разрешить и запустить</button><button class="btn">Отмена</button><button class="btn ghost">Точный контекст</button></div></section>`;
}
function done(){
 return `<section class="card result-card"><div class="card-head"><div><div class="eyebrow ok-eyebrow">${icons.check}Работа завершена · 14 мин</div>
 <h2>Сохранять таймкоды при склейке субтитров</h2></div><button class="btn">${icons.copy}Скопировать отчёт</button></div>
 <dl class="result"><div><dt>Что сделано</dt><dd>Склейка соседних реплик сохраняет начало первой и конец последней строки.</dd></div>
 <div><dt>Что проверено</dt><dd>pytest: 38 passed · контрольный ролик: таймкоды совпали</dd></div>
 <div><dt>Проблемы</dt><dd>Не отмечены</dd></div><div><dt>Где результат</dt><dd><code>…\\copy_YouTube_Translator_3f2a</code></dd></div></dl>
 <div class="row"><button class="btn primary">Принять для следующих задач</button><button class="btn ghost">В архив</button></div></section>`;
}
function fresh(){
 return `<section class="card editor-card"><label for="goal">Что нужно сделать в <b>${esc(cur().name)}</b>?</label>
 <textarea id="goal" placeholder="Например: извлекать субтитры из MKV без перекодирования видео"></textarea>
 <div class="row"><button class="btn primary">Подготовить контекст</button><button class="btn">Сохранить черновик</button><span class="hint">Сначала подготовка и ваше подтверждение · ничего не отправляется</span></div></section>`;
}
function empty(){
 return `<section class="card empty-card"><div class="empty-art">${icons.folder}</div><h2>Подключите проект</h2>
 <ol><li>Выберите папку с кодом — Bridge сделает рабочую копию</li><li>Опишите задачу</li><li>Разрешите запуск</li><li>Примите результат</li></ol>
 <button class="btn primary">${icons.plus}Добавить проект</button></section>`;
}
function mainView(){
 const p=cur(),sc=scene();
 const head=sc==='empty'?`<div class="proj-head"><div><div class="crumbs">Проекты</div><h1>Проект не выбран</h1></div></div>`
 :`<div class="proj-head"><div><div class="crumbs">Проекты <span>/</span></div><h1><span class="avatar big" style="--hue:${p.hue}">${p.initials}</span>${esc(p.name)}</h1>
  <p class="sub">Рабочая копия · оригинал сохранён <code>${esc(p.origin)}</code></p></div>
  <div class="head-actions"><button class="btn primary" ${sc==='running'?'disabled title="Дождитесь завершения текущей задачи"':sc==='permission'?'disabled title="Сначала разрешите или отмените подготовленный запуск"':''}>${icons.plus}Новая задача</button>
  <button class="btn" data-open-history>${icons.history}История <span class="count">${p.tasks.length}</span></button><button class="btn ghost">${icons.logs}Логи</button></div></div>`;
 const body={running,permission,done,new:fresh,empty}[sc]();
 return `${head}${steps()}${sc==='running'?'<p class="reason">«Новая задача» станет доступна после завершения или «Остановить».</p>':''}${body}`;
}
function drawerInner(){
 const p=cur();
 return `<div class="drawer-head"><h3>История · ${esc(p?.name||'')}</h3><button class="icon-btn" data-close-history title="Закрыть (Esc)">${icons.close}</button></div>
 <div class="drawer-list">${(p?.tasks||[]).map(([t,s,tone],i)=>`<button class="hrow" style="--i:${i}"><span class="sdot tone-${tone}"></span><span><b>${esc(t)}</b><small>${s}</small></span></button>`).join('')||'<p class="muted">Задач пока нет.</p>'}</div>
 <details class="drawer-archive"><summary>Архив задач (1)</summary></details>`;
}
function drawer(){
 return `<div class="scrim ${S.history?'open':''}" data-close-history></div><aside class="drawer ${S.history?'open':''}" aria-label="История задач">${drawerInner()}</aside>`;
}
function setHistory(open){
 S.history=open;if(open)$('.drawer').innerHTML=drawerInner();
 $('.scrim').classList.toggle('open',open);$('.drawer').classList.toggle('open',open);
}
function demoPanel(){
 const b=(group,val,label,active)=>`<button data-${group}="${val}" class="${active?'on':''}">${label}</button>`;
 return `<div class="demo"><b>Прототип · состояния</b>
 <div>GPT ${b('gpt','wait','подключение',S.conn.gpt==='wait')}${b('gpt','ok','подключён',S.conn.gpt==='ok')}${b('gpt','bad','ошибка',S.conn.gpt==='bad')}</div>
 <div>Экран ${b('scene','running','ход задачи',scene()==='running')}${b('scene','permission','разрешение',scene()==='permission')}${b('scene','empty','пусто',scene()==='empty')}</div>
 <div>${b('run','1','▶ прогнать задачу',false)}</div></div>`;
}
function render(){
 document.body.innerHTML=`${header()}<div class="app">${sidebar()}<main class="main"><div class="view">${mainView()}</div></main></div>${drawer()}${demoPanel()}`;
 placeIndicator(false);
}
function syncHue(){document.documentElement.style.setProperty('--phue',String(cur()?.hue??168));}
function placeIndicator(animate=true){
 syncHue();
 const ind=$('.sel-indicator'),sel=$('.project.is-selected');if(!ind)return;
 if(!sel){ind.style.opacity='0';return;}
 ind.style.transition=animate?'':'none';ind.style.opacity='1';
 ind.style.transform=`translateY(${sel.offsetTop}px)`;ind.style.height=sel.offsetHeight+'px';
 if(!animate)requestAnimationFrame(()=>{ind.style.transition='';});
}
function swapView(){
 const v=$('.view');v.classList.add('leaving');
 setTimeout(()=>{v.innerHTML=mainView();v.classList.remove('leaving');v.classList.add('entering');requestAnimationFrame(()=>requestAnimationFrame(()=>v.classList.remove('entering')));},140);
}
function refreshChrome(){
 document.querySelector('.conn').innerHTML=pill('gpt','GPT')+pill('cursor','Cursor');
 document.querySelector('.demo').outerHTML=demoPanel();
}
function runTask(){
 clearInterval(S.timer);S.project='pn';S.scene='running';S.stage=0;render();
 S.timer=setInterval(()=>{S.stage++;const v=$('.task-card');if(v){v.outerHTML=running();}if(S.stage>=5)clearInterval(S.timer);},1700);
}
document.addEventListener('click',e=>{
 const t=e.target.closest('button,[data-close-history]');if(!t)return;
 if(t.dataset.project&&t.dataset.project!==S.project){S.project=t.dataset.project;S.scene=null;S.stage=2;
  document.querySelectorAll('.project').forEach(b=>b.classList.toggle('is-selected',b.dataset.project===S.project));placeIndicator();swapView();refreshChrome();}
 else if(t.hasAttribute('data-open-history'))setHistory(true);
 else if(t.hasAttribute('data-close-history'))setHistory(false);
 else if(t.dataset.gpt){const was=S.conn.gpt;S.conn.gpt=t.dataset.gpt;refreshChrome();
  if(t.dataset.gpt==='ok'&&was!=='ok')$('.conn-pill[data-kind=gpt]').classList.add('just-connected');}
 else if(t.dataset.scene){S.scene=t.dataset.scene;if(S.scene==='empty')S.project='';else if(!S.project)S.project='pn';
  document.querySelectorAll('.project').forEach(b=>b.classList.toggle('is-selected',b.dataset.project===S.project));placeIndicator();swapView();refreshChrome();}
 else if(t.dataset.run)runTask();
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&S.history)setHistory(false);});
window.addEventListener('resize',()=>placeIndicator(false));
const params=new URLSearchParams(location.search);
if(params.get('scene'))S.scene=params.get('scene');
if(params.get('scene')==='empty')S.project='';
if(params.get('project'))S.project=params.get('project');
if(params.get('gpt'))S.conn.gpt=params.get('gpt');
if(params.get('history'))S.history=true;
if(params.get('demo')==='0')document.documentElement.classList.add('no-demo');
render();
