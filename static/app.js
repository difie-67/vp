'use strict';
const tg=window.Telegram?.WebApp;
try{tg?.ready();tg?.expand();tg?.setHeaderColor?.('#0e0f0c');tg?.setBackgroundColor?.('#0e0f0c')}catch{}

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
// the RT post, quoted in place: tap to unfold the original text and picture
function quote(ch){
  const open=h('a',{class:'link',href:ch.rt_url,target:'_blank',rel:'noopener',onclick:ev=>{ev.stopPropagation();if(tg?.openTelegramLink){ev.preventDefault();tg.openTelegramLink(ch.rt_url)}}},'Открыть в Telegram ↗');
  const pic=h('div',{class:'q-pic'});
  const q=h('div',{class:'quote',role:'button',tabindex:0,'aria-expanded':'false'},
    h('div',{class:'q-head'},h('span',{},'РТ-пост'+(ch.rt_media&&ch.rt_media!=='text'?' · '+({photo:'фото',video:'видео',animation:'гиф',document:'файл',audio:'аудио',voice:'голосовое',sticker:'стикер'}[ch.rt_media]||ch.rt_media):'')),raw(I.chev)),
    h('div',{class:'q-text'+(ch.rt_text?'':' soft')},ch.rt_text||'Превью недоступно — откройте пост по ссылке или замените РТ-пост в настройках канала.'),
    pic,h('div',{class:'q-more'},'развернуть'),h('div',{class:'q-foot'},open));
  const toggle=()=>{const on=q.classList.toggle('open');q.setAttribute('aria-expanded',on);
    if(on&&ch.photo&&!pic.dataset.done){pic.dataset.done=1;photoUrl(ch).then(u=>{if(u){pic.style.setProperty('--photo',`url("${u}")`);pic.classList.add('ready')}})}};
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
  let i=0,locked=false;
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
    let sx=0,sy=0,dx=0,active=false,t0=0;
    const yes=card.querySelector('.stamp.yes'),no=card.querySelector('.stamp.no');
    card.addEventListener('pointerdown',ev=>{
      if(locked||ev.target.closest('button,a'))return;
      active=true;sx=ev.clientX;sy=ev.clientY;dx=0;t0=Date.now();card.classList.remove('back','fly');
    });
    card.addEventListener('pointermove',ev=>{
      if(!active)return;dx=ev.clientX-sx;const dy=ev.clientY-sy;
      if(Math.abs(dx)<8&&Math.abs(dy)>14){active=false;return} // vertical scroll wins
      if(Math.abs(dx)>10)card.setPointerCapture?.(ev.pointerId);
      card.style.transform=`translate(${dx}px,${dy*.15}px) rotate(${dx/16}deg)`;
      yes.style.opacity=Math.max(0,Math.min(1,dx/110));no.style.opacity=Math.max(0,Math.min(1,-dx/110));
    });
    const end=ev=>{
      if(!active)return;active=false;
      const fast=Math.abs(dx)/(Date.now()-t0+1)>.6;
      if(Math.abs(dx)>110||(fast&&Math.abs(dx)>50)){const a=byDir(dx>0?'right':'left');if(a)return commit(a)}
      card.classList.add('back');card.style.transform='';yes.style.opacity=no.style.opacity=0;
    };
    card.addEventListener('pointerup',end);card.addEventListener('pointercancel',end);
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
  try{
    const rows=await api(`/channels/${own.id}/candidates`);if(my!==S.epoch)return;
    holder.replaceChildren(deck({
      items:rows,render:c=>businessCard(c,{badge:own.tags.some(t=>c.tags.includes(t))?'общие теги':'подходит по условиям'}),
      labels:{right:'ВП!',left:'Мимо'},
      hint:'тап по РТ-посту — развернуть оригинал',
      actions:[{id:'dislike',dir:'left',label:'Мимо',icon:I.close,cls:'no'},{id:'ban',dir:'left',aux:true,label:'В ЧС',icon:I.ban,cls:'sm',confirm:'Добавить канал в постоянный ЧС?'},{id:'like',dir:'right',label:'Предложить',icon:I.heart,cls:'big'}],
      empty:()=>empty('cheer','Пока всё','Новые каналы и доступные повторные ВП появятся здесь.',btn('Обновить','line',()=>run(load))),
      onPick:(c,action)=>enqueue(async()=>{await api(`/channels/${own.id}/swipe`,'POST',{target:c.id,action});if(action==='like')toast('Заявка отправлена')}),
    }));
  }catch(err){if(my===S.epoch){holder.replaceChildren();showError(err.message)}}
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
