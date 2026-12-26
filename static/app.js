'use strict';
const tg=window.Telegram?.WebApp;
try{tg?.ready();tg?.expand();tg?.disableVerticalSwipes?.();tg?.setHeaderColor?.('#171a16');tg?.setBackgroundColor?.('#171a16');tg?.setBottomBarColor?.('#262c21')}catch{}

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
  horn:pix(['...........##','........###.#','.....###....#','#####.......#','#...#.......#','#...#.......#','#####.......#','.#.#.###....#','.#.#....###.#','.###.......##']),
  chev:pix(['#.....#','##...##','.##.##.','..###..','...#...']),
};

document.querySelectorAll('[data-ico]').forEach(n=>n.innerHTML=I[n.dataset.ico].replace('<svg','<svg fill="currentColor"'));

/* the "bagel": a pixel ring whose lit part steps around the grid; the pixels themselves never rotate, so it stays crisp */
function bagel(){
  const N=17,c=(N-1)/2,STEPS=12,arcs=Array.from({length:STEPS},()=>'');
  for(let y=0;y<N;y++)for(let x=0;x<N;x++){
    const r=Math.hypot(x-c,y-c);if(r<4.3||r>8.4)continue;
    const turn=(Math.atan2(y-c,x-c)/(2*Math.PI)+1.25)%1;arcs[Math.floor(turn*STEPS)%STEPS]+=`M${x} ${y}h1v1h-1z`;
  }
  return raw(`<svg viewBox="0 0 ${N} ${N}" shape-rendering="crispEdges" aria-hidden="true">${arcs.map((d,i)=>`<path d="${d}" style="animation-delay:${((i-STEPS)*.1).toFixed(1)}s"/>`).join('')}</svg>`,'bagel');
}
/* the search in progress: the bagel and what is being checked right now, like the hints on a game's loading screen */
function searchLoader(alive){
  const title=h('h2',{role:'status'},tx('search.loading_title')),count=h('div',{class:'step-n'}),line=h('p',{class:'step'},tx('search.loading_text'));
  const tips=[1,2,3,4,5].map(n=>'search.tip'+n),born=Date.now();
  let steps=[],at=0,tip=Math.floor(Math.random()*tips.length),slow=false;
  const say=(text,n='')=>{count.textContent=n;line.textContent=text;line.style.animation='none';void line.offsetWidth;line.style.animation=''};
  const next=()=>{
    if(at<steps.length){const s=steps[at++];
      return say(tx(s.theirs&&s.mine?'search.step_both':s.theirs?'search.step_theirs':'search.step_mine',{channel:s.channel}),tx('search.step_n',{n:at,total:steps.length}))}
    if(!slow&&Date.now()-born>45000){slow=true;return say(tx('search.slow'))}
    say(tx(tips[tip++%tips.length]));
  };
  const timer=setInterval(()=>{if(!alive())return clearInterval(timer);if(node.isConnected)next()},2600);
  const node=h('div',{class:'empty loader'},bagel(),title,count,line);
  return {node,set(res){
    title.textContent=tx(res.stage==='asking'?'search.ai_title':Date.now()-born<4000?'search.loading_title':'search.ai_queue');
    const same=res.steps.map(s=>s.channel).join('|')===steps.map(s=>s.channel).join('|');
    if(!same){steps=res.steps;at=0;if(steps.length)next()}
  }};
}

/* the live background: the page grid with some cells softly lit. Clusters gather at the sides and drift, the middle stays quiet
   because text lies there. Levels change in steps, a few cells per tick, so it costs next to nothing */
(function field(){
  const CELL=25,LIGHT=[0,.055,.11,.165],cv=h('canvas',{id:'field','aria-hidden':'true'}),g=cv.getContext('2d');
  if(!g)return;
  document.documentElement.append(cv);   // outside <body>: its zoom would blur the cells
  const still=matchMedia('(prefers-reduced-motion: reduce)'),lime=getComputedStyle(document.documentElement).getPropertyValue('--lime').trim();
  let cols=0,rows=0,px=CELL,lit=[],t=Math.random()*500;
  const rnd=(x,y,z)=>{const s=Math.sin(x*127.1+y*311.7+z*74.7)*43758.5453;return s-Math.floor(s)};
  const mix=(a,b,k)=>a+(b-a)*k*k*(3-2*k);
  const noise=(x,y,z)=>{const X=Math.floor(x),Y=Math.floor(y),Z=Math.floor(z),
    flat=q=>mix(mix(rnd(X,Y,q),rnd(X+1,Y,q),x-X),mix(rnd(X,Y+1,q),rnd(X+1,Y+1,q),x-X),y-Y);return mix(flat(Z),flat(Z+1),z-Z)};
  const want=(x,y)=>{
    const side=Math.min(1,Math.abs((x+.5)*CELL/innerWidth*2-1)),v=noise(x/2.6,y/3.4,t)*.72+rnd(x,y,9)*.28-(.8-.34*side*side);
    return v<=0?0:Math.min(side>.9?3:side>.62?2:1,1+Math.floor(v*14));
  };
  const cell=(x,y)=>{const n=lit[y*cols+x];g.clearRect(x*px+1,y*px+1,px-1,px-1);if(n){g.globalAlpha=LIGHT[n];g.fillStyle=lime;g.fillRect(x*px+1,y*px+1,px-1,px-1)}};
  function fit(){
    const dpr=Math.min(2,devicePixelRatio||1);px=Math.round(CELL*dpr);cols=Math.ceil(innerWidth/CELL);rows=Math.ceil(innerHeight/CELL);
    cv.width=cols*px;cv.height=rows*px;cv.style.width=cols*px/dpr+'px';cv.style.height=rows*px/dpr+'px';
    g.globalAlpha=.075;g.fillStyle='#f4f6df';
    for(let x=0;x<cols;x++)g.fillRect(x*px,0,1,cv.height);for(let y=0;y<rows;y++)g.fillRect(0,y*px,cv.width,1);
    lit=Array.from({length:cols*rows},(_,i)=>want(i%cols,Math.floor(i/cols)));
    for(let i=0;i<lit.length;i++)if(lit[i])cell(i%cols,Math.floor(i/cols));
  }
  fit();addEventListener('resize',fit);
  setInterval(()=>{
    if(document.hidden||still.matches)return;
    const hot=document.querySelector('.loader');t+=hot?.07:.018;   // while a search is running the field is livelier
    for(let i=0;i<lit.length;i++){
      if(Math.random()>(hot?.3:.12))continue;
      const x=i%cols,y=Math.floor(i/cols),n=want(x,y);if(n===lit[i])continue;
      lit[i]+=n>lit[i]?1:-1;cell(x,y);
    }
  },130);
})();

/* wording: comes inside the page (originals from texts.json + admins' edits); {name} marks an inserted value */
const TEXTS=window.VP_TEXTS||{};
const tx=(key,v)=>(TEXTS[key]??key).replace(/\{(\w+)\}/g,(m,n)=>v&&n in v?v[n]:m);
document.querySelectorAll('[data-tx]').forEach(n=>n.textContent=tx(n.dataset.tx));

/* ---------- state & transport ---------- */
const S={tab:'search',view:null,me:{},channels:[],deals:[],selected:null,dealsMode:null,dealsChannel:null,mineChannel:'all',mineMode:null,searchMode:{},go:null,busy:false,epoch:0,queue:Promise.resolve()};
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
function replaceChannel(ch){const old=S.channels.find(c=>c.id===ch.id);ch.auto=old?.auto??false;ch.rating=old?.rating??null;S.channels=S.channels.map(c=>c.id===ch.id?ch:c)}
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
const heading=(title,sub,section)=>h('div',{class:'fade intro'},h('h1',{class:'title'+(section?' section':'')},title),sub&&h('p',{class:'sub'},sub));
const btn=(label,cls,fn,arrow)=>{const b=h('button',{type:'button',class:'btn '+cls,onclick:fn},label);if(arrow)b.append(raw(PIXEL_ARROW));return b};
function empty(mood,title,text,action){return h('div',{class:'empty fade'},mascot(mood),h('h2',{},title),h('p',{},text),action)}
// the first thing one sees in the search: the mascot on dark glass, the offer on lime
function start(title,text,...actions){return h('section',{class:'start fade'},h('div',{class:'start-top'},mascot('think')),
  h('div',{class:'start-low'},h('h2',{},title),h('p',{},text),actions))}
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
const TAIL='<svg viewBox="0 0 34 22" aria-hidden="true"><path d="M2 22L8 2 32 22"/></svg>';   // of the speech bubble
function post(ch){
  const note=ch.rt_text?null:(ch.rt_synced?null:tx('card.no_preview'));
  return h('section',{class:'post'},raw(TAIL,'tail'),
    h('div',{class:'post-top'},h('span',{class:'cap'},'РТ-пост'+(KIND[ch.rt_media]?' · '+KIND[ch.rt_media]:'')),openPost(ch)),
    media(ch),
    ch.rt_text?h('div',{class:'rt'},richText(ch.rt_text,ch.rt_entities)):note&&h('div',{class:'rt soft'},note));
}
// how often this channel kept partners' posts to the end
function ratingLine(ch){
  const r=ch.rating;if(!r)return h('span',{},tx('card.new'));
  return h('span',{class:r.score<70?'bad':''},tx('card.rating')+' ',h('b',{},r.score+'%'),' · '+tx('card.rating_n',{ok:r.ok,all:r.ok+r.broken}));
}
function factsLine(ch){
  return h('div',{class:'facts'},h('span',{},h('b',{},fmt(ch.subs_count)),' '+tx('card.subs')),
    h('span',{},tx('card.min')+' ',h('b',{},ch.min_subs?fmt(ch.min_subs):'нет')),h('span',{},tx('card.duration')+' ',h('b',{},ch.vp_duration_hours+' ч')));
}
// the business card: the channel "says" its RT post in a speech bubble, the numbers lie on a ribbon, then the rules
function businessCard(ch,{badge,status,terms,cls='',footer}={}){
  const foot=h('div',{class:'bc-foot'},h('div',{class:'rating'},ratingLine(ch)),ch.own?null:reportButton(ch));
  return h('article',{class:'card glass biz '+cls},
    h('header',{class:'bc-head'+(ch.photo?'':' with-mascot')},
      h('div',{class:'bc-id'},
        h('div',{class:'bc-badges'},status,badge&&h('span',{class:'badge'},badge)),
        h('h2',{},ch.title),ch.username&&h('div',{class:'handle'},'@'+ch.username),ownerLine(ch)),
      ch.photo?null:mascot('cheer')),
    post(ch),factsLine(ch),
    ch.dni_words.length?h('div',{class:'rules'},h('div',{class:'cap'},tx('card.rejects')),tiles(ch.dni_words,'no')):null,
    ch.own&&foot,terms&&h('div',{class:'terms'},terms),footer,!ch.own&&foot);
}
function reportButton(ch){
  return h('button',{type:'button',class:'report',onclick:async ev=>{ev.stopPropagation();
    if(!await confirmAsk(tx('ask.report',{channel:ch.title})))return;
    try{const r=await api(`/channels/${ch.id}/report`,'POST',{});toast(r.duplicate?tx('toast.already_reported'):tx('toast.reported'))}catch(err){showError(err.message)}}},raw(I.horn),tx('card.report'));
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
    const card=render(items[i]);card.classList.add('front','deal-in');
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
    // the throw goes on from where the finger let go, with the stamp of the choice visible
    card.classList.remove('back','deal-in');void card.offsetWidth;card.classList.add('fly');
    card.querySelector(out>0?'.stamp.yes':'.stamp.no').style.opacity=1;
    card.style.transform=`translate3d(${out*(innerWidth/2+card.offsetWidth)}px,${card.dataset.y||24}px,0) rotate(${out*16}deg)`;
    setTimeout(()=>{i++;locked=false;paint();window.scrollTo({top:Math.min(scrollY,stage.offsetTop-80)});onPick(item,action.id,items.length-i,extra)},340);
  }
  // Vertical moves belong to the browser (touch-action: pan-y), so long cards scroll natively with inertia.
  // We only see horizontal drags; if the browser takes the touch for scrolling it sends pointercancel.
  function gesture(card){
    let sx=0,sy=0,dx=0,dy=0,mode=null,down=false,moved=false,frame=0,vx=0,lx=0,lt=0;
    const yes=card.querySelector('.stamp.yes'),no=card.querySelector('.stamp.no');
    const need=()=>Math.max(150,card.offsetWidth*.45);   // deliberate pull: ~45% of the card width
    const draw=()=>{   // once per frame, however often the finger reports
      frame=0;card.style.transform=`translate3d(${dx}px,${dy*.12}px,0) rotate(${dx/card.offsetWidth*9}deg)`;
      const k=Math.min(1,Math.max(0,(Math.abs(dx)-24)/(need()-24)));
      yes.style.opacity=dx>0?k:0;no.style.opacity=dx<0?k:0;
    };
    const rest=()=>{cancelAnimationFrame(frame);frame=0;card.classList.add('back');card.style.transform='';yes.style.opacity=no.style.opacity=0};
    card.addEventListener('pointerdown',ev=>{
      if(locked)return;
      down=true;mode=null;moved=false;sx=ev.clientX;sy=ev.clientY;dx=dy=vx=0;
    });
    card.addEventListener('pointermove',ev=>{
      if(!down)return;const x=ev.clientX-sx,y=ev.clientY-sy;
      if(!mode){
        if(Math.hypot(x,y)<10)return;
        if(Math.abs(y)>Math.abs(x)){down=false;return}   // vertical: leave it to scrolling
        mode='h';moved=true;card.setPointerCapture?.(ev.pointerId);card.classList.remove('back','fly','deal-in');
        sx+=Math.sign(x)*10;lx=ev.clientX;lt=ev.timeStamp;       // no jump by the 10px that were spent on recognising the gesture
      }
      const dt=ev.timeStamp-lt;
      if(dt>0){vx=vx*.6+(ev.clientX-lx)/dt*.4;lx=ev.clientX;lt=ev.timeStamp}
      dx=ev.clientX-sx;dy=y;frame||=requestAnimationFrame(draw);
    });
    const end=()=>{
      if(!down)return;down=false;if(frame){cancelAnimationFrame(frame);draw()}
      if(mode!=='h')return;
      card.dataset.y=Math.round(dy*.2);
      const fast=Math.abs(vx)>.8&&Math.abs(dx)>90&&vx*dx>0;      // a flick at the moment of release, not the average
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
  root.repaint=paint;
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
  c.hidden=!n;c.textContent=n;$('#own-chip').hidden=!S.me.own_channels;document.body.classList.toggle('has-chip',!!S.me.own_channels);
}
async function render(){
  const my=++S.epoch;content.replaceChildren();showError('');
  document.querySelectorAll('nav button').forEach(n=>n.classList.toggle('on',n.dataset.tab===S.tab));
  if(S.view)tg?.BackButton?.show();else tg?.BackButton?.hide();
  window.scrollTo(0,0);
  if(S.view?.name==='admin')return adminScreen(my);
  if(S.view?.name==='ai')return aiScreen(my);
  if(S.view?.name==='texts')return textsScreen(my);
  if(S.view?.name==='notify')return content.append(notifyScreen());
  if(S.view?.name==='history')return historyScreen(my);
  if(S.view?.name==='auto')return autoScreen(my);
  if(S.view?.name==='add')return content.append(addScreen());
  if(S.view?.name==='edit')return content.append(editScreen(S.channels.find(c=>c.id===S.view.id)));
  if(S.tab==='channels')return content.append(...channelsScreen());
  if(S.tab==='deals')return content.append(...dealsScreen());
  if(S.tab==='mine')return content.append(...mineScreen());
  await searchScreen(my);
}
const seg=(items,cur,pick)=>h('div',{class:'seg'},items.map(([id,label,extra])=>h('button',{type:'button',class:id===cur?'on':'',onclick:()=>pick(id)},label,extra)));

/* search: manual swiping or the autopilot */
async function searchScreen(my){
  content.append(heading(tx('search.title'),tx('search.sub'),true));
  if(!S.channels.length)return content.append(start(tx('search.nochannel_title'),tx('search.nochannel_text'),btn(tx('search.add'),'ink block',openAdd,true)));
  if(S.channels.length>1)content.append(h('div',{class:'chiprow'},S.channels.map(c=>h('button',{class:'pick'+(c.id===S.selected?' on':''),onclick:()=>{S.selected=c.id;render()}},c.title,c.auto?h('i',{class:'dot'}):null))));
  const own=S.channels.find(c=>c.id===S.selected);
  const mode=S.searchMode[own.id]||(own.auto?'auto':'manual');
  content.append(seg([['manual',tx('search.manual')],['auto',tx('auto.title'),own.auto?h('i',{class:'dot'}):null]],mode,m=>{S.searchMode[own.id]=m;render()}));
  if(mode==='auto')return autoChoice(own,my);
  if(!own.policy?.set)return content.append(policyQuestion(own));
  if(!own.is_active)return content.append(empty('smug',tx('search.paused_title'),tx('search.paused_text'),btn(tx('search.paused_button'),'line',()=>openEdit(own.id))));
  const holder=h('div',{});content.append(holder);
  content.append(h('div',{class:'after-deck'},btn(tx('history.title'),'line sm',()=>{S.view={name:'history'};render()})));
  // nothing is searched (and the AI is not asked) until the person says so: they may have come to edit DNI first
  const go=()=>{S.go=own.id},asked=S.go===own.id;S.go=null;   // one press = one search; coming back to the tab does not start it
  if(!asked)return holder.append(start(tx('search.ready_title'),own.dni_words.length?tx('search.ready_dni'):tx('search.ready_nodni'),
    btn(tx('search.find'),'ink block',()=>{go();render()},true),
    own.dni_words.length?null:btn(tx('search.set_dni'),'clear block',()=>openEdit(own.id))),aiLine(own));
  const wait=searchLoader(()=>my===S.epoch);holder.append(wait.node);
  const seen=new Set(),status=h('div',{class:'checking',hidden:true});content.insertBefore(status,holder);
  let pile=null,left=0,more=false,pulling=false,waiting=false;   // waiting = the AI is really at work and we keep asking
  const LOW=5;                                                   // cards left when the next portion is requested
  const nothing=()=>waiting||pulling||more?wait.node:
    empty('smug',tx('search.done_title'),tx('search.done_text'),btn(tx('search.refresh'),'line',()=>{go();run(load)}));
  const make=rows=>deck({
    items:rows,render:c=>businessCard(c,{cls:'swipe',badge:c.unchecked&&tx('search.badge_unchecked')}),
    labels:{right:tx('swipe.yes'),left:tx('swipe.no')},hint:tx('swipe.hint'),
    actions:[{id:'dislike',dir:'left',label:tx('swipe.no'),icon:I.close,cls:'no'},{id:'ban',dir:'left',aux:true,label:tx('swipe.ban'),icon:I.ban,cls:'sm ban',confirm:tx('ask.ban')},{id:'like',dir:'right',label:tx('swipe.like'),icon:I.heart,cls:'big'}],
    empty:nothing,
    onPick:(c,action)=>enqueue(async()=>{await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action});if(action==='like')toast(tx('toast.sent'));
      if(my===S.epoch&&more&&!waiting&&!pulling&&pile.left()<=LOW)pull()}),
  });
  const pull=async since=>{
    pulling=true;
    try{
      const [res]=await Promise.all([api(`/channels/${own.id}/candidates`+(since==null?'':'?since='+since)),pile?null:new Promise(r=>setTimeout(r,700))]);if(my!==S.epoch)return;   // a loader that only blinks looks like a glitch
      const fresh=res.items.filter(c=>!seen.has(c.id));fresh.forEach(c=>seen.add(c.id));
      pulling=false;left=res.checking;waiting=left>0;more=res.more&&(waiting||fresh.length>0);
      if(waiting)wait.set(res);
      status.hidden=!left&&!res.unchecked||!fresh.length&&!pile?.left();status.textContent=res.unchecked?tx('search.unchecked'):tx('search.checking',{n:left});
      if(!pile){pile=make(fresh);holder.replaceChildren(pile)}
      else if(fresh.length)pile.add(fresh);
      else if(!pile.left())pile.repaint();
      // the server holds the answer until something changes; tabs switched or screen re-rendered -> epoch changes and we stop
      if(waiting)setTimeout(()=>{if(my===S.epoch)pull(res.version)},400);
    }catch(err){if(my===S.epoch){pulling=waiting=more=false;status.hidden=true;if(pile&&!pile.left())pile.repaint();if(!pile)holder.replaceChildren();showError(err.message)}}
  };
  await pull();
}

// a clear answer to "is the neural network alive", for admins only (details are in the panel)
const aiTime=x=>new Date(x).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
function aiLine(own){
  if(!S.me.admin_available)return '';
  const a=S.me.ai||{},bad=['limit','down','off'].includes(a.state);
  if(!bad&&(!own.dni_words.length||!['ok','busy'].includes(a.state)))return '';   // nothing for it to do here, or nobody knows
  return h('div',{class:'ai-line '+a.state},h('i',{}),h('span',{},tx('search.ai_'+a.state,{time:a.until?aiTime(a.until):''})));
}
function policyQuestion(own){
  const ed=policyEditor(own.policy);
  const save=btn(tx('policy.save'),'lime block',()=>run(async()=>{replaceChannel(await api(`/channels/${own.id}/policy`,'PUT',ed.value()));await render()}));
  return h('div',{class:'stack fade'},h('div',{},h('h2',{class:'q-title'},tx('policy.title')),
    h('p',{class:'muted small'},tx('policy.text',{channel:own.title}))),ed,save);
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
// first only the choice between the two ways to publish; days, times and numbers are on the page behind each
async function autoChoice(own,my){
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:220px'}));content.append(holder);
  let ap;try{ap=await api(`/channels/${own.id}/autopilot`)}catch(err){holder.replaceChildren();return showError(err.message)}
  if(my!==S.epoch)return;
  const state=()=>(ap.mode==='slots'?[slotText(ap.next_run),tx('auto.ready_n',{n:ap.ready.length,quota:ap.quota})]:
    [ap.no_limit?tx('auto.taken_all',{n:ap.taken}):tx('auto.taken_n',{n:ap.taken,quota:ap.quota}),tx('auto.waiting_n',{n:ap.waiting.length})]);
  const card=(mode,title,text)=>{const on=ap.enabled&&ap.mode===mode;
    return h('button',{type:'button',class:'choice'+(on?' on':''),onclick:()=>{S.view={name:'auto',mode};render()}},
      h('span',{class:'choice-top'},h('b',{},title),on?h('span',{class:'pill on'},tx('auto.pill_on')):null,raw(PIXEL_ARROW)),
      h('span',{class:'choice-text'},text),
      on?h('span',{class:'choice-state'},state().map(x=>h('span',{},x))):null)};
  holder.replaceChildren(h('div',{class:'choices fade'},h('p',{class:'muted small'},tx('auto.choose')),
    card('slots',tx('auto.mode_slots'),tx('auto.pick_slots')),card('now',tx('auto.mode_now'),tx('auto.pick_now'))));
}
async function autoScreen(my){
  const own=S.channels.find(c=>c.id===S.selected),mode=S.view.mode,free=mode==='now';
  if(!own){S.view=null;return render()}
  content.append(heading(free?tx('auto.mode_now'):tx('auto.mode_slots'),tx('auto.page_sub',{channel:own.title})));
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:260px'}));content.append(holder);
  let ap;try{ap=await api(`/channels/${own.id}/autopilot`)}catch(err){holder.replaceChildren();return showError(err.message)}
  if(my!==S.epoch)return;
  const tz=ap.tz||Intl.DateTimeFormat().resolvedOptions().timeZone||'Europe/Moscow';
  let days=new Set(ap.weekdays),enabled=ap.enabled&&ap.mode===mode,limited=!ap.no_limit;
  const dayRow=h('div',{class:'days'});
  const paintDays=()=>dayRow.replaceChildren(...DAYS.map((d,i)=>h('button',{type:'button',class:'pick'+(days.has(i)?' on':''),onclick:()=>{days.has(i)?days.delete(i):days.add(i);paintDays()}},d)));
  paintDays();
  const time=h('input',{type:'time',value:ap.time,required:true});
  const quota=input('number',ap.quota,{min:1,max:50,step:1,inputmode:'numeric',required:true});
  const gap=input('number',ap.gap,{min:1,max:1440,step:1,inputmode:'numeric',required:true});
  const save=async on=>{
    if(mode==='slots'&&!days.size)throw Error('Выберите хотя бы один день.');
    await api(`/channels/${own.id}/autopilot`,'PUT',{enabled:on,mode,no_limit:!limited,weekdays:days.size?[...days]:ap.weekdays,time:time.value||ap.time,tz:ap.tz||tz,
      quota:Number(quota.value)||ap.quota,gap:Number(gap.value)||ap.gap});
    own.auto=on;S.searchMode[own.id]='auto';toast(on?tx('toast.auto_on'):tx('toast.saved'));await render();
  };
  const sw=h('button',{type:'button',class:'switch'+(enabled?' on':''),role:'switch','aria-checked':String(enabled),'aria-label':tx('auto.title'),
    onclick:()=>run(()=>save(!enabled))});
  const endless=free&&ap.no_limit,ready=free?ap.taken:ap.ready.length,pct=Math.min(100,Math.round(ready/ap.quota*100));
  const status=h('div',{class:'auto-status'},
    h('div',{class:'auto-head'},h('div',{},h('h2',{},tx('auto.title')),h('small',{},enabled?tx('auto.on'):ap.enabled?tx('auto.other'):tx('auto.off'))),sw),
    enabled&&h('div',{class:'slot'},h('span',{class:'cap'},tx(free?'auto.now_title':'auto.slot')),h('b',{},free?tx('auto.now_when'):slotText(ap.next_run))),
    !enabled||endless?null:h('div',{class:'meter'},h('i',{style:`width:${pct}%`})),
    enabled&&h('div',{class:'meter-text'},h('span',{},endless?tx('auto.taken_all',{n:ready}):tx(free?'auto.taken_n':'auto.ready_n',{n:ready,quota:ap.quota})),h('span',{},tx('auto.waiting_n',{n:ap.waiting.length}))));
  const form=h('form',{class:'auto-form'}),how=h('details',{class:'how'});
  const paint=()=>{
    const submit=h('button',{type:'submit',class:'btn lime block'},!enabled?tx('auto.enable'):free?tx('auto.save_now'):tx('auto.save'));
    const limit=h('button',{type:'button',class:'switch'+(limited?' on':''),role:'switch','aria-checked':String(limited),'aria-label':tx('auto.limit'),onclick:()=>{limited=!limited;paint()}});
    form.replaceChildren(...[...(free?[h('small',{class:'muted'},tx('auto.now_hint')),
      h('div',{class:'auto-head limit'},h('div',{},h('b',{},tx('auto.limit')),h('small',{},limited?tx('auto.limit_hint'):tx('auto.nolimit_hint'))),limit),
      limited?fieldBlock(tx('auto.quota'),quota):null]:
      [fieldBlock(tx('auto.days'),dayRow,tx('auto.days_hint')),
      fieldBlock(tx('auto.time'),time),fieldBlock(tx('auto.quota'),quota,tx('auto.quota_hint')),
      fieldBlock(tx('auto.gap'),gap,tx('auto.gap_hint')),
      h('small',{class:'muted tz'},tx('auto.tz',{zone:ap.tz||tz}))]),submit].filter(Boolean));
    how.replaceChildren(h('summary',{},tx('auto.how')),...(free?[tx('auto.now_how1'),tx('auto.now_how2'),tx('auto.now_how3')]:[tx('auto.how1'),tx('auto.how2'),tx('auto.how3')]).map(x=>h('p',{},x)));
  };
  paint();
  form.onsubmit=ev=>{ev.preventDefault();run(()=>save(true))};
  const lists=h('div',{class:'stack'},
    ap.ready.length?h('div',{class:'plain-list'},h('div',{class:'cap'},tx('auto.ready')),ap.ready.map(c=>miniRow(c,tx('auto.row_accepted')))):null,
    ap.waiting.length?h('div',{class:'plain-list'},h('div',{class:'cap'},tx('auto.waiting')),ap.waiting.map(c=>miniRow(c,tx('auto.row_sent')))):null);
  holder.replaceChildren(h('div',{class:'stack fade'},status,form,lists,how,h('div',{class:'after-deck'},btn(tx('form.back'),'line sm',()=>{S.view=null;render()}))));
}

/* skipped earlier: take a skip back and propose a VP after all */
async function historyScreen(my){
  content.append(heading(tx('history.title'),tx('history.sub')));
  const own=S.channels.find(c=>c.id===S.selected);
  if(!own)return content.append(empty('think','Нет каналов',tx('deals.none_text')));
  const list=h('div',{class:'stack'},h('div',{class:'skeleton',style:'height:180px'}));content.append(list);
  try{
    const rows=await api(`/channels/${own.id}/history`);if(my!==S.epoch)return;
    const none=()=>empty('smug',tx('history.empty_title'),tx('history.empty_text'));
    list.replaceChildren(...(rows.length?rows.map(c=>{
      const card=businessCard(c,{badge:tx('history.badge'),cls:'fade',footer:btn(tx('history.button'),'lime block',()=>run(async()=>{
          await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action:'like',revive:true});
          toast(tx('toast.sent'));card.remove();if(!list.children.length)list.append(none())}))});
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
    if(ch.auto)api(`/channels/${ch.id}/autopilot`).then(ap=>{if(ap.enabled&&ap.next_run)slotChip.append(h('button',{type:'button',class:'pick on',onclick:()=>close(ap.next_run)},tx('when.slot',{time:slotText(ap.next_run)})))}).catch(()=>{});
    const bg=h('div',{class:'sheet-bg',onclick:ev=>{if(ev.target===bg)close(null)}},
      h('div',{class:'sheet glass',role:'dialog','aria-label':tx('deals.later')},
        h('h3',{},tx('when.title')),
        h('p',{class:'muted small'},tx('when.text',{channel:ch.title})),
        slotChip,chips,fieldBlock(tx('when.custom'),custom),
        h('div',{class:'row'},btn('Отмена','line',()=>close(null)),btn(tx('deals.later'),'lime',()=>{
          const d=new Date(custom.value);if(isNaN(d)||d<=new Date())return custom.setCustomValidity('Выберите время в будущем'),custom.reportValidity();close(d.toISOString())}))));
    document.body.append(bg);document.body.classList.add('sheet-open');
  });
}

/* deals */
const dealStatus=d=>tx('status.'+(d.status==='approved'&&d.auto&&!d.queued?'slot':d.status));
const pendingFor=id=>S.deals.filter(d=>d.incoming&&d.status==='pending'&&d.mine.id===id);
async function answer(d,accept,at){
  const res=await api(`/deals/${d.id}/decision`,'POST',accept?{accept:true,...(at?{at}:{})}:{accept:false});
  d.status=accept?'approved':'cancelled';updateChrome();
  toast(!accept?tx('toast.declined'):res.when?tx('toast.accepted_when',{time:res.when}):res.auto?tx('toast.accepted_slot'):'Принято');
}
function dealsScreen(){
  const out=[heading(tx('nav.deals'),tx('deals.sub'),true)];
  const chans=S.channels;
  if(!chans.length)return [...out,empty('think',tx('deals.none_title'),tx('deals.none_text'),btn(tx('search.add'),'lime',openAdd,true))];
  const stillValid=S.dealsChannel==='all'||chans.some(c=>c.id===S.dealsChannel);
  if(!stillValid)S.dealsChannel=null;
  if(S.dealsChannel==null)S.dealsChannel=(chans.find(c=>pendingFor(c.id).length)||chans[0]).id;
  const sel=S.dealsChannel,own=chans.find(c=>c.id===sel);
  const pending=sel==='all'?[]:pendingFor(sel);
  const mode=S.dealsMode||(pending.length?'swipe':'list');
  const effective=mode==='swipe'&&sel==='all'?'list':mode;
  out.push(h('div',{class:'chiprow'},
    chans.map(c=>{const n=pendingFor(c.id).length;return h('button',{class:'pick'+(c.id===sel?' on':''),onclick:()=>{S.dealsChannel=c.id;render()}},c.title,n?h('b',{class:'n'},n):null)}),
    h('button',{class:'pick'+(sel==='all'?' on':''),onclick:()=>{S.dealsChannel='all';render()}},tx('deals.all'))));
  out.push(h('div',{class:'for-channel'},h('span',{class:'cap'},sel==='all'?tx('deals.for_all'):tx('deals.for_one')),
    h('div',{class:'big'},own?own.title:tx('deals.all')),
    own&&h('small',{},pending.length?tx('deals.waiting_n',{n:pending.length}):tx('deals.no_new'))));
  const mine=S.deals.filter(d=>d.incoming&&d.status==='pending'&&(sel==='all'||d.mine.id===sel));
  out.push(seg([['swipe',tx('deals.swipes'),pending.length?h('b',{},pending.length):null],['list',tx('deals.list'),h('b',{},mine.length)]],effective,m=>{S.dealsMode=m;render()}));
  if(effective==='swipe'){
    out.push(pending.length?deck({
      items:pending,labels:{right:tx('swipe.deal_yes'),left:tx('swipe.deal_no')},hint:tx('swipe.deal_hint'),
      render:d=>businessCard(d.partner,{badge:d.auto?tx('deals.badge_auto'):tx('deals.badge'),cls:'swipe',terms:[tx('deals.terms',{channel:d.partner.title,theirs:d.a_duration,mine:d.b_duration})]}),
      actions:[{id:'no',dir:'left',label:tx('deals.decline'),icon:I.close,cls:'no'},
               ...(own.policy.mode==='asap'?[{id:'later',dir:'right',aux:true,label:tx('deals.later'),icon:I.clock,cls:'sm later',prompt:d=>askWhen(d.mine)}]:[]),
               {id:'yes',dir:'right',label:tx('deals.accept'),icon:I.check,cls:'big'}],
      empty:()=>empty('cheer',tx('deals.sorted_title'),tx('deals.sorted_text'),btn(tx('deals.sorted_button'),'line',()=>{S.dealsMode='list';render()})),
      onPick:(d,action,_,at)=>enqueue(()=>answer(d,action!=='no',at)),
    }):empty('smug',tx('deals.noin_title'),tx('deals.noin_text'),btn(tx('search.partner'),'lime',()=>navigate('search'),true)));
    return out;
  }
  if(!mine.length)return [...out,empty('smug',tx('deals.noin_title'),tx('deals.noin_text'),btn(tx('search.partner'),'lime',()=>navigate('search'),true))];
  return [...out,h('div',{class:'stack'},mine.map(dealCard))];
}
function dealCard(d){
  const p=d.partner,card=h('article',{class:'glass card deal fade'},
    h('div',{class:'head'},h('div',{},h('div',{class:'when'},(d.incoming?tx('deals.incoming'):tx('deals.outgoing'))+(d.auto?' · автопилот':'')+' · '+time(d.created_at)),h('h3',{},d.a_title+' ↔ '+d.b_title)),
      h('span',{class:'pill s-'+d.status+(d.status==='approved'?' on':'')},dealStatus(d))),
    h('div',{class:'muted small'},`${d.a_title}: ${d.a_duration} ч · ${d.b_title}: ${d.b_duration} ч · ПДП партнёра ${fmt(p.subs_count)}`));
  const more=btn('Визитка партнёра ↓','line block',()=>{const c=card.querySelector('.card');if(c){c.remove();more.textContent='Визитка партнёра ↓'}else{more.after(businessCard(p,{cls:'inline'}));more.textContent='Свернуть визитку ↑'}});
  card.append(more);
  if(d.incoming&&d.status==='pending')card.append(h('div',{class:'row three'},
    btn(tx('deals.decline'),'line',()=>decide(d,false)),d.mine.policy.mode==='asap'?btn(tx('deals.later'),'line',()=>decide(d,true,true)):null,btn(tx('deals.accept'),'lime',()=>decide(d,true))));
  if(d.cancellable&&!(d.incoming&&d.status==='pending'))card.append(btn(tx(d.status==='pending'?'deals.withdraw':'deals.cancel'),'danger block',()=>cancelDeal(d)));
  if(d.posts.length)card.append(h('div',{class:'timeline'},d.posts.map(x=>h('div',{},h('b',{},x.title+' · '+tx('status.post_'+(x.removed_early_at?'early':x.status))),
    h('div',{},tx('status.times',{published:time(x.published_at||x.scheduled_publish_at),deleted:time(x.removed_early_at||x.scheduled_delete_at)}))))));
  return card;
}

/* everything already in motion: sent and unanswered, queued or live, finished */
const myGroup=d=>d.status==='pending'?(d.incoming?null:'waiting'):d.status==='approved'?'active':'past';
function mineScreen(){
  const out=[heading(tx('my.title'),tx('my.sub'),true)];
  if(!S.channels.length)return [...out,empty('think',tx('deals.none_title'),tx('deals.none_text'),btn(tx('search.add'),'lime',openAdd,true))];
  if(S.mineChannel!=='all'&&!S.channels.some(c=>c.id===S.mineChannel))S.mineChannel='all';
  const sel=S.mineChannel;
  if(S.channels.length>1)out.push(h('div',{class:'chiprow'},[['all',tx('deals.all')],...S.channels.map(c=>[c.id,c.title])].map(([id,title])=>
    h('button',{class:'pick'+(id===sel?' on':''),onclick:()=>{S.mineChannel=id;render()}},title))));
  const groups={waiting:[],active:[],past:[]};
  for(const d of S.deals){const g=myGroup(d);if(g&&(sel==='all'||d.mine.id===sel))groups[g].push(d)}
  const mode=S.mineMode||(groups.waiting.length?'waiting':groups.active.length?'active':'past');
  out.push(seg([['waiting',tx('my.waiting')],['active',tx('my.active')],['past',tx('my.past')]].map(([id,label])=>[id,label,groups[id].length?h('b',{},groups[id].length):null]),mode,m=>{S.mineMode=m;render()}));
  const rows=groups[mode];
  out.push(rows.length?h('div',{class:'stack'},rows.map(dealCard)):
    empty('smug',tx('my.'+mode+'_none'),tx('my.'+mode+'_hint'),mode==='past'?null:btn(tx('search.partner'),'lime',()=>navigate('search'),true)));
  return out;
}
async function cancelDeal(d){
  if(!await confirmAsk(tx(d.status==='pending'?'ask.withdraw':'ask.cancel',{channel:d.partner.title})))return;
  run(async()=>{const res=await api(`/deals/${d.id}/cancel`,'POST',{});toast(tx(res.was==='pending'?'toast.withdrawn':'toast.cancelled'));await load()});
}
async function decide(d,accept,postpone){
  let at;if(postpone){at=await askWhen(d.mine);if(!at)return}
  run(async()=>{await answer(d,accept,at);await render()});
}

/* channels */
function channelsScreen(){
  const out=[heading(tx('channels.title'),tx('channels.sub'),true)];
  const list=h('div',{class:'stack'});
  for(const c of S.channels)list.append(businessCard(c,{cls:'fade',
    status:[statusPill(c.is_active,tx('channels.active'),tx('channels.paused')),c.auto?h('span',{class:'badge'},tx('channels.auto')):null],
    footer:btn(tx('channels.edit'),'line block',()=>openEdit(c.id))}));
  list.append(h('button',{class:'add-tile',onclick:openAdd},raw(I.plus),tx('search.add'),h('small',{},tx('channels.add_hint'))));
  list.append(btn(tx('notify.title'),'line block',()=>{S.view={name:'notify'};render()}));
  if(S.channels.length>1||S.me.own_channels)list.append(ownBox());      // one channel has nobody to meet
  if(S.me.admin_available)list.append(btn('Админ-панель: все визитки и пользователи','line block',()=>{S.view={name:'admin'};render()}));
  return [...out,list];
}
const NOTIFY=['requests','decisions','posts','cancels','problems','autopilot','edits'];
function notifyScreen(){
  return h('div',{},heading(tx('notify.title'),tx('notify.sub')),h('div',{class:'stack fade'},NOTIFY.map(k=>{
    const on=S.me.notify[k];
    return h('div',{class:'admin-box'},h('div',{},h('b',{},tx('notify.'+k)),h('small',{},tx(`notify.${k}_hint`))),
      h('button',{class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),'aria-label':tx('notify.'+k),onclick:ev=>{const sw=ev.currentTarget;run(async()=>{
        S.me.notify=(await api('/prefs','POST',{kind:k,on:!S.me.notify[k]})).notify;
        sw.classList.toggle('on',S.me.notify[k]);sw.setAttribute('aria-checked',String(S.me.notify[k]))})}}));
  }),btn(tx('form.back'),'line block',()=>{S.view=null;render()})));
}
function ownBox(){
  const on=!!S.me.own_channels;
  return h('div',{class:'admin-box'},h('div',{},h('b',{},tx('channels.own')),h('small',{},tx('channels.own_hint'))),
    h('button',{class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),'aria-label':tx('channels.own'),onclick:()=>run(async()=>{
      await api('/own_channels','POST',{enabled:!on});toast(!on?tx('toast.own_on'):tx('toast.own_off'));await load()})}));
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
    const sg=seg([['asap',tx('policy.asap')],['window',tx('policy.window')]],mode,m=>{mode=m;paint()});sg.classList.add('flat');
    box.replaceChildren(sg,
      mode==='window'?h('div',{class:'stack fade'},fieldBlock(tx('auto.days'),dayRow),fieldBlock(tx('policy.from'),from),fieldBlock(tx('policy.to'),to),
        h('small',{class:'muted tz'},tx('policy.tz',{zone:p.tz||TZ}))):h('small',{class:'muted'},tx('policy.asap_hint')));
  };
  paint();
  box.value=()=>{
    if(mode==='window'&&!days.size)throw Error('Выберите хотя бы один разрешённый день.');
    if(mode==='window'&&from.value>=to.value)throw Error('Время «С» должно быть раньше времени «До».');
    return {mode,days:days.size?[...days]:[0,1,2,3,4,5,6],from:from.value||'10:00',to:to.value||'22:00',tz:TZ};
  };
  return box;
}
const policyField=p=>{const ed=policyEditor(p);const f=fieldBlock(tx('policy.field'),ed,tx('policy.field_hint'));f.value=ed.value;return f};

function rulesFields(c){
  const f={dni:input('text',c?.dni_words.join(', '),{placeholder:tx('form.dni_example')}),
    min:input('number',c?.min_subs??0,{required:true,min:0,max:100000000,step:1,inputmode:'numeric'}),dur:durationPicker(c?.vp_duration_hours??24)};
  const nodes=[fieldBlock(tx('form.dni'),f.dni,tx('form.dni_hint')),
    fieldBlock(tx('form.min'),f.min),fieldBlock(tx('form.duration'),f.dur)];
  f.policy=policyField(c?.policy);nodes.push(f.policy);
  return {f,nodes};
}
const openTg=url=>tg?.openTelegramLink?tg.openTelegramLink(url):window.open(url,'_blank','noopener');
function addScreen(){
  const my=S.epoch,{f,nodes}=rulesFields(null),[dni,...rest]=nodes;
  const link=input('url',null,{required:true,placeholder:'https://t.me/ваш_канал/123',inputmode:'url'});
  const submit=h('button',{type:'submit',class:'btn lime block'},tx('add.submit'));
  const first=h('div',{class:'pick-step'}),forward=btn(tx('add.forward'),'line block',()=>tg?.close?.());forward.hidden=true;
  let picked=null,watch=0;
  const paint=wait=>first.replaceChildren(...(picked?
    [h('div',{class:'picked'},raw(I.check),picked.title),btn(tx('add.pick_again'),'line sm',pick)]:
    [btn(wait?tx('add.pick_wait'):tx('add.pick'),'lime block',pick,!wait),h('small',{class:'muted'},tx('add.pick_hint')),
     h('small',{class:'muted'},tx('add.pick_manual',{bot:S.me.bot?'@'+S.me.bot:'бота'}))]));
  // the choice goes from Telegram to the bot, so we ask the server until it is there
  const poll=async(turn,until)=>{
    while(turn===watch&&my===S.epoch&&Date.now()<until){
      const res=document.hidden?null:await api('/connect').catch(()=>null);
      if(turn!==watch||my!==S.epoch)return;
      if(res?.channel){
        if(res.channel.id&&S.channels.some(c=>c.id===res.channel.id)){toast(tx('add.known'));return openEdit(res.channel.id)}
        picked=res.channel;forward.hidden=!tg?.close;paint();if(picked.username)link.placeholder=`https://t.me/${picked.username}/123`;return}
      await new Promise(r=>setTimeout(r,1500));
    }
    if(turn===watch&&my===S.epoch)paint();
  };
  const pick=()=>run(async()=>{
    const res=await api('/connect','POST',{}),turn=++watch;picked=null;forward.hidden=true;paint(true);
    if(res.button&&tg?.requestChat&&tg.isVersionAtLeast?.('9.6'))
      tg.requestChat(res.button,ok=>{if(turn!==watch)return;if(ok)poll(turn,Date.now()+30000);else{watch++;paint()}});
    else{openTg(res.link);poll(turn,Date.now()+180000)}
  });
  paint();
  const form=h('form',{class:'fade'},
    fieldBlock(tx('add.step_channel'),first),
    fieldBlock(tx('add.step_post'),h('div',{class:'pick-step'},h('small',{class:'muted'},tx('add.link_help')),link,forward)),
    dni,h('details',{class:'more-rules'},h('summary',{},tx('add.rules')),h('small',{class:'muted'},tx('add.rules_hint')),h('div',{class:'stack'},rest)),submit,
    btn(tx('form.back'),'line block',()=>{S.view=null;render()}));
  link.setAttribute('aria-label',tx('add.link'));
  form.onsubmit=ev=>{ev.preventDefault();submit.disabled=true;submit.textContent=tx('add.checking');
    run(async()=>{try{const made=await api('/channels','POST',{post_link:link.value,dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value(),policy:f.policy.value()});
      toast(tx('toast.channel_added'));S.view=null;S.tab='search';S.selected=made.id;await load()}finally{submit.disabled=false;submit.textContent=tx('add.submit')}})};
  return h('div',{},heading(tx('add.title'),tx('add.sub')),form);
}
const confirmAsk=text=>new Promise(res=>tg?.showConfirm?tg.showConfirm(text,res):res(window.confirm(text)));
async function removeChannel(c){
  if(!await confirmAsk(tx('ask.delete',{channel:c.title})))return;
  run(async()=>{
    const res=await api('/channels/'+c.id,'DELETE');
    toast(res.keep_bot_until?tx('toast.channel_removed_later',{time:time(res.keep_bot_until)}):tx('toast.channel_removed'));
    S.view=null;await load();
  });
}
// any picture from the phone -> JPEG no larger than 1280px, small enough for the server
async function shrink(file){
  const img=await createImageBitmap(file).catch(()=>{throw Error('Не удалось прочитать картинку. Выберите JPG или PNG.')});
  for(const [side,q] of [[1280,.86],[1280,.72],[1000,.7],[800,.6]]){
    const k=Math.min(1,side/Math.max(img.width,img.height)),cv=document.createElement('canvas');
    cv.width=Math.round(img.width*k);cv.height=Math.round(img.height*k);
    const ctx=cv.getContext('2d');ctx.fillStyle='#171a16';ctx.fillRect(0,0,cv.width,cv.height);ctx.drawImage(img,0,0,cv.width,cv.height);
    const blob=await new Promise(r=>cv.toBlob(r,'image/jpeg',q));
    if(blob&&blob.size<=900000)return blob;
  }
  throw Error('Картинка слишком большая.');
}
function bannerField(c){
  const send=async(method,body)=>{
    const res=await fetch(`/api/channels/${c.id}/banner`,{method,headers:{'X-Telegram-Init-Data':tg?.initData||'','Content-Type':'image/jpeg'},body});
    const data=await res.json().catch(()=>({}));if(!res.ok)throw Error(data.error||'Ошибка сервера');
    replaceChannel(data);toast(method==='PUT'?tx('toast.banner_on'):tx('toast.banner_off'));await render();
  };
  const file=h('input',{type:'file',accept:'image/*',hidden:true,onchange:()=>{const f=file.files[0];if(f)run(async()=>send('PUT',await shrink(f)))}});
  return fieldBlock(tx('form.banner'),h('div',{class:'stack'},file,btn(c.banner?tx('form.banner_replace'):tx('form.banner_upload'),'line block',()=>file.click()),
    c.banner?btn(tx('form.banner_remove'),'danger block',()=>run(()=>send('DELETE'))):null),
    tx('form.banner_hint'));
}
function editScreen(c){
  if(!c){S.view=null;return h('div')}
  const {f,nodes}=rulesFields(c);
  const interval=input('number',c.post_interval_minutes,{required:true,min:1,max:1440,step:1,inputmode:'numeric'});
  const link=input('url',null,{placeholder:'https://t.me/'+(c.username||'канал')+'/456',inputmode:'url'});
  let on=c.is_active;
  const active=h('button',{type:'button',class:'switch'+(on?' on':''),role:'switch','aria-checked':String(on),onclick:()=>{on=!on;active.classList.toggle('on',on);active.setAttribute('aria-checked',String(on))}});
  let shown=c.show_owner;
  const showOwner=h('button',{type:'button',class:'switch'+(shown?' on':''),role:'switch','aria-checked':String(shown),'aria-label':tx('form.owner'),onclick:()=>{shown=!shown;showOwner.classList.toggle('on',shown);showOwner.setAttribute('aria-checked',String(shown))}});
  const save=h('button',{type:'submit',class:'btn lime block'},tx('form.save'));
  const form=h('form',{class:'fade'},
    fieldBlock(tx('form.post'),link,tx('form.post_hint')),
    bannerField(c),...nodes,fieldBlock(tx('form.interval'),interval),
    h('div',{class:'admin-box'},h('div',{},h('b',{},tx('form.active')),h('small',{},tx('form.active_hint'))),active),
    h('div',{class:'admin-box'},h('div',{},h('b',{},tx('form.owner')),h('small',{},tx('form.owner_hint'))),showOwner),
    save,btn(tx('form.back'),'line block',()=>{S.view=null;render()}),btn(tx('form.delete'),'danger block',()=>removeChannel(c)),
    h('div',{class:'cap preview-cap'},tx('form.preview')),businessCard(c));
  form.onsubmit=ev=>{ev.preventDefault();save.disabled=true;save.textContent='Сохраняю…';
    run(async()=>{try{replaceChannel(await api('/channels/'+c.id,'PUT',{dni:f.dni.value,min_subs:Number(f.min.value),duration:f.dur.value(),interval:Number(interval.value),active:on,show_owner:shown,post_link:link.value,policy:f.policy.value()}));
      toast(tx('toast.saved'));S.view=null;await render()}finally{save.disabled=false;save.textContent=tx('form.save')}})};
  return h('div',{},heading(tx('form.title'),c.title),form);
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
    list.map(c=>h('div',{class:'ob-row'},h('div',{},h('b',{},c.title),h('small',{},[c.username&&'@'+c.username,fmt(c.subs_count)+' подп.',c.is_active?'в поиске':'пауза',c.auto?'автопилот':null,c.deals+' заявок',c.reports?('жалоб: '+c.reports):null,c.rating?`надёжность ${c.rating.score}%`:null,c.rating?.broken?`снято раньше срока: ${c.rating.broken}`:null].filter(Boolean).join(' · '))),
      h('div',{class:'ob-act'},h('a',{class:'link',href:c.rt_url,target:'_blank',rel:'noopener'},'пост ↗'),
        c.rating?.broken?btn('Простить','line sm',async()=>{if(await confirmAsk('Не учитывать прошлые досрочные удаления в «'+c.title+'»?'))act(()=>api('/admin/excuse','POST',{channel:c.id}),'Надёжность восстановлена')}):null,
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
  holder.before(btn('Тексты приложения и бота','line block ai-open',()=>{S.view={name:'texts'};render()}));
  holder.before(btn('Нейронка: обучение и отклонённое','line block ai-open',()=>{S.view={name:'ai'};render()}));
}

/* wording of the app: only the words, never the look */
async function textsScreen(my){
  content.append(heading('Тексты','Меняется только формулировка. В приложении её увидят при следующем открытии, в чате — со следующего сообщения.'));
  const holder=h('div',{},h('div',{class:'skeleton',style:'height:200px'}));content.append(holder);
  let data;try{data=await api('/admin/texts')}catch(err){holder.remove();return showError(err.message)}
  if(my!==S.epoch)return;
  const {groups,bot_groups,defaults,changed,entities}=data,open=new Set();
  let where=S.textsWhere||'app';
  const find=input('text','',{placeholder:'Найти: введите слова из текста','aria-label':'Поиск по текстам'}),list=h('div',{class:'stack'});
  const inChat=key=>key.split('.')[0] in bot_groups;
  const compose=key=>run(async()=>{
    await api('/admin/texts/compose','POST',{key});
    toast('Бот ждёт новый текст в чате');setTimeout(()=>tg?.close?.(),900)});
  const line=key=>{
    const box=h('div',{class:'text-item'});
    const view=()=>box.replaceChildren(h('button',{type:'button',class:'text-open',onclick:edit},h('span',{},entities[key]?richText(changed[key],entities[key]):changed[key]??defaults[key]),changed[key]!=null?h('i',{class:'badge'},'изменён'):null)); // h() drops nulls, replaceChildren() does not
    const save=value=>run(async()=>{
      const res=await api('/admin/texts','PUT',{key,value});if(!inChat(key))TEXTS[key]=res.value;
      if(res.entities.length)entities[key]=res.entities;else delete entities[key];
      if(res.changed)changed[key]=res.value;else delete changed[key];
      document.querySelectorAll('[data-tx]').forEach(n=>n.textContent=tx(n.dataset.tx));
      view();toast(res.changed?'Текст сохранён':'Вернули исходный текст')});
    const edit=()=>{
      const area=h('textarea',{rows:Math.min(8,1+Math.ceil(defaults[key].length/32)),maxlength:1000,'aria-label':'Текст'});area.value=changed[key]??defaults[key];
      const slots=[...new Set(defaults[key].match(/\{\w+\}/g)||[])];
      box.replaceChildren(...[area,slots.length?h('small',{class:'muted'},'Оставьте как есть, сюда подставятся данные: '+slots.join(', ')):null,
        entities[key]?h('small',{class:'muted'},'Премиум-эмодзи и оформление сохранятся там, где вы не меняли слова.'):null,
        changed[key]!=null?h('small',{class:'muted'},'Было: '+defaults[key]):null,
        inChat(key)?btn('Изменить в чате: премиум-эмодзи, жирный, ссылки','line sm',()=>compose(key)):null,
        h('div',{class:'row'},btn('Отмена','line sm',view),changed[key]!=null?btn('Вернуть','line sm',()=>save(null)):null,btn('Сохранить','lime sm',()=>save(area.value)))].filter(Boolean));
      area.focus();
    };
    view();return box;
  };
  const tabs=h('div',{});
  const paint=()=>{
    tabs.replaceChildren(seg([['app','Приложение'],['bot','Сообщения бота']],where,id=>{where=S.textsWhere=id;paint()}));
    const q=find.value.trim().toLowerCase();
    const parts=Object.entries(where==='app'?groups:bot_groups).map(([id,name])=>{
      const keys=Object.keys(defaults).filter(k=>k.startsWith(id+'.')&&(!q||(changed[k]??defaults[k]).toLowerCase().includes(q)));
      if(!keys.length)return null;
      const d=h('details',{class:'text-group'},h('summary',{},`${name} · ${keys.length}`),keys.map(line));
      d.open=!!q||open.has(id);d.ontoggle=()=>{if(!find.value.trim())d.open?open.add(id):open.delete(id)};return d;
    }).filter(Boolean);
    list.replaceChildren(...(parts.length?parts:[h('p',{class:'muted'},'Такого текста нет. Попробуйте одно слово.')]));
  };
  find.oninput=paint;paint();
  holder.replaceChildren(h('div',{class:'stack'},tabs,find,list,btn('Назад в админ-панель','line block',()=>{S.view={name:'admin'};render()})));
}

const AI_STATE={ok:'Работает',busy:'Отвечает прямо сейчас',limit:'Лимит исчерпан',down:'Не отвечает',idle:'Давно не спрашивали'};
function healthBox(first,queued,my){
  const box=h('div',{});
  const paint=a=>{
    const s=a.search,rest=s?s.found-s.free-s.refused-s.passed:0;
    const lines=[
      a.state==='limit'?`Бесплатные запросы кончились. Снова заработает в ${time(a.until)}. Пока поиск показывает каналы без проверки по DNI.`:null,
      a.state==='down'?'Последние запросы закончились ошибкой. Поиск попробует другие модели сам, а пока покажет каналы без проверки по DNI.':null,
      a.state==='idle'?'Последний час запросов не было, поэтому неизвестно, жива ли она. Нажмите «Проверить связь».':null,
      a.last_ok?`Последний ответ: ${time(a.last_ok)}, ${a.model}`:'Успешных ответов ещё не было.',
      a.error?'Последняя ошибка: '+a.error:null,
      `Запросов сегодня: ${a.today>=60?'60 или больше':a.today}`+(queued?` · ждут проверки: ${queued}`:''),
      s?`Последний поиск (${time(s.at*1000)}, «${s.channel}»): подошли по подписчикам ${s.found}. `+
        (s.found&&s.free===s.found?'Нейронку не спрашивали: ни у вас, ни у них не указано, что не рекламируют.':
         `Без проверки ${s.free} (не указано, что не рекламируют), пропущено нейронкой ${s.passed}, отсеяно ${s.refused}, ${s.loose?'показано без проверки':'ещё не проверено'} ${rest}.`):null];
    const ask=btn(a.state==='busy'?'Жду ответа…':'Проверить связь','line block',()=>run(async()=>{await api('/admin/ai/probe','POST',{});watch()}));
    ask.disabled=a.state==='busy';
    box.replaceChildren(h('div',{class:'ai-box '+a.state},h('div',{class:'state'},h('i',{}),AI_STATE[a.state]),lines.filter(Boolean).map(x=>h('p',{},x)),ask,
      h('p',{},'Проверка связи тратит один запрос из дневного лимита, при сбоях до трёх.')));
  };
  const watch=async()=>{
    for(let k=0;k<100&&my===S.epoch;k++){
      const st=await api('/admin/ai').catch(()=>null);if(my!==S.epoch)return;
      if(st){paint(st.health);if(st.health.state!=='busy')return}
      await new Promise(r=>setTimeout(r,2500));
    }
  };
  paint(first);if(first.state==='busy')watch();
  return box;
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
    healthBox(st.health,st.queued,my),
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
if(['search','deals','mine','channels'].includes(startTab))S.tab=startTab;
const startEdit=Number(new URLSearchParams(location.search).get('edit'));if(startEdit){S.tab='channels';S.view={name:'edit',id:startEdit}}
if(!tg?.initData){content.append(empty('think','Откройте в Telegram','Для доступа к каналам запустите приложение из меню бота.'))}
else run(load);
