'use strict';
const tg=window.Telegram?.WebApp;
try{tg?.ready();tg?.expand();tg?.disableVerticalSwipes?.();tg?.setHeaderColor?.('#1b1d18');tg?.setBackgroundColor?.('#1b1d18')}catch{}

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
const SPRITE={smug:'shrug',think:'wave',cheer:'happy'};   // kaomoji: ¯\_(ツ)_/¯  (^‿^)ノ  {^▽^}
const mascot=(mood='smug')=>h('img',{class:'mascot '+(SPRITE[mood]||mood),src:`/static/mascot/${SPRITE[mood]||mood}.webp`,alt:'',draggable:'false'});
const PIXEL_ARROW='<svg class="px" viewBox="0 0 16 12" aria-hidden="true"><path d="M0 5h12V3h2v2h-2V3h-2V1h2v2h2v2h2v2h-2v2h-2v2h-2V9h2V7h-2v2H0z" fill="currentColor"/></svg>';

/* pixel icons: drawn on a grid, so they stay crisp at any size */
const pix=rows=>{const H=rows.length,W=rows[0].length;let d='';
  rows.forEach((r,y)=>{for(let x=0;x<W;x++)if(r[x]==='#')d+=`M${x} ${y}h1v1h-1z`});
  return `<svg viewBox="0 0 ${W} ${H}" shape-rendering="crispEdges" aria-hidden="true"><path d="${d}"/></svg>`};
const grid=(W,H,fn)=>Array.from({length:H},(_,y)=>Array.from({length:W},(_,x)=>fn(x,y)?'#':'.').join(''));
const ringAt=(cx,cy,r,t=.8)=>(x,y)=>Math.abs(Math.hypot(x-cx,y-cy)-r)<t;
const I={
  search:pix(['..#####......','.#######.....','##.....##....','##.....##....','##.....##....','##.....##....','##.....##....','.#######.....','..#####.##...','.......####..','........####.','.........####','..........###']),
  deals:pix(['##############','#............#','##..........##','#.##......##.#','#..###..###..#','#....####....#','#............#','#............#','##############']),
  channels:pix(grid(14,13,(x,y)=>(x<=3&&Math.abs(y-6)<=1.6)||(x>=3&&x<=10&&Math.abs(y-6)<=1.6+(x-3)*.5)||(x===12&&Math.abs(y-6)<=5.1)||(x>=2&&x<=3&&y>=8&&y<=11))),
  refresh:pix(grid(13,13,(x,y)=>{const a=Math.atan2(y-6.5,x-6.5);return ringAt(6,6.5,4.7)(x,y)&&!(a>-1.25&&a<-.25)})
    .map((r,y)=>y===1?r.slice(0,9)+'###'+r.slice(12):y===2?r.slice(0,10)+'##'+r.slice(12):y===3?r.slice(0,11)+'#'+r.slice(12):r)),
  close:pix(grid(10,10,(x,y)=>Math.abs(x-y)<=.6||Math.abs(x+y-9)<=.6||(Math.abs(x-y)<=1.1&&x>0&&x<9&&y>0&&y<9)||(Math.abs(x+y-9)<=1.1&&x>0&&x<9&&y>0&&y<9))),
  heart:pix(['.###...###.','#####.#####','###########','###########','.#########.','..#######..','...#####...','....###....','.....#.....']),
  ban:pix(grid(13,13,(x,y)=>ringAt(6,6,5.3)(x,y)||Math.abs(x-y)<=1.1&&x>=2&&x<=10)),
  check:pix(['.........##','........###','#......###.','##....###..','.##..###...','..#####....','...###.....','....#......']),
  plus:pix(grid(11,11,(x,y)=>(x>=4&&x<=6)||(y>=4&&y<=6))),
  clock:pix(grid(13,13,(x,y)=>ringAt(6,6,5.4)(x,y)||(x===6&&y>=2&&y<=6)||(y===6&&x>=6&&x<=9))),
  chev:pix(['#.....#','##...##','.##.##.','..###..','...#...']),
};

document.querySelectorAll('[data-ico]').forEach(n=>n.innerHTML=I[n.dataset.ico].replace('<svg','<svg fill="currentColor"'));

/* ---------- state & transport ---------- */
const S={tab:'search',view:null,me:{},channels:[],deals:[],selected:null,dealsMode:null,dealsChannel:null,searchMode:{},searched:new Set(),busy:false,epoch:0,queue:Promise.resolve()};
const showError=msg=>{errorBox.hidden=!msg;errorBox.textContent=msg||''};
function toast(text){const t=$('#toast');t.textContent=text;t.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>t.hidden=true,2600)}
async function api(path,method='GET',body){
  const res=await fetch('/api'+path,{method,headers:{'X-Telegram-Init-Data':tg?.initData||'','Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await res.json().catch(()=>({}));
  if(!res.ok)throw Error(data.error||'Ошибка сервера');return data;
}
const TZ=Intl.DateTimeFormat().resolvedOptions().timeZone||'Europe/Moscow';
// one action at a time; while it runs the screen is dimmed and taps are ignored, so a slow save never looks like a freeze
async function run(fn){
  if(S.busy)return;S.busy=true;document.body.classList.add('busy');showError('');
  try{await fn()}catch(err){showError(err.message);window.scrollTo({top:0,behavior:'smooth'})}
  finally{S.busy=false;document.body.classList.remove('busy')}
}
function replaceChannel(ch){const old=S.channels.find(c=>c.id===ch.id);ch.auto=old?.auto??false;S.channels=S.channels.map(c=>c.id===ch.id?ch:c)}
// swipes are applied instantly in the UI; requests go out one by one in the background
function enqueue(fn){S.queue=S.queue.then(fn).catch(err=>{showError(err.message);load()})}
const haptic=(k='light')=>tg?.HapticFeedback?.impactOccurred(k);

const photoCache=new Map();
function photoUrl(ch){
  if(!ch.photo)return Promise.resolve(null);
  const key=ch.id+':'+ch.photo;
  if(!photoCache.has(key))photoCache.set(key,fetch(`/api/channels/${ch.id}/photo?v=${ch.photo}`,{headers:{'X-Telegram-Init-Data':tg?.initData||''}})
    .then(r=>r.ok?r.blob():Promise.reject()).then(b=>URL.createObjectURL(b)).catch(()=>{photoCache.delete(key);return null}));
  return photoCache.get(key);
}

/* ---------- the RT post in its original formatting ---------- */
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
function wrap(ent,kids,seg){
  switch(ent.type){
    case 'bold':return h('strong',{},kids);
    case 'italic':return h('em',{},kids);
    case 'underline':return h('u',{},kids);
    case 'strikethrough':return h('s',{},kids);
    case 'code':return h('code',{},kids);
    case 'pre':return h('span',{class:'pre'},kids);
    case 'blockquote':case 'expandable_blockquote':return h('span',{class:'bq'},kids);
    case 'spoiler':return h('span',{class:'spoiler',onclick:ev=>{if(ev.currentTarget.classList.contains('shown'))return;ev.stopPropagation();ev.currentTarget.classList.add('shown')}},kids);
    case 'custom_emoji':{const s=h('span',{class:'cem'},kids);emojiNode(s,ent.custom_emoji_id);return s}
    case 'text_link':{const u=safeHref(ent.url);return u?link(u,kids):kids}
    case 'url':{const u=safeHref(seg);return u?link(u,kids):kids}
    case 'mention':return link('https://t.me/'+seg.replace(/^@/,''),kids);
    case 'email':return link('mailto:'+seg,kids);
    case 'hashtag':case 'cashtag':case 'bot_command':case 'phone_number':return h('span',{class:'hash'},kids);
    default:return kids;
  }
}
const BLOCK=new Set(['blockquote','expandable_blockquote','pre']);
const byStart=(x,y)=>x.offset-y.offset||y.length-x.length;
// Entities form a tree: each one wraps everything nested inside it, so a quote with bold/italic
// inside stays ONE quote. Offsets are UTF-16 units — exactly how JS strings are indexed.
function tree(text,ents,start,end){
  const out=[];let pos=start,dropLead=false;
  const plain=(a,b,dropTail)=>{let s=text.slice(a,b);
    if(dropLead&&s[0]==='\n')s=s.slice(1);if(dropTail&&s.endsWith('\n'))s=s.slice(0,-1);
    dropLead=false;if(s)out.push(document.createTextNode(s))};
  ents=[...ents].sort(byStart);
  while(ents.length){
    const e=ents.shift(),eEnd=e.offset+e.length,block=BLOCK.has(e.type);
    if(e.offset>pos)plain(pos,e.offset,block);
    const inner=[],rest=[];
    for(const x of ents){const xEnd=x.offset+x.length;
      if(x.offset>=eEnd)rest.push(x);
      else if(xEnd<=eEnd)inner.push(x);
      else{inner.push({...x,length:eEnd-x.offset});rest.push({...x,offset:eEnd,length:xEnd-eEnd})}}  // crossing entity: split
    ents=rest.sort(byStart);
    out.push(wrap(e,tree(text,inner,e.offset,eEnd),text.slice(e.offset,eEnd)));
    pos=eEnd;dropLead=block;   // a block already breaks the line: skip one newline around it
  }
  if(pos<end)plain(pos,end,false);
  return out;
}
function richText(text,ents){
  ents=(ents||[]).filter(e=>e.offset>=0&&e.length>0&&e.offset<text.length).map(e=>({...e,length:Math.min(e.length,text.length-e.offset)}));
  return tree(text,ents,0,text.length);
}

/* ---------- shared building blocks ---------- */
const tiles=(items,cls='')=>h('div',{class:'tiles'},items.length?items.map(x=>h('span',{class:'tile '+cls},x)):h('span',{class:'tile none'},'—'));
const heading=(title,sub)=>h('div',{class:'fade intro'},h('h1',{class:'title'},title),sub&&h('p',{class:'sub'},sub));
const btn=(label,cls,fn,arrow)=>{const b=h('button',{type:'button',class:'btn '+cls,onclick:fn},label);if(arrow)b.append(raw(PIXEL_ARROW));return b};
function empty(mood,title,text,action){return h('div',{class:'empty fade'},mascot(mood),h('h2',{},title),h('p',{},text),action)}
const KIND={photo:'фото',video:'видео',animation:'гиф',document:'файл',audio:'аудио',voice:'голосовое',sticker:'стикер'};
function openPost(ch){return h('a',{class:'link',href:ch.rt_url,target:'_blank',rel:'noopener',onclick:ev=>{ev.stopPropagation();if(tg?.openTelegramLink){ev.preventDefault();tg.openTelegramLink(ch.rt_url)}}},'открыть ↗')}
// picture of the post at its own proportions: nothing is cropped
function media(ch){
  if(!ch.photo)return null;
  const box=h('div',{class:'media loading'});
  photoUrl(ch).then(u=>{if(!u)return box.remove();const img=h('img',{src:u,alt:'',draggable:'false'});
    img.onload=()=>box.classList.remove('loading');img.onerror=()=>{photoCache.delete(ch.id+':'+ch.photo);box.remove()};box.append(img)});
  return box;
}
function post(ch){
  const note=ch.rt_text?null:(ch.rt_synced?null:'Превью ещё готовится — обновите приложение через минуту.');
  return h('section',{class:'post'},
    h('div',{class:'post-top'},h('span',{class:'cap'},'РТ-пост'+(KIND[ch.rt_media]?' · '+KIND[ch.rt_media]:'')),openPost(ch)),
    media(ch),
    ch.rt_text?h('div',{class:'rt'},richText(ch.rt_text,ch.rt_entities)):note&&h('div',{class:'rt soft'},note));
}
function factsLine(ch){
  return h('div',{class:'facts'},h('span',{},h('b',{},fmt(ch.subs_count)),' подписчиков'),
    h('span',{},'порог ',h('b',{},ch.min_subs?fmt(ch.min_subs):'нет')),h('span',{},'размещение ',h('b',{},ch.vp_duration_hours+' ч')));
}
// the business card: who they are, their RT post proudly in the middle, then the rules
function businessCard(ch,{badge,status,terms,cls='',footer}={}){
  return h('article',{class:'card glass '+cls},
    h('header',{class:'bc-head'+(ch.photo?'':' with-mascot')},
      h('div',{class:'bc-id'},
        h('div',{class:'bc-badges'},status,badge&&h('span',{class:'badge'},badge),ch.own&&h('span',{class:'badge test'},'ваш · тест')),
        h('h2',{},ch.title),ch.username&&h('div',{class:'handle'},'@'+ch.username),ownerLine(ch)),
      ch.photo?null:mascot('cheer')),
    factsLine(ch),post(ch),
    ch.dni_words.length?h('div',{class:'rules'},h('div',{class:'cap'},'Не рекламирует'),tiles(ch.dni_words,'no')):null,
    terms&&h('div',{class:'terms'},terms),footer,ch.own?null:reportButton(ch));
}
function reportButton(ch){
  return h('button',{type:'button',class:'report',onclick:async ev=>{ev.stopPropagation();
    if(!await confirmAsk(`Пожаловаться на «${ch.title}»? Администраторы получат жалобу вместе с вашим именем.`))return;
    try{const r=await api(`/channels/${ch.id}/report`,'POST',{});toast(r.duplicate?'Вы уже жаловались на эту визитку':'Жалоба отправлена администраторам')}catch(err){showError(err.message)}}},'пожаловаться');
}
function ownerLine(ch){
  const a=ch.admin;if(!a)return null;
  const label=a.name||(a.username?'@'+a.username:'владелец');
  if(!a.username)return h('div',{class:'owner'},'админ · '+label);
  const href='https://t.me/'+a.username;
  return h('div',{class:'owner'},'админ · ',h('a',{href,target:'_blank',rel:'noopener',onclick:ev=>{ev.stopPropagation();if(tg?.openTelegramLink){ev.preventDefault();tg.openTelegramLink(href)}}},label));
}
const statusPill=(on,onText,offText)=>h('span',{class:'pill'+(on?' on':'')},on?onText:offText);

/* ---------- swipe deck (Tinder-style) ---------- */
function deck({items,render,actions,labels,empty:emptyNode,onPick,hint}){
  items=[...items];
  const root=h('div',{class:'deck'}),stage=h('div',{class:'stage'}),bar=h('div',{class:'deck-actions'});
  let i=0,locked=false;
  const byDir=d=>actions.find(a=>a.dir===d&&!a.aux);
  const parts=[stage,bar,hint&&h('p',{class:'hint'},hint)].filter(Boolean);
  root.append(...parts);
  for(const a of actions)bar.append(h('button',{type:'button',class:'act '+(a.cls||''),'aria-label':a.label,onclick:()=>commit(a)},h('span',{class:'c'},raw(a.icon)),a.label));
  function paint(){
    stage.replaceChildren();
    if(i>=items.length){root.replaceChildren(emptyNode());return}
    if(!stage.isConnected||stage.parentNode!==root)root.replaceChildren(...parts);
    if(items[i+1])stage.append(h('div',{class:'ghost'}));
    const card=render(items[i]);card.classList.add('front');
    card.append(h('div',{class:'stamp yes'},labels.right),h('div',{class:'stamp no'},labels.left));
    gesture(card);stage.append(card);
  }
  async function commit(action){
    if(locked||i>=items.length)return;
    if(action.confirm&&!window.confirm(action.confirm))return;
    let extra;
    if(action.prompt){locked=true;try{extra=await action.prompt(items[i])}finally{locked=false}if(extra==null)return}
    locked=true;haptic();
    const card=stage.querySelector('.front'),item=items[i],out=action.dir==='left'?-1:1;
    card.classList.remove('back');card.classList.add('fly');
    card.style.transform=`translate(${out*130}vw,40px) rotate(${out*22}deg)`;card.style.opacity='0';
    setTimeout(()=>{i++;locked=false;paint();window.scrollTo({top:Math.min(scrollY,stage.offsetTop-80)});onPick(item,action.id,items.length-i,extra)},230);
  }
  // Vertical moves belong to the browser (touch-action: pan-y), so long cards scroll natively with inertia.
  // We only see horizontal drags; if the browser takes the touch for scrolling it sends pointercancel.
  function gesture(card){
    let sx=0,sy=0,dx=0,mode=null,t0=0,down=false,moved=false;
    const yes=card.querySelector('.stamp.yes'),no=card.querySelector('.stamp.no');
    const need=()=>Math.max(150,card.offsetWidth*.45);   // deliberate pull: ~45% of the card width
    const rest=()=>{card.classList.add('back');card.style.transform='';yes.style.opacity=no.style.opacity=0};
    card.addEventListener('pointerdown',ev=>{
      if(locked)return;
      down=true;mode=null;moved=false;sx=ev.clientX;sy=ev.clientY;dx=0;t0=Date.now();card.classList.remove('back','fly');
    });
    card.addEventListener('pointermove',ev=>{
      if(!down)return;const x=ev.clientX-sx,y=ev.clientY-sy;
      if(!mode){
        if(Math.hypot(x,y)<10)return;
        if(Math.abs(y)>Math.abs(x)){down=false;return}   // vertical: leave it to scrolling
        mode='h';moved=true;card.setPointerCapture?.(ev.pointerId);
      }
      dx=x;card.style.transform=`translate(${dx*.85}px,${y*.08}px) rotate(${dx/22}deg)`;
      const k=Math.min(1,Math.max(0,(Math.abs(dx)-30)/(need()-30)));
      yes.style.opacity=dx>0?k:0;no.style.opacity=dx<0?k:0;
    });
    const end=()=>{
      if(!down)return;down=false;
      if(mode!=='h')return;
      const fast=Math.abs(dx)/(Date.now()-t0+1)>1.1&&Math.abs(dx)>110;
      if(Math.abs(dx)>need()||fast){const a=byDir(dx>0?'right':'left');if(a)return commit(a)}
      rest();
    };
    card.addEventListener('pointerup',end);
    card.addEventListener('pointercancel',()=>{if(mode==='h')rest();down=false});
    card.addEventListener('click',ev=>{if(moved){ev.stopPropagation();ev.preventDefault();moved=false}},true);
  }
  root.keyHandler=ev=>{if(ev.key==='ArrowRight')commit(byDir('right'));if(ev.key==='ArrowLeft')commit(byDir('left'))};
  // newly cleared candidates are appended behind the current card; an empty deck comes back to life
  root.add=more=>{const idle=i>=items.length;items.push(...more);if(idle&&more.length)paint()};
  root.left=()=>items.length-i;
  paint();return root;
}
document.addEventListener('keydown',ev=>{if(ev.target.matches?.('input,textarea'))return;content.querySelector('.deck')?.keyHandler?.(ev)});

/* the tab bar stays at the bottom: while typing it is hidden instead of riding on the keyboard */
const isField=el=>el?.matches?.('input:not([type=checkbox]):not([type=radio]),textarea,select');
document.addEventListener('focusin',ev=>{if(isField(ev.target))document.body.classList.add('typing')});
document.addEventListener('focusout',()=>setTimeout(()=>{if(!isField(document.activeElement))document.body.classList.remove('typing')},80));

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
  if(S.view?.name==='admin')return adminScreen(my);
  if(S.view?.name==='ai')return aiScreen(my);
  if(S.view?.name==='history')return historyScreen(my);
  if(S.view?.name==='add')return content.append(addScreen());
  if(S.view?.name==='edit')return content.append(editScreen(S.channels.find(c=>c.id===S.view.id)));
  if(S.tab==='channels')return content.append(...channelsScreen());
  if(S.tab==='deals')return content.append(...dealsScreen());
  await searchScreen(my);
}
const seg=(items,cur,pick)=>h('div',{class:'seg'},items.map(([id,label,extra])=>h('button',{type:'button',class:id===cur?'on':'',onclick:()=>pick(id)},label,extra)));

/* search: manual swiping or the autopilot */
async function searchScreen(my){
  content.append(heading('Поиск партнёров','Свайп вправо — предложить ВП, влево — пропустить. Или доверьте поиск автопилоту.'));
  if(!S.channels.length)return content.append(empty('think','Сначала добавьте канал','Нужен ваш канал и РТ-пост — по ним мы найдём пару.',btn('Добавить канал','lime',openAdd,true)));
  if(S.channels.length>1)content.append(h('div',{class:'chiprow'},S.channels.map(c=>h('button',{class:'pick'+(c.id===S.selected?' on':''),onclick:()=>{S.selected=c.id;render()}},c.title,c.auto?h('i',{class:'dot'}):null))));
  const own=S.channels.find(c=>c.id===S.selected);
  const mode=S.searchMode[own.id]||(own.auto?'auto':'manual');
  content.append(seg([['manual','Вручную'],['auto','Автопилот',own.auto?h('i',{class:'dot'}):null]],mode,m=>{S.searchMode[own.id]=m;render()}));
  if(mode==='auto')return autoScreen(own,my);
  if(!own.policy?.set)return content.append(policyQuestion(own));
  if(!own.is_active)return content.append(empty('smug','Поиск на паузе','Канал выключен — включите его в настройках.',btn('Настройки канала','line',()=>openEdit(own.id))));
  const holder=h('div',{});content.append(holder);
  content.append(h('div',{class:'after-deck'},btn('Пропущенные ранее','line block',()=>{S.view={name:'history'};render()})));
  // nothing is searched (and the AI is not asked) until the person says so: they may have come to edit DNI first
  const key=own.id+'|'+own.dni_words.join(',');
  if(!S.searched.has(key))return holder.append(empty('think','Готовы искать?',own.dni_words.length?'Проверим каналы на ваш DNI и покажем подходящие.':'Покажем каналы, подходящие по порогу подписчиков.',
    btn('Найти ВП','lime',()=>{S.searched.add(key);render()},true)));
  holder.append(h('div',{class:'skeleton'}));
  const seen=new Set(),status=h('div',{class:'checking',hidden:true});content.insertBefore(status,holder);
  let pile=null,left=0;
  const nothing=()=>left?empty('think','Нейронка читает посты','Кандидаты появятся по мере проверки на ваш DNI.'):
    empty('smug','Пока всё','Новые каналы и доступные повторные ВП появятся здесь.',btn('Обновить','line',()=>run(load)));
  const make=rows=>deck({
    items:rows,render:c=>businessCard(c,{cls:'swipe'}),
    labels:{right:'ВП!',left:'Мимо'},hint:'тяните карточку, чтобы выбрать',
    actions:[{id:'dislike',dir:'left',label:'Мимо',icon:I.close,cls:'no'},{id:'ban',dir:'left',aux:true,label:'В ЧС',icon:I.ban,cls:'sm ban',confirm:'Добавить канал в постоянный ЧС?'},{id:'like',dir:'right',label:'Предложить',icon:I.heart,cls:'big'}],
    empty:nothing,
    onPick:(c,action)=>enqueue(async()=>{await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action});if(action==='like')toast('Заявка отправлена')}),
  });
  const pull=async(tries)=>{
    try{
      const res=await api(`/channels/${own.id}/candidates`);if(my!==S.epoch)return;
      const fresh=res.items.filter(c=>!seen.has(c.id));fresh.forEach(c=>seen.add(c.id));
      const was=left;left=res.checking;
      status.hidden=!left;status.textContent=res.paused?`Лимит бесплатной нейронки исчерпан: ${left} каналов проверятся позже.`:`Проверяю ещё ${left} на ваш DNI — это может занять пару минут. Можно не ждать: результат сохранится.`;
      if(!pile){pile=make(fresh);holder.replaceChildren(pile)}
      else if(fresh.length)pile.add(fresh);
      else if(was&&!left&&!pile.left())holder.replaceChildren(pile=make([]));
      // tabs switched or screen re-rendered -> epoch changes and polling stops
      if(left&&!res.paused&&tries<90)setTimeout(()=>{if(my===S.epoch)pull(tries+1)},5000);
    }catch(err){if(my===S.epoch){status.hidden=true;if(!pile)holder.replaceChildren();showError(err.message)}}
  };
  await pull(0);
}

function policyQuestion(own){
  const ed=policyEditor(own.policy);
  const save=btn('Сохранить и искать','lime block',()=>run(async()=>{replaceChannel(await api(`/channels/${own.id}/policy`,'PUT',ed.value()));await render()}));
  return h('div',{class:'stack fade'},h('div',{},h('h2',{class:'q-title'},'Когда публиковать чужие посты у вас?'),
    h('p',{class:'muted small'},`Один вопрос перед поиском для «${own.title}». Когда ваши заявки одобряют, пост партнёра может выйти сразу — или только в удобные дни и часы, чтобы не завалить канал в день контента. Потом можно изменить в настройках канала.`)),ed,save);
}

/* autopilot */
const DAYS=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
const slotText=x=>x?new Date(x).toLocaleString('ru-RU',{weekday:'long',day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}):'—';
function miniRow(ch,state){
  const row=h('div',{class:'mini-row'});
  const more=h('button',{type:'button',class:'link plain',onclick:()=>{const open=row.nextElementSibling?.classList.contains('card');
    if(open){row.nextElementSibling.remove();more.textContent='визитка ↓'}else{row.after(businessCard(ch,{cls:'inline'}));more.textContent='свернуть ↑'}}},'визитка ↓');
  row.append(h('div',{},h('b',{},ch.title),h('small',{},fmt(ch.subs_count)+' подписчиков · '+state)),more);
  return row;
}
async function autoScreen(own,my){
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:260px'}));content.append(holder);
  let ap;try{ap=await api(`/channels/${own.id}/autopilot`)}catch(err){holder.replaceChildren();return showError(err.message)}
  if(my!==S.epoch)return;
  const tz=ap.tz||Intl.DateTimeFormat().resolvedOptions().timeZone||'Europe/Moscow';
  let days=new Set(ap.weekdays),enabled=ap.enabled;
  const dayRow=h('div',{class:'days'});
  const paintDays=()=>dayRow.replaceChildren(...DAYS.map((d,i)=>h('button',{type:'button',class:'pick'+(days.has(i)?' on':''),onclick:()=>{days.has(i)?days.delete(i):days.add(i);paintDays()}},d)));
  paintDays();
  const time=h('input',{type:'time',value:ap.time,required:true});
  const quota=input('number',ap.quota,{min:1,max:50,step:1,inputmode:'numeric',required:true});
  const gap=input('number',ap.gap,{min:1,max:1440,step:1,inputmode:'numeric',required:true});
  const save=async on=>{
    if(!days.size)throw Error('Выберите хотя бы один день.');
    await api(`/channels/${own.id}/autopilot`,'PUT',{enabled:on,weekdays:[...days],time:time.value,tz:ap.tz||tz,quota:Number(quota.value),gap:Number(gap.value)});
    own.auto=on;S.searchMode[own.id]='auto';toast(on?'Автопилот включён — начинаю искать':'Сохранено');await render();
  };
  const sw=h('button',{type:'button',class:'switch'+(enabled?' on':''),role:'switch','aria-checked':String(enabled),'aria-label':'Автопилот',
    onclick:()=>run(()=>save(!enabled))});
  const ready=ap.ready.length,pct=Math.min(100,Math.round(ready/ap.quota*100));
  const status=h('div',{class:'auto-status'},
    h('div',{class:'auto-head'},h('div',{},h('h2',{},'Автопилот'),h('small',{},enabled?'ищет партнёров и отправляет заявки сам':'выключен — работает ручной режим')),sw),
    enabled&&h('div',{class:'slot'},h('span',{class:'cap'},'Ближайший слот'),h('b',{},slotText(ap.next_run))),
    h('div',{class:'meter'},h('i',{style:`width:${pct}%`})),
    h('div',{class:'meter-text'},h('span',{},h('b',{},ready),' из ',h('b',{},ap.quota),' готовы к публикации'),h('span',{},ap.waiting.length+' ждут ответа')));
  const form=h('form',{class:'auto-form'},
    fieldBlock('Дни',dayRow,'Например, только четверг — раз в неделю.'),
    fieldBlock('Время публикации',time),fieldBlock('Норма партнёров',quota,'Сколько партнёров нужно найти к слоту.'),
    fieldBlock('Промежуток между постами, мин',gap,'Пауза между РТ-постами партнёров в вашем канале.'),
    h('small',{class:'muted tz'},'Часовой пояс: '+(ap.tz||tz)),
    h('button',{type:'submit',class:'btn lime block'},enabled?'Сохранить расписание':'Сохранить и включить'));
  form.onsubmit=ev=>{ev.preventDefault();run(()=>save(true))};
  const how=h('details',{class:'how'},h('summary',{},'Как это работает'),
    h('p',{},'Автопилот сразу начинает искать подходящие каналы и сам отправляет им заявки от имени вашей визитки — не дожидаясь дня публикации.'),
    h('p',{},'Принятые заявки откладываются до ближайшего слота. В слот бот публикует РТ-посты партнёров у вас с заданным промежутком, ваш пост выходит у них.'),
    h('p',{},'Если норма не набралась, бот добирает партнёров по мере появления, а в слот публикует всё найденное и присылает отчёт. Заявки без ответа больше 3 дней освобождают место.'));
  const lists=h('div',{class:'stack'},
    ap.ready.length?h('div',{class:'plain-list'},h('div',{class:'cap'},'Готовы к слоту'),ap.ready.map(c=>miniRow(c,'принял'))):null,
    ap.waiting.length?h('div',{class:'plain-list'},h('div',{class:'cap'},'Ждут ответа'),ap.waiting.map(c=>miniRow(c,'заявка отправлена'))):null);
  holder.replaceChildren(h('div',{class:'stack fade'},status,form,lists,how));
}

/* skipped earlier: take a skip back and propose a VP after all */
async function historyScreen(my){
  content.append(heading('Пропущенные ранее','Передумали? Предложите ВП тем, кого смахнули влево.'));
  const own=S.channels.find(c=>c.id===S.selected);
  if(!own)return content.append(empty('think','Нет каналов','Сначала добавьте канал.'));
  const list=h('div',{class:'stack'},h('div',{class:'skeleton',style:'height:180px'}));content.append(list);
  try{
    const rows=await api(`/channels/${own.id}/history`);if(my!==S.epoch)return;
    const none=()=>empty('smug','Пусто','Пропущенных кандидатов, которым можно предложить ВП, сейчас нет.');
    list.replaceChildren(...(rows.length?rows.map(c=>{
      const card=businessCard(c,{badge:'пропущен',cls:'fade',footer:btn('Предложить ВП','lime block',()=>run(async()=>{
          await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action:'like',revive:true});
          toast('Заявка отправлена');card.remove();if(!list.children.length)list.append(none())}))});
      return card}):[none()]));
  }catch(err){if(my===S.epoch){list.replaceChildren();showError(err.message)}}
}

/* when to publish: the postpone sheet */
function whenPresets(){
  const at=(dd,hh)=>{const d=new Date();d.setDate(d.getDate()+dd);d.setHours(hh,0,0,0);return d};
  const out=[['Сегодня 20:00',at(0,20)],['Завтра 12:00',at(1,12)],['Через 3 дня',at(3,12)],['Через неделю',at(7,12)]];
  return out.filter(([,d])=>d>new Date(Date.now()+10*60000));
}
const pad=n=>String(n).padStart(2,'0');
const localValue=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
// -> ISO string, or null when dismissed
function askWhen(ch){
  return new Promise(resolve=>{
    const close=v=>{bg.remove();document.body.classList.remove('sheet-open');resolve(v)};
    const custom=h('input',{type:'datetime-local',min:localValue(new Date(Date.now()+10*60000)),value:localValue(whenPresets()[0]?.[1]||new Date(Date.now()+86400000))});
    const chips=h('div',{class:'tiles presets'},whenPresets().map(([label,d])=>h('button',{type:'button',class:'pick',onclick:()=>close(d.toISOString())},label)));
    const slotChip=h('div',{});
    if(ch.auto)api(`/channels/${ch.id}/autopilot`).then(ap=>{if(ap.enabled&&ap.next_run)slotChip.append(h('button',{type:'button',class:'pick on',onclick:()=>close(ap.next_run)},'В слот автопилота · '+slotText(ap.next_run)))}).catch(()=>{});
    const bg=h('div',{class:'sheet-bg',onclick:ev=>{if(ev.target===bg)close(null)}},
      h('div',{class:'sheet glass',role:'dialog','aria-label':'Отложить'},
        h('h3',{},'Отложить публикацию'),
        h('p',{class:'muted small'},`Когда пост партнёра должен выйти в «${ch.title}»? Партнёра предупредим: «принято, репост будет в это время».`),
        slotChip,chips,fieldBlock('Своё время',custom),
        h('div',{class:'row'},btn('Отмена','line',()=>close(null)),btn('Отложить','lime',()=>{
          const d=new Date(custom.value);if(isNaN(d)||d<=new Date())return custom.setCustomValidity('Выберите время в будущем'),custom.reportValidity();close(d.toISOString())}))));
    document.body.append(bg);document.body.classList.add('sheet-open');
  });
}

/* deals */
const STATUS={pending:'ждёт ответа',approved:'в работе',completed:'завершён',cancelled:'отменён'};
const POST_STATUS={waiting_publish:'ждёт публикации',publishing:'публикуется',published:'опубликован',deleted:'удалён',failed:'ошибка'};
const dealStatus=d=>d.status==='approved'&&d.auto&&!d.queued?'ждёт слота':STATUS[d.status]||d.status;
const pendingFor=id=>S.deals.filter(d=>d.incoming&&d.status==='pending'&&d.mine.id===id);
async function answer(d,accept,at){
  const res=await api(`/deals/${d.id}/decision`,'POST',accept?{accept:true,...(at?{at}:{})}:{accept:false});
  d.status=accept?'approved':'cancelled';updateChrome();
  toast(!accept?'Заявка отклонена':res.when?`Принято · пост выйдет ${res.when}`:res.auto?'Принято · выйдет в слот автопилота':'Принято');
}
function dealsScreen(){
  const out=[heading('Заявки','Входящие предложения и история ВП.')];
  const chans=S.channels;
  if(!chans.length)return [...out,empty('think','Заявок пока нет','Сначала добавьте канал.',btn('Добавить канал','lime',openAdd,true))];
  const stillValid=S.dealsChannel==='all'||chans.some(c=>c.id===S.dealsChannel);
  if(!stillValid)S.dealsChannel=null;
  if(S.dealsChannel==null)S.dealsChannel=(chans.find(c=>pendingFor(c.id).length)||chans[0]).id;
  const sel=S.dealsChannel,own=chans.find(c=>c.id===sel);
  const pending=sel==='all'?[]:pendingFor(sel);
  const mode=S.dealsMode||(pending.length?'swipe':'list');
  const effective=mode==='swipe'&&sel==='all'?'list':mode;
  out.push(h('div',{class:'chiprow'},
    chans.map(c=>{const n=pendingFor(c.id).length;return h('button',{class:'pick'+(c.id===sel?' on':''),onclick:()=>{S.dealsChannel=c.id;render()}},c.title,n?h('b',{class:'n'},n):null)}),
    h('button',{class:'pick'+(sel==='all'?' on':''),onclick:()=>{S.dealsChannel='all';render()}},'Все каналы')));
  out.push(h('div',{class:'for-channel'},h('span',{class:'cap'},sel==='all'?'заявки':'заявки для канала'),
    h('div',{class:'big'},own?own.title:'Все каналы'),
    own&&h('small',{},pending.length?`${pending.length} ждут вашего решения`:'новых заявок нет')));
  const mine=sel==='all'?S.deals:S.deals.filter(d=>d.mine.id===sel);
  out.push(seg([['swipe','Свайпы',pending.length?h('b',{},pending.length):null],['list','Список',h('b',{},mine.length)]],effective,m=>{S.dealsMode=m;render()}));
  if(effective==='swipe'){
    out.push(pending.length?deck({
      items:pending,labels:{right:'Беру',left:'Нет'},hint:'вправо — принять · влево — отклонить',
      render:d=>businessCard(d.partner,{badge:d.auto?'заявка автопилота':'заявка',cls:'swipe',terms:[h('b',{},'Условия. '),`Ваш пост в «${d.partner.title}» — ${d.a_duration} ч, пост партнёра у вас — ${d.b_duration} ч.`]}),
      actions:[{id:'no',dir:'left',label:'Отклонить',icon:I.close,cls:'no'},
               ...(own.policy.mode==='asap'?[{id:'later',dir:'right',aux:true,label:'Отложить',icon:I.clock,cls:'sm later',prompt:d=>askWhen(d.mine)}]:[]),
               {id:'yes',dir:'right',label:'Принять',icon:I.check,cls:'big'}],
      empty:()=>empty('cheer','Все разобраны','Новых входящих заявок для этого канала нет.',btn('Весь список','line',()=>{S.dealsMode='list';render()})),
      onPick:(d,action,_,at)=>enqueue(()=>answer(d,action!=='no',at)),
    }):empty('smug','Входящих нет','Предложите ВП в поиске — ответ придёт сюда и в чат.',btn('Найти партнёра','lime',()=>navigate('search'),true)));
    return out;
  }
  if(!mine.length)return [...out,empty('think','Заявок нет','Свайпните вправо подходящий канал в поиске.',btn('Найти партнёра','lime',()=>navigate('search'),true))];
  const list=h('div',{class:'stack'});
  for(const d of [...mine].sort((a,b)=>Number(b.incoming&&b.status==='pending')-Number(a.incoming&&a.status==='pending'))){
    const p=d.partner,card=h('article',{class:'glass card deal fade'},
      h('div',{class:'head'},h('div',{},h('div',{class:'when'},(d.incoming?'входящая':'исходящая')+(d.auto?' · автопилот':'')+' · '+time(d.created_at)),h('h3',{},d.a_title+' ↔ '+d.b_title)),
        h('span',{class:'pill s-'+d.status+(d.status==='approved'?' on':'')},dealStatus(d))),
      h('div',{class:'muted small'},`${d.a_title}: ${d.a_duration} ч · ${d.b_title}: ${d.b_duration} ч · ПДП партнёра ${fmt(p.subs_count)}`));
    const more=btn('Визитка партнёра ↓','line block',()=>{const c=card.querySelector('.card');if(c){c.remove();more.textContent='Визитка партнёра ↓'}else{more.after(businessCard(p,{cls:'inline'}));more.textContent='Свернуть визитку ↑'}});
    card.append(more);
    if(d.incoming&&d.status==='pending')card.append(h('div',{class:'row three'},
      btn('Отклонить','line',()=>decide(d,false)),d.mine.policy.mode==='asap'?btn('Отложить','line',()=>decide(d,true,true)):null,btn('Принять','lime',()=>decide(d,true))));
    if(d.posts.length)card.append(h('div',{class:'timeline'},d.posts.map(x=>h('div',{},h('b',{},x.title+' · '+(POST_STATUS[x.status]||x.status)),
      h('div',{},'публикация '+time(x.published_at||x.scheduled_publish_at)+' · удаление '+time(x.scheduled_delete_at))))));
    list.append(card);
  }
  return [...out,list];
}
async function decide(d,accept,postpone){
  let at;if(postpone){at=await askWhen(d.mine);if(!at)return}
  run(async()=>{await answer(d,accept,at);await render()});
}

/* channels */
function channelsScreen(){
  const out=[heading('Мои каналы','Визитки и условия взаимного пиара.')];
  const list=h('div',{class:'stack'});
  for(const c of S.channels)list.append(businessCard(c,{cls:'fade',
    status:[statusPill(c.is_active,'в поиске','пауза'),c.auto?h('span',{class:'badge'},'автопилот'):null],
    footer:btn('Настроить визитку','line block',()=>openEdit(c.id))}));
  list.append(h('button',{class:'add-tile',onclick:openAdd},raw(I.plus),'Добавить канал',h('small',{},'без выхода из приложения')));
  list.append(prefsBox());
  if(S.me.admin_available)list.append(adminBox(),btn('Админ-панель: все визитки и пользователи','line block',()=>{S.view={name:'admin'};render()}));
  return [...out,list];
}
function prefsBox(){
  const on=S.me.notify_edits!==false;
  return h('div',{class:'admin-box'},h('div',{},h('b',{},'Об изменении РТ-постов партнёров'),h('small',{},'Если партнёр по заявке или ВП правит свой РТ-пост, бот сразу пришлёт вам его новую версию.')),
    h('button',{class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),'aria-label':'Уведомления об изменении РТ-постов',onclick:()=>run(async()=>{
      await api('/prefs','POST',{notify_edits:!on});S.me.notify_edits=!on;toast(!on?'Уведомления включены':'Уведомления отключены');await render()})}));
}
function adminBox(){
  const on=!!S.me.admin_mode;
  return h('div',{class:'admin-box'},h('div',{},h('b',{},'Админ-режим'),h('small',{},'Не фильтровать каналы по владельцу: ваши собственные каналы матчатся друг с другом — для проверки механики одним аккаунтом.')),
    h('button',{class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),'aria-label':'Админ-режим',onclick:()=>run(async()=>{
      await api('/admin_mode','POST',{enabled:!on});toast(!on?'Админ-режим включён':'Админ-режим выключен');await load()})}));
}
const openAdd=()=>{S.view={name:'add'};render()};
const openEdit=id=>{S.view={name:'edit',id};render()};

function fieldBlock(label,control,hint){return h('div',{class:'field'},h('label',{},label),control,hint&&h('small',{},hint))}
function input(type,value,props){return h('input',{type,value:value??'',autocomplete:'off',...props})}
function durationPicker(value){
  let v=value;const wrap=h('div',{class:'seg flat'});
  const paint=()=>wrap.replaceChildren(...[12,24].map(x=>h('button',{type:'button',class:x===v?'on':'',onclick:()=>{v=x;paint()}},x+' часов')));
  paint();wrap.value=()=>v;return wrap;
}

/* when may other people's posts appear in this channel */
function policyEditor(p){
  p=p||{mode:'asap',days:[0,1,2,3,4,5,6],from:'10:00',to:'22:00',tz:TZ};
  let mode=p.mode;const days=new Set(p.days);
  const from=input('time',p.from,{required:true}),to=input('time',p.to,{required:true});
  const box=h('div',{class:'policy'});
  const paint=()=>{
    const dayRow=h('div',{class:'days'},DAYS.map((d,i)=>h('button',{type:'button',class:'pick'+(days.has(i)?' on':''),onclick:()=>{days.has(i)?days.delete(i):days.add(i);paint()}},d)));
    const sg=seg([['asap','Сразу'],['window','В разрешённое время']],mode,m=>{mode=m;paint()});sg.classList.add('flat');
    box.replaceChildren(sg,
      mode==='window'?h('div',{class:'stack fade'},fieldBlock('Дни',dayRow),fieldBlock('С',from),fieldBlock('До',to),
        h('small',{class:'muted tz'},'Время — по вашему часовому поясу: '+(p.tz||TZ))):h('small',{class:'muted'},'Пост партнёра встанет в очередь и выйдет без ожидания (с учётом интервала публикаций).'));
  };
  paint();
  box.value=()=>{
    if(mode==='window'&&!days.size)throw Error('Выберите хотя бы один разрешённый день.');
    if(mode==='window'&&from.value>=to.value)throw Error('Время «С» должно быть раньше времени «До».');
    return {mode,days:days.size?[...days]:[0,1,2,3,4,5,6],from:from.value||'10:00',to:to.value||'22:00',tz:TZ};
  };
  return box;
}
const policyField=p=>{const ed=policyEditor(p);const f=fieldBlock('Когда публиковать чужие посты у вас',ed,'Когда вашу заявку одобрят (или вы примете чужую), пост партнёра выйдет сразу или только в эти дни и часы. Время, выбранное вручную (отложить, слот автопилота), важнее.');f.value=ed.value;return f};

function rulesFields(c){
  const f={dni:input('text',c?.dni_words.join(', '),{placeholder:'казино, ставки, политика'}),
    min:input('number',c?.min_subs??0,{required:true,min:0,max:100000000,step:1,inputmode:'numeric'}),dur:durationPicker(c?.vp_duration_hours??24)};
  const nodes=[fieldBlock('DNI — что не рекламируем',f.dni,'Своими словами, через запятую. Нейронка сравнивает пост партнёра по смыслу, а не только по словам. Чем понятнее напишете, тем точнее отбор.'),
    fieldBlock('Минимум подписчиков у партнёра',f.min),fieldBlock('Сколько живёт чужой пост у вас',f.dur)];
  f.policy=policyField(c?.policy);nodes.push(f.policy);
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
    run(async()=>{try{await api('/channels','POST',{post_link:link.value,dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value(),policy:f.policy.value()});
      toast('Канал добавлен');S.view=null;S.tab='channels';await load()}finally{submit.disabled=false;submit.textContent='Проверить и добавить'}})};
  return h('div',{},heading('Новый канал','Всё делается здесь — в чат возвращаться не нужно.'),form);
}
const confirmAsk=text=>new Promise(res=>tg?.showConfirm?tg.showConfirm(text,res):res(window.confirm(text)));
async function removeChannel(c){
  if(!await confirmAsk(`Удалить «${c.title}» из бота? Визитка пропадёт из поиска, открытые заявки и автопилот закроются.`))return;
  run(async()=>{
    const res=await api('/channels/'+c.id,'DELETE');
    toast(res.keep_bot_until?`Канал удалён. Бота из админов уберите после ${time(res.keep_bot_until)} — он ещё снимет посты партнёров`:'Канал удалён. Бота из админов можно убрать');
    S.view=null;await load();
  });
}
// any picture from the phone -> JPEG no larger than 1280px, small enough for the server
async function shrink(file){
  const img=await createImageBitmap(file).catch(()=>{throw Error('Не удалось прочитать картинку. Выберите JPG или PNG.')});
  for(const [side,q] of [[1280,.86],[1280,.72],[1000,.7],[800,.6]]){
    const k=Math.min(1,side/Math.max(img.width,img.height)),cv=document.createElement('canvas');
    cv.width=Math.round(img.width*k);cv.height=Math.round(img.height*k);
    const ctx=cv.getContext('2d');ctx.fillStyle='#1b1d18';ctx.fillRect(0,0,cv.width,cv.height);ctx.drawImage(img,0,0,cv.width,cv.height);
    const blob=await new Promise(r=>cv.toBlob(r,'image/jpeg',q));
    if(blob&&blob.size<=900000)return blob;
  }
  throw Error('Картинка слишком большая.');
}
function bannerField(c){
  const send=async(method,body)=>{
    const res=await fetch(`/api/channels/${c.id}/banner`,{method,headers:{'X-Telegram-Init-Data':tg?.initData||'','Content-Type':'image/jpeg'},body});
    const data=await res.json().catch(()=>({}));if(!res.ok)throw Error(data.error||'Ошибка сервера');
    replaceChannel(data);toast(method==='PUT'?'Баннер добавлен':'Баннер убран');await render();
  };
  const file=h('input',{type:'file',accept:'image/*',hidden:true,onchange:()=>{const f=file.files[0];if(f)run(async()=>send('PUT',await shrink(f)))}});
  return fieldBlock('Свой баннер визитки',h('div',{class:'stack'},file,btn(c.banner?'Заменить баннер':'Загрузить картинку','line block',()=>file.click()),
    c.banner?btn('Убрать баннер','danger block',()=>run(()=>send('DELETE'))):null),
    'Показывается в визитке вместо картинки из РТ-поста. На сам пост, который публикуется у партнёров, не влияет.');
}
function editScreen(c){
  if(!c){S.view=null;return h('div')}
  const {f,nodes}=rulesFields(c);
  const interval=input('number',c.post_interval_minutes,{required:true,min:1,max:1440,step:1,inputmode:'numeric'});
  const link=input('url',null,{placeholder:'https://t.me/'+(c.username||'канал')+'/456',inputmode:'url'});
  let on=c.is_active;
  const active=h('button',{type:'button',class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),onclick:()=>{on=!on;active.classList.toggle('on',on);active.setAttribute('aria-checked',String(on))}});
  let shown=c.show_owner;
  const showOwner=h('button',{type:'button',class:'switch'+(shown?' on':''),role:'switch','aria-checked':String(shown),'aria-label':'Показывать меня как админа',onclick:()=>{shown=!shown;showOwner.classList.toggle('on',shown);showOwner.setAttribute('aria-checked',String(shown))}});
  const save=h('button',{type:'submit',class:'btn lime block'},'Сохранить');
  const form=h('form',{class:'fade'},
    fieldBlock('Заменить РТ-пост (ссылка)',link,'Оставьте пустым, чтобы не менять. Пост — из этого же канала.'),
    bannerField(c),...nodes,fieldBlock('Интервал между публикациями, мин',interval),
    h('div',{class:'admin-box'},h('div',{},h('b',{},'Участвую в поиске'),h('small',{},'Выключите, чтобы поставить визитку на паузу.')),active),
    h('div',{class:'admin-box'},h('div',{},h('b',{},'Показывать меня как админа'),h('small',{},'Другие увидят в визитке ваше имя и ссылку на профиль. По умолчанию скрыто.')),showOwner),
    save,btn('Назад','line block',()=>{S.view=null;render()}),btn('Удалить канал из бота','danger block',()=>removeChannel(c)),
    h('div',{class:'cap preview-cap'},'Так визитку видят другие'),businessCard(c));
  form.onsubmit=ev=>{ev.preventDefault();save.disabled=true;save.textContent='Сохраняю…';
    run(async()=>{try{replaceChannel(await api('/channels/'+c.id,'PUT',{dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value(),interval:Number(interval.value),active:on,show_owner:shown,post_link:link.value,policy:f.policy.value()}));
      toast('Сохранено');S.view=null;await render()}finally{save.disabled=false;save.textContent='Сохранить'}})};
  return h('div',{},heading('Визитка канала',c.title),form);
}

/* ---------- admin panel ---------- */
const who=u=>[u.name,u.username&&'@'+u.username].filter(Boolean).join(' · ')||'профиль неизвестен';
async function adminScreen(my){
  content.append(heading('Админ-панель','Все визитки в боте и те, кто их зарегистрировал.'));
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:200px'}));content.append(holder);
  let ov;try{ov=await api('/admin/overview')}catch(err){holder.remove();return showError(err.message)}
  if(my!==S.epoch)return;
  const st=ov.stats,cell=(n,l)=>h('div',{},h('b',{},n),h('small',{},l));
  const act=(fn,msg)=>run(async()=>{await fn();toast(msg);await render()});
  const idBox=input('number',null,{placeholder:'Telegram ID',min:1,inputmode:'numeric'});
  const byOwner=new Map();for(const c of ov.channels){if(!byOwner.has(c.owner.id))byOwner.set(c.owner.id,[]);byOwner.get(c.owner.id).push(c)}
  const owners=[...byOwner].map(([id,list])=>h('section',{class:'owner-block fade'},
    h('div',{class:'ob-head'},h('div',{},h('b',{},who(list[0].owner)),h('small',{},'id '+id+' · '+list.length+' виз.')),
      id!==S.me.id&&btn('Бан','danger sm',async()=>{if(await confirmAsk('Забанить пользователя '+id+'? Его визитки удалятся, бот перестанет ему отвечать.'))act(()=>api('/admin/ban','POST',{user_id:id,banned:true}),'Забанен')})),
    list.map(c=>h('div',{class:'ob-row'},h('div',{},h('b',{},c.title),h('small',{},[c.username&&'@'+c.username,fmt(c.subs_count)+' подп.',c.is_active?'в поиске':'пауза',c.auto?'автопилот':null,c.deals+' заявок',c.reports?('жалоб: '+c.reports):null].filter(Boolean).join(' · '))),
      h('div',{class:'ob-act'},h('a',{class:'link',href:c.rt_url,target:'_blank',rel:'noopener'},'пост ↗'),
        btn('Сброс','line sm',async()=>{if(await confirmAsk('Забыть историю отказов и пропусков для «'+c.title+'»?'))act(()=>api('/admin/forget','POST',{channel:c.id}),'История канала сброшена')}),
        btn('Удалить','danger sm',async()=>{if(await confirmAsk('Удалить визитку «'+c.title+'»? Владельцу придёт уведомление.'))act(()=>api('/admin/channels/'+c.id,'DELETE'),'Визитка удалена')}))))));
  holder.replaceChildren(h('div',{class:'stack'},
    h('div',{class:'stats'},cell(st.users,'в боте'),cell(st.owners,'владельцев'),cell(st.channels,'визиток'),cell(st.active,'в поиске'),cell(st.deals,'заявок')),
    h('div',{class:'field'},h('label',{},'Забанить по Telegram ID'),h('div',{class:'row'},idBox,btn('Забанить','danger',()=>{const id=Number(idBox.value);if(!id)return;act(()=>api('/admin/ban','POST',{user_id:id,banned:true}),'Забанен')}))),
    ov.banned.length?h('div',{},h('div',{class:'cap'},'В бане'),ov.banned.map(u=>h('div',{class:'ob-row'},h('div',{},h('b',{},who(u)),h('small',{},'id '+u.id)),btn('Разбанить','line sm',()=>act(()=>api('/admin/ban','POST',{user_id:u.id,banned:false}),'Разбанен'))))):null,
    h('div',{class:'field'},h('label',{},'Сбросить историю'),h('div',{class:'stack'},
      btn('Забыть отказы и пропуски','line block',async()=>{if(await confirmAsk('Забыть, кто кому отказывал и кого пропустил? Открытые заявки без ответа отменятся. ЧС останутся.'))act(()=>api('/admin/forget','POST',{}),'История сброшена')}),
      btn('Забыть всё, включая ЧС','danger block',async()=>{if(await confirmAsk('Стереть ВСЮ историю связей, включая личные ЧС людей?'))act(()=>api('/admin/forget','POST',{bans:true}),'История и ЧС сброшены')})),
      h('small',{},'Уже принятые ВП в очереди публикаций не трогаются.')),
    h('div',{class:'cap'},'Визитки по владельцам'),owners.length?owners:h('p',{class:'muted'},'Пока ни одной визитки.')));
  holder.before(btn('Нейронка: обучение и отклонённое','line block ai-open',()=>{S.view={name:'ai'};render()}));
}

const aiChat=[];   // the conversation lives while the app is open; lasting knowledge goes into the memo
async function aiScreen(my){
  content.append(heading('Нейронка','Объясните модели местные нюансы. Она помнит только то, что сохранено в памятку.'));
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:200px'}));content.append(holder);
  let st;try{st=await api('/admin/ai')}catch(err){holder.remove();return showError(err.message)}
  if(my!==S.epoch)return;
  if(!st.enabled)return holder.replaceChildren(empty('think','Нейронка не подключена','Добавьте переменную OPENROUTER_API_KEY в настройках сервера и перезапустите его.'));
  const act=(fn,msg)=>run(async()=>{await fn();toast(msg);await render()});
  const keep=text=>act(()=>api('/admin/ai/notes','POST',{text}),'Сохранено в памятку, отклонённое перепроверяется');
  const log=h('div',{class:'chat'});
  const paint=()=>log.replaceChildren(...aiChat.map(m=>h('div',{class:'msg '+m.role},h('p',{},m.content),
    m.note?h('div',{class:'suggest'},h('small',{},'Предлагает запомнить:'),h('p',{},m.note),btn('В памятку','lime sm',()=>keep(m.note))):null,
    m.role==='user'?h('button',{type:'button',class:'link plain',onclick:()=>keep(m.content)},'запомнить как правило'):null)));
  paint();
  const box=h('textarea',{rows:3,placeholder:'Например: «коктейль» у нас — это название фандома, а не алкоголь',maxlength:2000});
  const send=h('button',{type:'submit',class:'btn lime block'},'Отправить');
  const form=h('form',{},box,send);
  form.onsubmit=async ev=>{
    ev.preventDefault();const text=box.value.trim();if(!text||send.disabled)return;
    aiChat.push({role:'user',content:text});box.value='';paint();send.disabled=true;send.textContent='Модель думает…';showError('');
    try{const res=await api('/admin/ai/chat','POST',{messages:aiChat.map(({role,content})=>({role,content}))});aiChat.push({role:'assistant',content:res.reply,note:res.note});paint()}
    catch(err){aiChat.pop();box.value=text;paint();showError(err.message)}
    finally{send.disabled=false;send.textContent='Отправить'}
  };
  const row=(title,sub,action)=>h('div',{class:'ob-row'},h('div',{},h('b',{},title),h('small',{},sub)),action);
  holder.replaceChildren(h('div',{class:'stack'},
    h('p',{class:'muted small'},[st.model?'Последней отвечала: '+st.model:'Ещё не отвечала',st.paused?'лимит запросов исчерпан':null,st.error?'последняя ошибка: '+st.error:null].filter(Boolean).join(' · ')),
    log,form,
    h('div',{},h('div',{class:'cap'},'Памятка'),st.notes.length?st.notes.map(n=>row(n.text,'',btn('Забыть','danger sm',()=>act(()=>api('/admin/ai/notes/'+n.id,'DELETE'),'Правило удалено')))):h('p',{class:'muted small'},'Пока пусто.')),
    h('div',{},h('div',{class:'cap'},'Разбор по постам'+(st.queued?` · в очереди ${st.queued}`:'')),st.verdicts.length?st.verdicts.map(x=>h('div',{class:'verdict'},
      row(`${x.post} → ${x.channel}`,`DNI: ${x.dni.join(', ')||'—'}`,h('span',{class:'pill'+(x.allowed?' on':'')},x.allowed?'подходит':'отсеян')),
      h('p',{class:'why'},x.reason||'Модель не объяснила.'),
      h('details',{},h('summary',{},'пост, модель'),h('p',{},x.text||'(без текста)'),h('small',{},(x.model||'')+' · '+time(x.at))),
      btn(x.allowed?'Отсеивать':'Разрешить','line sm',()=>act(()=>api('/admin/ai/allow','POST',{key:x.key,allowed:!x.allowed}),'Решение изменено')))):h('p',{class:'muted small'},'Проверок ещё не было.'),
      st.verdicts.length?btn('Перепроверить всё заново','line block',async()=>{if(await confirmAsk('Забыть все решения нейронки? Они проверятся заново при следующем поиске и потратят квоту.'))act(()=>api('/admin/ai/recheck','POST',{}),'Решения забыты')}):null),
    h('div',{},h('div',{class:'cap'},'Журнал запросов и размышления'),st.log.length?st.log.map(l=>h('details',{class:'logline'+(l.ok?'':' bad')},
      h('summary',{},`${time(l.created_at)} · ${l.ok?'ок':'сбой'} · ${Math.round(l.seconds)} с · ${l.model||'модель не выбрана'}`),
      h('p',{},l.note),
      l.reasoning?[h('div',{class:'cap'},'Размышления'),h('pre',{},l.reasoning)]:h('p',{class:'muted small'},'Эта модель не прислала размышлений.'),
      l.answer?[h('div',{class:'cap'},'Ответ'),h('pre',{},l.answer)]:null)):h('p',{class:'muted small'},'Пусто.'))));
}

/* ---------- boot ---------- */
const startTab=new URLSearchParams(location.search).get('tab');
if(['search','deals','channels'].includes(startTab))S.tab=startTab;
if(!tg?.initData){content.append(empty('think','Откройте в Telegram','Для доступа к каналам запустите приложение из меню бота.'))}
else run(load);
