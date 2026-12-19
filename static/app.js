'use strict';
const tg=window.Telegram?.WebApp;
try{tg?.ready();tg?.expand();tg?.disableVerticalSwipes?.();tg?.setHeaderColor?.('#0e0f0c');tg?.setBackgroundColor?.('#0e0f0c')}catch{}

/* ---------- tiny DOM helpers (all dynamic text goes through text nodes) ---------- */
const h=(tag,props,...kids)=>{
  const n=document.createElement(tag);
  for(const [k,v] of Object.entries(props||{})){
    if(v==null||v===false)continue;
    if(k==='class')n.className=v;else if(k.startsWith('on'))n[k]=v;else n.setAttribute(k,v===true?'':v);
  }
  n.append(...kids.flat(9).filter(x=>x!=null&&x!==false));return n;
};
const raw=(html,cls)=>{const s=h('span',{class:cls});s.innerHTML=html;return s}; // static markup only, never user data
const fmt=n=>Number(n).toLocaleString('ru-RU');
const time=x=>x?new Date(x).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'—';
const $=s=>document.querySelector(s);
const content=$('#content'),errorBox=$('#error');

/* ---------- art: mascot, icons ---------- */
const MOODS={
  think:{pupil:[2,-3],lid:true,mouth:'M52 106q8 3 16 0',arms:'<path d="M34 112q-8 10 4 18M84 98q14-14 22-30" stroke="#c7ff1f" stroke-width="10" fill="none" stroke-linecap="round"/><circle cx="108" cy="64" r="7" fill="#c7ff1f"/>'},
  cheer:{pupil:[0,1],lid:false,mouth:'M50 104q10 12 20 0z',arms:'<path d="M28 104Q10 90 14 54M92 104q18-14 14-50" stroke="#c7ff1f" stroke-width="10" fill="none" stroke-linecap="round"/><circle cx="14" cy="48" r="8" fill="#c7ff1f"/><circle cx="106" cy="48" r="8" fill="#c7ff1f"/>'},
  smug:{pupil:[-3,0],lid:true,mouth:'M50 104q10 6 20 -2',arms:''},
};
function mascot(mood='smug',cls=''){
  const m=MOODS[mood],[px,py]=m.pupil;
  const eye=cx=>`<ellipse cx="${cx}" cy="76" rx="12" ry="10" fill="#fff"/><circle cx="${cx+px}" cy="${76+py}" r="4.6" fill="#10130a"/>`+
    (m.lid?`<path d="M${cx-13} 75.5a13 11 0 0 1 26 0z" fill="#c7ff1f" stroke="#10130a" stroke-width="2.6" stroke-linejoin="round"/>`:'');
  return raw(`<svg viewBox="-4 0 128 154" class="mascot" aria-hidden="true">${m.arms}
    <path d="M42 138v12M78 138v12" stroke="#10130a" stroke-width="9" stroke-linecap="round" opacity=".001"/>
    <path d="M60 4 86 52c9 15 11 34 9 56l2 20c1 10-6 14-16 14H39c-10 0-17-4-16-14l2-20c-2-22 0-41 9-56Z" fill="#c7ff1f"/>
    <ellipse cx="32" cy="96" rx="9" ry="4.5" transform="rotate(-18 32 96)" fill="#8fc200" opacity=".75"/><ellipse cx="90" cy="112" rx="9" ry="4.5" transform="rotate(14 90 112)" fill="#8fc200" opacity=".75"/>
    ${eye(44)}${eye(76)}<path d="${m.mouth}" fill="${mood==='cheer'?'#10130a':'none'}" stroke="#10130a" stroke-width="3" stroke-linecap="round"/>
    <path d="M44 146v8M76 146v8" stroke="#c7ff1f" stroke-width="10" stroke-linecap="round"/></svg>`,'');
}
const PIXEL_ARROW='<svg class="px" viewBox="0 0 16 12" aria-hidden="true"><path d="M0 5h12V3h2v2h-2V3h-2V1h2v2h2v2h2v2h-2v2h-2v2h-2V9h2V7h-2v2H0z" fill="currentColor"/></svg>';
const I={
  close:'<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  heart:'<svg viewBox="0 0 24 24"><path d="M12 20S4 14.7 4 9.2A4.2 4.2 0 0 1 12 7.5 4.2 4.2 0 0 1 20 9.2C20 14.7 12 20 12 20Z"/></svg>',
  ban:'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="m6.5 6.5 11 11"/></svg>',
  check:'<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  chev:'<svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
  plus:'<svg viewBox="0 0 24 24"><path d="M12 4v16M4 12h16"/></svg>',
};

/* ---------- state & transport ---------- */
const S={tab:'search',view:null,me:{},channels:[],deals:[],selected:null,dealsMode:null,busy:false,epoch:0,queue:Promise.resolve()};
const showError=msg=>{errorBox.hidden=!msg;errorBox.textContent=msg||''};
function toast(text){const t=$('#toast');t.textContent=text;t.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>t.hidden=true,2400)}
async function api(path,method='GET',body){
  const res=await fetch('/api'+path,{method,headers:{'X-Telegram-Init-Data':tg?.initData||'','Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await res.json().catch(()=>({}));
  if(!res.ok)throw Error(data.error||'Ошибка сервера');return data;
}
async function run(fn){
  if(S.busy)return;S.busy=true;showError('');
  try{await fn()}catch(err){showError(err.message)}finally{S.busy=false}
}
// swipes are applied instantly in the UI; requests go out one by one in the background
function enqueue(fn){S.queue=S.queue.then(fn).catch(err=>{showError(err.message);load()})}
const haptic=(k='light')=>tg?.HapticFeedback?.impactOccurred(k);

const photoCache=new Map();
function photoUrl(ch){
  if(!ch.photo)return Promise.resolve(null);
  const key=ch.id+':'+ch.photo;
  if(!photoCache.has(key))photoCache.set(key,fetch(`/api/channels/${ch.id}/photo`,{headers:{'X-Telegram-Init-Data':tg?.initData||''}})
    .then(r=>r.ok?r.blob():Promise.reject()).then(b=>URL.createObjectURL(b)).catch(()=>null));
  return photoCache.get(key);
}

/* ---------- shared building blocks ---------- */
const tiles=(items,cls='')=>h('div',{class:'tiles'},items.length?items.map(x=>h('span',{class:'tile '+cls},x)):h('span',{class:'tile none'},'—'));
const heading=(html,sub)=>h('div',{class:'fade'},h('h1',{class:'title'},html),sub&&h('p',{class:'sub'},sub));
const mark=t=>h('span',{class:'mark'},t);
const btn=(label,cls,fn,arrow)=>{const b=h('button',{type:'button',class:'btn '+cls,onclick:fn},label);if(arrow)b.append(raw(PIXEL_ARROW));return b};
function empty(mood,title,text,action){return h('div',{class:'empty fade'},mascot(mood),h('h2',{},title),h('p',{},text),action)}
function cover(ch,badge,extra){
  const c=h('div',{class:'cover plain'},h('div',{class:'top'},badge&&h('span',{class:'sticker'},badge),extra),
    h('div',{},h('h2',{},ch.title),ch.username&&h('span',{class:'handle'},'@'+ch.username)));
  c.append(mascot('smug'));
  photoUrl(ch).then(u=>{if(u){c.style.setProperty('--photo',`url("${u}")`);c.classList.remove('plain');c.classList.add('photo');c.querySelector('.mascot')?.remove()}});
  return c;
}
function facts(ch){
  const cell=(v,l)=>h('div',{},h('b',{},v),h('small',{},l));
  return h('div',{class:'facts'},cell(fmt(ch.subs_count),'подписчиков'),cell(ch.min_subs?'от '+fmt(ch.min_subs):'любой',ch.min_subs?'порог':'порог'),cell(ch.vp_duration_hours+' ч','размещение'));
}

/* ---------- original post formatting: entities, premium emoji ---------- */
const emojiData=new Map();let emojiBatch=[],emojiTimer=0;
function emojiNode(span,id){
  const apply=()=>{const d=emojiData.get(id);if(!d)return;const fall=span.textContent;
    let el;if(d.t==='video'){el=h('video',{src:d.u,autoplay:true,loop:true,playsinline:true});el.muted=true}else el=h('img',{src:d.u,alt:fall});
    span.replaceChildren(el);span.classList.add('ready')};
  if(emojiData.has(id))return apply();
  emojiBatch.push([id,apply]);clearTimeout(emojiTimer);
  emojiTimer=setTimeout(async()=>{
    const batch=emojiBatch;emojiBatch=[];const ids=[...new Set(batch.map(x=>x[0]))].filter(x=>!emojiData.has(x));
    try{const map=ids.length?await api('/emoji','POST',{ids}):{};for(const x of ids)emojiData.set(x,map[x]||null)}catch{}
    batch.forEach(([,fn])=>fn());
  },30);
}
function safeHref(u){u=String(u||'');return /^(https?:\/\/|tg:\/\/)/i.test(u)?u:/^[\w.-]+\.[a-z]{2,}(\/|$)/i.test(u)?'https://'+u:null}
function link(href,kids){
  const a=h('a',{class:'tl',href,target:'_blank',rel:'noopener noreferrer'},kids);
  a.onclick=ev=>{ev.stopPropagation();if(!tg)return;ev.preventDefault();/^https?:\/\/(t|telegram)\.me\//i.test(href)?tg.openTelegramLink(href):tg.openLink(href)};
  return a;
}
function wrap(ent,node,seg){
  switch(ent.type){
    case 'bold':return h('strong',{},node);
    case 'italic':return h('em',{},node);
    case 'underline':return h('u',{},node);
    case 'strikethrough':return h('s',{},node);
    case 'code':return h('code',{},node);
    case 'pre':return h('span',{class:'pre'},node);
    case 'blockquote':case 'expandable_blockquote':return h('span',{class:'bq'},node);
    case 'spoiler':return h('span',{class:'spoiler',onclick:ev=>{if(ev.currentTarget.classList.contains('shown'))return;ev.stopPropagation();ev.currentTarget.classList.add('shown')}},node);
    case 'text_link':{const u=safeHref(ent.url);return u?link(u,node):node}
    case 'url':{const u=safeHref(seg);return u?link(u,node):node}
    case 'mention':return link('https://t.me/'+seg.replace(/^@/,''),node);
    case 'email':return link('mailto:'+seg,node);
    case 'hashtag':case 'cashtag':case 'bot_command':case 'phone_number':return h('span',{class:'hash'},node);
    default:return node;
  }
}
// Telegram entity offsets are UTF-16 units, exactly what JS strings index by
function richText(text,ents){
  ents=(ents||[]).filter(e=>e.offset>=0&&e.length>0&&e.offset<text.length);
  if(!ents.length)return document.createTextNode(text);
  const cuts=new Set([0,text.length]);
  for(const e of ents){cuts.add(e.offset);cuts.add(Math.min(text.length,e.offset+e.length))}
  const pts=[...cuts].sort((a,b)=>a-b),out=h('span');
  for(let k=0;k<pts.length-1;k++){
    const a=pts[k],b=pts[k+1],seg=text.slice(a,b);
    const active=ents.filter(e=>e.offset<=a&&e.offset+e.length>=b).sort((x,y)=>x.offset-y.offset||y.length-x.length);
    const emo=active.find(e=>e.type==='custom_emoji');
    let node=document.createTextNode(seg);
    if(emo){node=h('span',{class:'cem'},node);emojiNode(node,emo.custom_emoji_id)}
    for(const e of active.filter(e=>e!==emo).reverse())node=wrap(e,node,seg);
    out.append(node);
  }
  return out;
}

// the RT post, quoted in place: shown unfolded with its original formatting; tap the header to fold
function quote(ch,{folded=false}={}){
  const open=h('a',{class:'link',href:ch.rt_url,target:'_blank',rel:'noopener',onclick:ev=>{ev.stopPropagation();if(tg?.openTelegramLink){ev.preventDefault();tg.openTelegramLink(ch.rt_url)}}},'Открыть в Telegram ↗');
  const kind={photo:'фото',video:'видео',animation:'гиф',document:'файл',audio:'аудио',voice:'голосовое',sticker:'стикер'}[ch.rt_media];
  const note=ch.rt_text?null:(ch.rt_synced?'Пост без текста.':'Превью ещё готовится — обновите приложение через минуту.');
  const body=h('div',{class:'q-text'+(note?' soft':'')},note||richText(ch.rt_text,ch.rt_entities));
  const q=h('div',{class:'quote'+(folded?'':' open'),role:'button',tabindex:0,'aria-expanded':String(!folded)},
    h('div',{class:'q-head'},h('span',{},'РТ-пост'+(kind?' · '+kind:'')),raw(I.chev)),body,h('div',{class:'q-more'},'развернуть'),h('div',{class:'q-foot'},open));
  const toggle=()=>{q.setAttribute('aria-expanded',String(q.classList.toggle('open')))};
  q.onclick=toggle;q.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();toggle()}};
  return q;
}
function businessCard(ch,{badge,terms}={}){
  const test=ch.own?h('span',{class:'sticker test'},'ваш · тест'):null;
  const card=h('article',{class:'paper'},cover(ch,badge,test),
    h('div',{class:'inner'},facts(ch),
      h('div',{class:'cap'},'Тематика'),tiles(ch.tags),
      h('div',{class:'cap'},'Не рекламирует'),tiles(ch.dni_words,'no'),
      terms&&h('div',{class:'terms'},terms),quote(ch)));
  return card;
}

/* ---------- swipe deck (Tinder-style) ---------- */
function deck({items,render,actions,labels,empty:emptyNode,onPick,hint}){
  const root=h('div',{class:'deck'}),stage=h('div',{class:'stage'}),bar=h('div',{class:'deck-actions'});
  let i=0,locked=false,inertia=0;
  const byDir=d=>actions.find(a=>a.dir===d&&!a.aux);
  root.append(stage,bar,hint&&h('p',{class:'hint'},hint));
  for(const a of actions)bar.append(h('button',{type:'button',class:'act '+(a.cls||''),'aria-label':a.label,onclick:()=>commit(a)},h('span',{class:'c'},raw(a.icon)),a.label));
  function paint(){
    stage.replaceChildren();
    if(i>=items.length){root.replaceChildren(emptyNode());return}
    if(items[i+1])stage.append(h('div',{class:'ghost'}));
    const card=render(items[i]);card.classList.add('front');
    card.append(h('div',{class:'stamp yes'},labels.right),h('div',{class:'stamp no'},labels.left));
    gesture(card);stage.append(card);
  }
  function commit(action){
    if(locked||i>=items.length)return;
    if(action.confirm&&!window.confirm(action.confirm))return;
    locked=true;haptic();
    const card=stage.querySelector('.front'),item=items[i],out=action.dir==='left'?-1:1;
    card.classList.remove('back');card.classList.add('fly');
    card.style.transform=`translate(${out*130}vw,40px) rotate(${out*22}deg)`;card.style.opacity='0';
    setTimeout(()=>{i++;locked=false;paint();onPick(item,action.id,items.length-i)},230);
  }
  function gesture(card){
    let sx=0,sy=0,dx=0,mode=null,t0=0,lastY=0,lastT=0,vy=0,down=false,moved=false;
    const yes=card.querySelector('.stamp.yes'),no=card.querySelector('.stamp.no');
    const need=()=>Math.max(150,card.offsetWidth*.45);   // deliberate pull: ~45% of the card width
    card.addEventListener('pointerdown',ev=>{
      if(locked)return;cancelAnimationFrame(inertia);
      down=true;mode=null;moved=false;sx=ev.clientX;sy=lastY=ev.clientY;dx=0;t0=lastT=Date.now();vy=0;card.classList.remove('back','fly');
    });
    card.addEventListener('pointermove',ev=>{
      if(!down)return;const x=ev.clientX-sx,y=ev.clientY-sy;
      if(!mode){ // lock the axis once, so a diagonal finger never both drags and scrolls
        if(Math.hypot(x,y)<10)return;
        mode=Math.abs(x)>Math.abs(y)*1.3?'h':'v';moved=true;
        if(mode==='h')card.setPointerCapture?.(ev.pointerId);
      }
      if(mode==='v'){const now=Date.now();window.scrollBy(0,lastY-ev.clientY);vy=(lastY-ev.clientY)/Math.max(1,now-lastT);lastY=ev.clientY;lastT=now;return}
      dx=x;card.style.transform=`translate(${dx*.85}px,${y*.1}px) rotate(${dx/22}deg)`;
      const k=Math.min(1,Math.max(0,(Math.abs(dx)-30)/(need()-30)));
      yes.style.opacity=dx>0?k:0;no.style.opacity=dx<0?k:0;
    });
    const end=()=>{
      if(!down)return;down=false;
      if(mode==='v'){const step=()=>{window.scrollBy(0,vy*16);vy*=.94;if(Math.abs(vy)>.02)inertia=requestAnimationFrame(step)};step();return}
      if(mode!=='h')return;
      const fast=Math.abs(dx)/(Date.now()-t0+1)>1.1&&Math.abs(dx)>110;
      if(Math.abs(dx)>need()||fast){const a=byDir(dx>0?'right':'left');if(a)return commit(a)}
      card.classList.add('back');card.style.transform='';yes.style.opacity=no.style.opacity=0;
    };
    card.addEventListener('pointerup',end);card.addEventListener('pointercancel',end);
    card.addEventListener('click',ev=>{if(moved){ev.stopPropagation();ev.preventDefault();moved=false}},true);
  }
  root.keyHandler=ev=>{if(ev.key==='ArrowRight')commit(byDir('right'));if(ev.key==='ArrowLeft')commit(byDir('left'))};
  paint();return root;
}
document.addEventListener('keydown',ev=>{const d=content.querySelector('.deck');d?.keyHandler?.(ev)});

/* ---------- screens ---------- */
function navigate(tab){S.tab=tab;S.view=null;render()}
document.querySelectorAll('nav button').forEach(n=>n.onclick=()=>navigate(n.dataset.tab));
$('#refresh').onclick=()=>run(load);
tg?.BackButton?.onClick(()=>{S.view=null;render()});

async function load(){
  const [me,channels,deals]=await Promise.all([api('/me'),api('/channels'),api('/deals')]);
  Object.assign(S,{me,channels,deals});
  if(!channels.some(c=>c.id===S.selected))S.selected=channels[0]?.id??null;
  updateChrome();await render();
}
function updateChrome(){
  const n=S.deals.filter(d=>d.incoming&&d.status==='pending').length,c=$('#count');
  c.hidden=!n;c.textContent=n;$('#admin-chip').hidden=!S.me.admin_mode;
}
async function render(){
  const my=++S.epoch;content.replaceChildren();showError('');
  document.querySelectorAll('nav button').forEach(n=>n.classList.toggle('on',n.dataset.tab===S.tab));
  if(S.view)tg?.BackButton?.show();else tg?.BackButton?.hide();
  window.scrollTo(0,0);
  if(S.view?.name==='history')return historyScreen(my);
  if(S.view?.name==='add')return content.append(addScreen());
  if(S.view?.name==='edit')return content.append(editScreen(S.channels.find(c=>c.id===S.view.id)));
  if(S.tab==='channels')return content.append(...channelsScreen());
  if(S.tab==='deals')return content.append(...dealsScreen());
  await searchScreen(my);
}

/* search */
async function searchScreen(my){
  content.append(heading(['Найти ',mark('партнёра')],'Свайп вправо — предложить ВП, влево — пропустить.'));
  if(!S.channels.length)return content.append(empty('think','Сначала добавьте канал','Нужен ваш канал и РТ-пост — по ним мы найдём пару.',btn('Добавить канал','lime',openAdd,true)));
  if(S.channels.length>1)content.append(h('div',{class:'chiprow'},S.channels.map(c=>h('button',{class:'pick'+(c.id===S.selected?' on':''),onclick:()=>{S.selected=c.id;render()}},c.title))));
  const own=S.channels.find(c=>c.id===S.selected);
  if(!own.is_active)return content.append(empty('smug','Поиск на паузе','Канал выключен — включите его в настройках.',btn('Настройки канала','line',()=>openEdit(own.id))));
  const holder=h('div',{},h('div',{class:'skeleton'}));content.append(holder);
  content.append(h('div',{class:'after-deck'},btn('Пропущенные ранее','line block',()=>{S.view={name:'history'};render()})));
  try{
    const rows=await api(`/channels/${own.id}/candidates`);if(my!==S.epoch)return;
    holder.replaceChildren(deck({
      items:rows,render:c=>businessCard(c,{badge:own.tags.some(t=>c.tags.includes(t))?'общие теги':'подходит по условиям'}),
      labels:{right:'ВП!',left:'Мимо'},
      hint:'тяните карточку, чтобы выбрать',
      actions:[{id:'dislike',dir:'left',label:'Мимо',icon:I.close,cls:'no'},{id:'ban',dir:'left',aux:true,label:'В ЧС',icon:I.ban,cls:'sm',confirm:'Добавить канал в постоянный ЧС?'},{id:'like',dir:'right',label:'Предложить',icon:I.heart,cls:'big'}],
      empty:()=>empty('cheer','Пока всё','Новые каналы и доступные повторные ВП появятся здесь.',btn('Обновить','line',()=>run(load))),
      onPick:(c,action)=>enqueue(async()=>{await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action});if(action==='like')toast('Заявка отправлена')}),
    }));
  }catch(err){if(my===S.epoch){holder.replaceChildren();showError(err.message)}}
}


/* skipped earlier: take a skip back and propose a VP after all */
async function historyScreen(my){
  content.append(heading(['Пропущенные ',mark('ранее')],'Передумали? Предложите ВП тем, кого смахнули влево.'));
  const own=S.channels.find(c=>c.id===S.selected);
  if(!own)return content.append(empty('think','Нет каналов','Сначала добавьте канал.'));
  const list=h('div',{class:'stack'},h('div',{class:'skeleton',style:'height:180px'}));content.append(list);
  try{
    const rows=await api(`/channels/${own.id}/history`);if(my!==S.epoch)return;
    list.replaceChildren(...(rows.length?rows.map(c=>{
      const card=h('article',{class:'panel ch dark-panel fade'},cover(c,'пропущен'),
        h('div',{class:'mini'},h('span',{},h('b',{},fmt(c.subs_count)),' подписчиков'),'·',h('span',{},h('b',{},c.vp_duration_hours+' ч'))),tiles(c.tags),quote(c,{folded:true}),
        btn('Предложить ВП','lime block',()=>run(async()=>{
          await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action:'like',revive:true});
          toast('Заявка отправлена');card.remove();if(!list.children.length)list.append(empty('cheer','Пусто','Пропущенных кандидатов больше нет.'))})));
      return card}):[empty('smug','Пусто','Пропущенных кандидатов, которым можно предложить ВП, сейчас нет.')]));
  }catch(err){if(my===S.epoch){list.replaceChildren();showError(err.message)}}
}

/* deals */
const STATUS={pending:'ждёт ответа',approved:'в работе',completed:'завершён',cancelled:'отменён'};
const POST_STATUS={waiting_publish:'ждёт публикации',publishing:'публикуется',published:'опубликован',deleted:'удалён',failed:'ошибка'};
function dealsScreen(){
  const out=[heading(['Заяв',mark('ки')],'Входящие предложения и история ВП.')];
  const pending=S.deals.filter(d=>d.incoming&&d.status==='pending');
  const mode=S.dealsMode||(pending.length?'swipe':'list');
  out.push(h('div',{class:'seg'},
    h('button',{class:mode==='swipe'?'on':'',onclick:()=>{S.dealsMode='swipe';render()}},'Свайпы',pending.length?h('b',{},pending.length):null),
    h('button',{class:mode==='list'?'on':'',onclick:()=>{S.dealsMode='list';render()}},'Список',h('b',{},S.deals.length))));
  if(mode==='swipe'){
    out.push(pending.length?deck({
      items:pending,labels:{right:'Беру',left:'Нет'},hint:'вправо — принять · влево — отклонить',
      render:d=>businessCard(d.partner,{badge:'заявка',terms:[h('b',{},'Условия. '),`Ваш пост в «${d.partner.title}» — ${d.a_duration} ч, пост партнёра у вас — ${d.b_duration} ч.`]}),
      actions:[{id:'no',dir:'left',label:'Отклонить',icon:I.close,cls:'no'},{id:'yes',dir:'right',label:'Принять',icon:I.check,cls:'big'}],
      empty:()=>empty('cheer','Все разобраны','Новых входящих заявок нет.',btn('Весь список','line',()=>{S.dealsMode='list';render()})),
      onPick:(d,action)=>{const accept=action==='yes';d.status=accept?'approved':'cancelled';updateChrome();
        enqueue(async()=>{await api(`/deals/${d.id}/decision`,'POST',{accept});toast(accept?'ВП принят — публикации в очереди':'Заявка отклонена')})},
    }):empty('smug','Входящих нет','Предложите ВП в поиске — ответ придёт сюда и в чат.',btn('Найти партнёра','lime',()=>navigate('search'),true)));
    return out;
  }
  if(!S.deals.length)return [...out,empty('think','Заявок нет','Свайпните вправо подходящий канал в поиске.',btn('Найти партнёра','lime',()=>navigate('search'),true))];
  const list=h('div',{class:'stack'});
  for(const d of [...S.deals].sort((a,b)=>Number(b.incoming&&b.status==='pending')-Number(a.incoming&&a.status==='pending'))){
    const p=d.partner,card=h('article',{class:'panel deal dark-panel fade'},
      h('div',{class:'head'},h('div',{},h('div',{class:'when'},(d.incoming?'входящая':'исходящая')+' · '+time(d.created_at)),h('h3',{},d.a_title+' ↔ '+d.b_title)),
        h('span',{class:'state s-'+d.status},STATUS[d.status]||d.status)),
      h('div',{class:'mini muted',style:'font-size:12.5px'},`${d.a_title}: ${d.a_duration} ч · ${d.b_title}: ${d.b_duration} ч · ПДП партнёра ${fmt(p.subs_count)}`),
      tiles(p.tags),quote(p));
    if(d.incoming&&d.status==='pending')card.append(h('div',{class:'row'},
      btn('Отклонить','line',()=>decide(d,false)),btn('Принять','lime',()=>decide(d,true))));
    if(d.posts.length)card.append(h('div',{class:'timeline'},d.posts.map(x=>h('div',{},h('b',{},x.title+' · '+(POST_STATUS[x.status]||x.status)),
      h('div',{},'публикация '+time(x.published_at||x.scheduled_publish_at)+' · удаление '+time(x.scheduled_delete_at))))));
    list.append(card);
  }
  return [...out,list];
}
const decide=(d,accept)=>run(async()=>{await api(`/deals/${d.id}/decision`,'POST',{accept});toast(accept?'ВП принят':'Заявка отклонена');await load()});

/* channels */
function channelsScreen(){
  const out=[heading(['Мои ',mark('каналы')],'Визитки и условия взаимного пиара.')];
  const list=h('div',{class:'stack'});
  for(const c of S.channels){
    const cv=cover(c,null,h('span',{class:'state'+(c.is_active?'':' off')},c.is_active?'в поиске':'пауза'));
    list.append(h('article',{class:'panel ch dark-panel fade'},cv,
      h('div',{class:'mini'},h('span',{},h('b',{},fmt(c.subs_count)),' подписчиков'),'·',h('span',{},'порог ',h('b',{},fmt(c.min_subs))),'·',h('span',{},h('b',{},c.vp_duration_hours+' ч'))),
      tiles(c.tags),quote(c),btn('Настроить визитку','line block',()=>openEdit(c.id))));
  }
  list.append(h('button',{class:'add-tile',onclick:openAdd},raw(I.plus),'Добавить канал',h('small',{},'без выхода из приложения')));
  if(S.me.admin_available)list.append(adminBox());
  return [...out,list];
}
function adminBox(){
  const on=!!S.me.admin_mode;
  return h('div',{class:'admin-box'},h('div',{},h('b',{},'Админ-режим'),h('small',{},'Не фильтровать каналы по владельцу: ваши собственные каналы матчатся друг с другом — для проверки механики одним аккаунтом.')),
    h('button',{class:'switch'+(on?' on':''),role:'switch','aria-checked':on,'aria-label':'Админ-режим',onclick:()=>run(async()=>{
      await api('/admin_mode','POST',{enabled:!on});toast(!on?'Админ-режим включён':'Админ-режим выключен');await load()})}));
}
const openAdd=()=>{S.view={name:'add'};render()};
const openEdit=id=>{S.view={name:'edit',id};render()};

function fieldBlock(label,input,hint){return h('div',{class:'field'},h("label",{},label),input,hint&&h('small',{},hint))}
function input(type,value,props){return h('input',{type,value:value??'',autocomplete:'off',...props})}
function durationPicker(value){
  let v=value;const wrap=h('div',{class:'seg',style:'margin:0'});
  const paint=()=>wrap.replaceChildren(...[12,24].map(x=>h('button',{type:'button',class:x===v?'on':'',onclick:()=>{v=x;paint()}},x+' часов')));
  paint();wrap.value=()=>v;return wrap;
}
function rulesFields(c){
  const f={tags:input('text',c?.tags.join(', '),{required:true,placeholder:'геншин, арты, конфешен'}),
    dni:input('text',c?.dni_words.join(', '),{placeholder:'казино, ставки'}),
    min:input('number',c?.min_subs??0,{required:true,min:0,max:100000000,step:1,inputmode:'numeric'}),dur:durationPicker(c?.vp_duration_hours??24)};
  const nodes=[fieldBlock('Теги',f.tags,'Через запятую. Общие теги поднимают канал выше в выдаче.'),fieldBlock('DNI — не рекламируем',f.dni,'Слова и фразы, которых не должно быть в названии и тегах партнёра.'),
    fieldBlock('Минимум подписчиков у партнёра',f.min),fieldBlock('Сколько живёт чужой пост у вас',f.dur)];
  return {f,nodes};
}
function addScreen(){
  const {f,nodes}=rulesFields(null);
  const link=input('url',null,{required:true,placeholder:'https://t.me/ваш_канал/123',inputmode:'url'});
  const bot=S.me.bot?'@'+S.me.bot:'бота';
  const submit=h('button',{type:'submit',class:'btn lime block'},'Проверить и добавить');
  const form=h('form',{class:'fade'},
    h('div',{class:'steps'},h('div',{},h('b',{},'1'),h('span',{},'Добавьте '+bot+' в администраторы канала с правами «публикация» и «удаление сообщений».')),
      h('div',{},h('b',{},'2'),h('span',{},'Скопируйте ссылку на ваш РТ-пост (одиночное сообщение): «Копировать ссылку» на посте.')),
      h('div',{},h('b',{},'3'),h('span',{},'Вставьте её сюда — канал определится по ссылке.'))),
    fieldBlock('Ссылка на РТ-пост',link,'Канал и пост проверятся автоматически.'),...nodes,submit,
    btn('Назад','line block',()=>{S.view=null;render()}));
  form.onsubmit=ev=>{ev.preventDefault();submit.disabled=true;submit.textContent='Проверяю канал…';
    run(async()=>{try{await api('/channels','POST',{post_link:link.value,tags:f.tags.value,dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value()});
      toast('Канал добавлен');S.view=null;S.tab='channels';await load()}finally{submit.disabled=false;submit.textContent='Проверить и добавить'}})};
  return h('div',{},heading(['Новый ',mark('канал')],'Всё делается здесь — в чат возвращаться не нужно.'),form);
}
function editScreen(c){
  if(!c){S.view=null;return h('div')}
  const {f,nodes}=rulesFields(c);
  const interval=input('number',c.post_interval_minutes,{required:true,min:1,max:1440,step:1,inputmode:'numeric'});
  const link=input('url',null,{placeholder:'https://t.me/'+(c.username||'канал')+'/456',inputmode:'url'});
  const active=h('button',{type:'button',class:'switch'+(c.is_active?' on':''),role:'switch','aria-checked':c.is_active});
  let on=c.is_active;active.onclick=()=>{on=!on;active.classList.toggle('on',on);active.setAttribute('aria-checked',on)};
  const save=h('button',{type:'submit',class:'btn lime block'},'Сохранить');
  const form=h('form',{class:'fade'},
    h('div',{class:'paper'},cover(c),h('div',{class:'inner'},quote(c))),
    fieldBlock('Заменить РТ-пост (ссылка)',link,'Оставьте пустым, чтобы не менять. Пост — из этого же канала.'),
    ...nodes,fieldBlock('Интервал между публикациями, мин',interval),
    h('div',{class:'admin-box'},h('div',{},h('b',{},'Участвую в поиске'),h('small',{},'Выключите, чтобы поставить визитку на паузу.')),active),
    save,btn('Назад','line block',()=>{S.view=null;render()}));
  form.onsubmit=ev=>{ev.preventDefault();save.disabled=true;
    run(async()=>{try{await api('/channels/'+c.id,'PUT',{tags:f.tags.value,dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value(),interval:Number(interval.value),active:on,post_link:link.value});
      toast('Сохранено');S.view=null;await load()}finally{save.disabled=false}})};
  return h('div',{},heading(['Визитка ',mark('канала')],c.title),form);
}

/* ---------- boot ---------- */
const startTab=new URLSearchParams(location.search).get('tab');
if(['search','deals','channels'].includes(startTab))S.tab=startTab;
if(!tg?.initData){content.append(empty('think','Откройте в Telegram','Для доступа к каналам запустите приложение из меню бота.'))}
else run(load);
