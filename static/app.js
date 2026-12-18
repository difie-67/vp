'use strict';
const tg=window.Telegram?.WebApp;
tg?.ready();tg?.expand();
const content=document.querySelector('#content'),error=document.querySelector('#error');
let tab='search',channels=[],deals=[],selected=null,current=null,busy=false,epoch=0;
const e=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const add=(parent,...nodes)=>{parent.append(...nodes);return parent};
const btn=(text,cls,fn)=>{const n=e('button',cls,text);n.type='button';n.onclick=fn;return n};
const fmt=n=>Number(n).toLocaleString('ru-RU');
const showError=msg=>{error.hidden=!msg;error.textContent=msg||''};
const time=x=>x?new Date(x).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'}):'—';
async function api(path,method='GET',body){
  const res=await fetch('/api'+path,{method,headers:{'X-Telegram-Init-Data':tg?.initData||'','Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
  const data=await res.json();if(!res.ok)throw Error(data.error||'Ошибка сервера');return data;
}
async function run(fn){
 if(busy)return;busy=true;showError('');
 try{await fn()}catch(err){showError(err.message)}finally{busy=false}
}
function heading(title,sub){content.append(e('h1','',title),e('p','muted',sub))}
function empty(title,sub,action){const n=e('div','card empty');add(n,e('div','avatar','↔'),e('h2','',title),e('p','muted',sub));if(action)n.append(action);content.append(n)}
function addChannel(){if(tg?.initData){tg.close()}else showError('Откройте Mini App через Telegram-бота.')}
function addButton(){return btn('+ Добавить канал','primary full',addChannel)}
function chips(items,cls=''){const n=e('div');for(const x of items)n.append(e('span','chip '+cls,x));if(!items.length)n.append(e('span','muted','Нет'));return n}
function stat(label,value){return add(e('div','stat'),e('b','',value),e('small','',label))}
function stats(c){return add(e('div','stats'),stat('Подписчики',fmt(c.subs_count)),stat('Порог',fmt(c.min_subs)),stat('ВП',c.vp_duration_hours+' ч'))}
function badge(t){return e('span','pill',t)}
function navigate(t){tab=t;document.querySelectorAll('nav button').forEach(n=>n.classList.toggle('selected',n.dataset.tab===t));render()}
document.querySelectorAll('nav button').forEach(n=>n.onclick=()=>navigate(n.dataset.tab));
document.querySelector('#refresh').onclick=()=>run(load);
async function load(){
 channels=await api('/channels');deals=await api('/deals');
 if(!channels.some(c=>c.id===selected))selected=channels[0]?.id??null;
 const count=deals.filter(d=>d.incoming&&d.status==='pending').length;
 const counter=document.querySelector('#count');counter.hidden=!count;counter.textContent=count;
 await render();
}
async function render(){
 const version=++epoch;content.replaceChildren();showError('');
 if(tab==='channels'){renderChannels();return}
 if(tab==='deals'){renderDeals();return}
 heading('Найти партнёра','Взаимный пиар с подходящими конфешенами.');
 if(!channels.length){empty('Добавьте свой канал','Закройте Mini App и нажмите «Добавить канал» в чате с ботом.',addButton());return}
 const select=e('select');select.setAttribute('aria-label','Ваш канал');
 for(const c of channels){const o=e('option','',c.title);o.value=c.id;o.selected=c.id===selected;select.append(o)}
 select.onchange=()=>{selected=Number(select.value);render()};add(content,e('label','','Ищу ВП для'),select);
 const own=channels.find(c=>c.id===selected);if(!own?.is_active){empty('Поиск на паузе','Включите канал в настройках.',btn('Мои каналы','primary',()=>navigate('channels')));return}
 const holder=e('div','spaced');content.append(holder);holder.append(e('p','muted','Подбираем каналы…'));
 try{
   const rows=await api('/channels/'+selected+'/candidates');if(version!==epoch)return;
   holder.replaceChildren();current=rows[0]||null;
   if(!current){holder.append(add(e('div','card empty'),e('h2','','Пока нет кандидатов'),e('p','muted','Новые каналы и доступные повторные ВП появятся здесь.')));return}
   const c=current,card=e('article','card swipe-card'),hero=e('div','hero');
   add(hero,badge('Подходит по условиям'),e('div','avatar',c.title.slice(0,2).toUpperCase()),e('h2','',c.title));card.append(hero);
   if(c.username){const a=e('a','','@'+c.username);a.href='https://t.me/'+c.username;a.onclick=ev=>{if(tg?.initData){ev.preventDefault();tg.openTelegramLink(a.href)}};card.append(a)}
   add(card,stats(c),e('div','section-label','Тематика'),chips(c.tags),e('div','section-label','DNI'),chips(c.dni_words,'bad'));
   const actions=e('div','actions');
   for(const [icon,label,cls,action] of [['×','Пропустить','outline','dislike'],['♡','Предложить','primary','like'],['⊘','В ЧС','danger outline','ban']]){
     const b=btn('',cls,()=>perform(c,action));add(b,e('b','',icon),e('span','',label));actions.append(b);
   }
   card.append(actions);holder.append(card);
   let start=null;card.addEventListener('pointerdown',ev=>{if(!ev.target.closest('button,a'))start=[ev.clientX,ev.clientY]});
   card.addEventListener('pointerup',ev=>{if(!start)return;const dx=ev.clientX-start[0],dy=ev.clientY-start[1];start=null;if(Math.abs(dx)>95&&Math.abs(dx)>Math.abs(dy)*1.5)perform(c,dx>0?'like':'dislike')});
 }catch(err){if(version===epoch){holder.replaceChildren();showError(err.message)}}
}
function perform(c,action){if(action==='ban'&&!window.confirm('Добавить канал в постоянный ЧС?'))return;
 const cid=selected;run(async()=>{await api('/channels/'+cid+'/swipe','POST',{target:c.id,action});tg?.HapticFeedback?.impactOccurred('light');await load()})}
function renderChannels(){
 heading('Мои каналы','Управляйте визитками и условиями ВП.');
 const list=e('div','stack');content.append(list);
 for(const c of channels){
  const card=e('div','card');add(card,add(e('div','headerrow'),e('h2','',c.title),badge(c.is_active?'Активен':'На паузе')),stats(c),chips(c.tags),btn('Настроить визитку','outline full spaced',()=>edit(c)));list.append(card);
 }
 list.append(addButton(),e('p','muted','Регистрация и замена РТ-поста — в чате с ботом: «Добавить канал».'));
}
function edit(c){
 content.replaceChildren();heading('Настройки',c.title);
 const form=e('form','card stack');content.append(form);const fields={};
 function field(key,label,value,type='text'){const wrap=e('div'),id='field-'+key,n=e('input');n.id=id;n.type=type;n.value=value;n.required=key!=='dni';if(type==='number'){n.min=key==='interval'?1:0;n.max=key==='interval'?1440:100000000;n.step=1}const l=e('label','',label);l.htmlFor=id;add(wrap,l,n);form.append(wrap);fields[key]=n;}
 field('tags','Теги через запятую',c.tags.join(', '));field('dni','DNI через запятую',c.dni_words.join(', '));field('min_subs','Минимум ПДП',c.min_subs,'number');
 const duration=e('select');for(const hours of [12,24]){const opt=e('option','',hours+' часов');opt.value=hours;opt.selected=hours===c.vp_duration_hours;duration.append(opt)}
 duration.id='duration';const dl=e('label','','Длительность размещения');dl.htmlFor='duration';form.append(dl,duration);
 field('interval','Интервал публикаций (мин)',c.post_interval_minutes,'number');
 const active=e('input');active.type='checkbox';active.checked=c.is_active;active.id='active';const label=e('label','row','Участвовать в поиске');label.htmlFor='active';label.prepend(active);form.append(label);
 const save=e('button','primary full','Сохранить');save.type='submit';form.append(save,btn('Назад','outline full',()=>navigate('channels')));
 form.onsubmit=ev=>{ev.preventDefault();run(async()=>{await api('/channels/'+c.id,'PUT',{tags:fields.tags.value,dni:fields.dni.value,min_subs:Number(fields.min_subs.value),interval:Number(fields.interval.value),duration:Number(duration.value),active:active.checked});await load()})}
}
const status={pending:'Ожидает ответа',approved:'В очереди / активен',completed:'Завершён',cancelled:'Отменён',waiting_publish:'Ожидает публикации',publishing:'Публикуется',published:'Опубликован',deleted:'Удалён',failed:'Ошибка'};
function renderDeals(){
 heading('Заявки','Входящие предложения и история ВП.');
 if(!deals.length){empty('Нет заявок','Предложите ВП подходящему каналу.',btn('Найти партнёра','primary',()=>navigate('search')));return}
 const list=e('div','stack');content.append(list);
 for(const d of [...deals].sort((a,b)=>Number(b.incoming&&b.status==='pending')-Number(a.incoming&&a.status==='pending'))){
  const n=e('article','card');add(n,badge(status[d.status]||d.status),e('h2','spaced',d.a_title+' ↔ '+d.b_title),e('p','muted',(d.incoming?'Входящая':'Исходящая')+' · '+time(d.created_at)),e('div','detail',d.a_title+': '+d.a_duration+' ч · '+d.b_title+': '+d.b_duration+' ч'));
  if(d.incoming&&d.status==='pending'){
   add(n,e('div','section-label','ПДП партнёра: '+fmt(d.a_subs)),chips(d.a_tags),e('div','section-label','DNI'),chips(d.a_dni,'bad'));
   const actions=e('div','row spaced');for(const [text,cls,accept] of [['Отклонить','outline',false],['Принять','primary',true]])actions.append(btn(text,cls,()=>run(async()=>{await api('/deals/'+d.id+'/decision','POST',{accept});await load()})));n.append(actions);
  }
  for(const p of d.posts){const item=e('div','post');add(item,e('b','',p.title+' · '+(status[p.status]||p.status)),e('div','muted','Публикация: '+time(p.published_at||p.scheduled_publish_at)),e('div','muted','Удаление: '+time(p.scheduled_delete_at)));n.append(item)}
  list.append(n);
 }
}
if(!tg?.initData){content.replaceChildren();heading('ВП / Match','Telegram Mini App');empty('Откройте в Telegram','Для доступа к вашим каналам запустите приложение из меню бота.')}else run(load);
