import asyncio
import time
from aiogram import Router,F,Bot,Dispatcher
from aiogram.filters import Command,CommandStart,StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State,StatesGroup
from aiogram.types import Message,CallbackQuery,ChatMemberUpdated,MessageOriginChannel,ReplyKeyboardMarkup,KeyboardButton,LinkPreviewOptions
from aiogram.exceptions import TelegramAPIError
from database import Database,DomainError,NOTIFY
from matching import parse_words
from schedule import when_text
from telegram_service import notify,notify_post_edited,drop_channel,ban_user,cancel_and_tell,card,keyboard,inspect_channel,send_request,send_decision,extract_promo,fetch_promo,parse_post_link,POST_LINK,link_button,app_button,post_url,chan,ADD_CHANNEL,pick_channel_button,add_bot_link
from config import Config
from middleware import Guard
from texts import BOT,Rich,TextEdit,check,fill,linked,from_message,render,say,send

router=Router()
router.message.filter(F.chat.type=='private')
router.callback_query.filter(F.message.chat.type=='private')
router.message.outer_middleware(Guard())
router.callback_query.outer_middleware(Guard())
router.my_chat_member.outer_middleware(Guard())

async def ack(q,text=None,**kw):
    """Telegram forgets a press after some seconds. The action is already saved by then, so the partner's
    notification that follows must not be lost because of it."""
    try: await q.answer(text,**kw)
    except TelegramAPIError: pass

async def set_keys(q,reply_markup):
    try: await q.message.edit_reply_markup(reply_markup=reply_markup)
    except (TelegramAPIError,AttributeError): pass      # pressed twice, or the message is too old to be changed

class Registration(StatesGroup):
    channel=State()
    promo=State()
    dni=State()

def menu():
    # the Mini App has its own permanent button left of the input field (main.py sets it)
    return ReplyKeyboardMarkup(keyboard=[
      [pick_channel_button(),KeyboardButton(text='🔍 Искать ВП')],
      [KeyboardButton(text='Мои каналы'),KeyboardButton(text='Заявки')]],resize_keyboard=True)

@router.message(CommandStart())
async def start(m:Message,state:FSMContext,db:Database):
    await state.clear()
    await say(m,db,'b_start.back' if await db.channels(m.from_user.id) else 'b_start.hello',menu())

async def admin_on(db,config,user):
    return user in config.admin_ids and await db.admin_mode(user)

@router.message(Command('admin'))
async def admin(m:Message,db:Database,config:Config):
    if m.from_user.id not in config.admin_ids:
        return await m.answer('Команда недоступна.')
    enabled=not await db.admin_mode(m.from_user.id)
    await db.set_admin_mode(m.from_user.id,enabled)
    await m.answer('Админ-режим включён: в поиске и заявках видны и ваши собственные каналы — удобно, чтобы проверить матчинг одним аккаунтом.'
                   if enabled else 'Админ-режим выключен: каналы одного владельца снова не матчатся.')

@router.message(Command('cancel'))
async def cancel(m:Message,state:FSMContext,db:Database):
    await state.clear()
    await say(m,db,'b_start.cancelled',menu())

MENU={ADD_CHANNEL,'Добавить канал','🔍 Искать ВП','Мои каналы','Заявки'}

@router.message(TextEdit.wait,~F.text.in_(MENU),~F.text.startswith('/'))
async def new_text(m:Message,state:FSMContext,db:Database,config:Config):
    """An admin pressed «Изменить в чате» in the panel: this message becomes the bot's wording, premium emoji included."""
    if m.from_user.id not in config.admin_ids: return await state.clear()
    if not m.text: return await m.answer('Нужно обычное текстовое сообщение. /cancel — отмена.')
    data=await state.get_data();key=data['key'];original=BOT['texts'][key]
    if time.time()-data['at']>1800:      # forgotten: a chance message must not become a public text
        await state.clear()
        return await m.answer('Правка текста закрыта: прошло больше получаса. Нажмите «Изменить в чате» в админ-панели ещё раз.')
    try: value=check(original,from_message(m))
    except DomainError as e: return await m.answer(f'{e}\nПришлите текст ещё раз или нажмите /cancel.')
    await db.set_ui_text(m.from_user.id,key,value,getattr(value,'entities',None))
    await state.clear()
    if value is None: return await m.answer('Это исходный текст, он и остаётся.')
    await m.answer('Сохранил. Так его увидят люди, в скобках будут данные ↓')
    shown=await send(m.answer,text=value,link_preview_options=LinkPreviewOptions(is_disabled=True))
    emoji=lambda ents:sum(e.type=='custom_emoji' for e in ents or [])
    if emoji(m.entities)>emoji(shown.entities):
        await m.answer('Telegram заменил премиум-эмодзи обычными. Боту их можно отправлять, только если Telegram Premium есть у владельца бота (того, кто создал его в BotFather). Как только Premium появится, эмодзи заработают сами.')

async def leave(state):
    """A menu key ends the registration, but not an admin's unfinished edit of a text."""
    if (await state.get_state() or '').startswith('Registration'): await state.clear()

# ---------- connecting a channel: choose it from Telegram's own list -> show the RT post -> say what you do not advertise ----------
RECENT={}   # (person, channel) -> when it was picked: choosing from the list and "bot became an admin" come together

def bot_link(bot_name):
    return keyboard([link_button('➕ Выбрать канал',add_bot_link(bot_name))])

async def explain(m,db,bot,key,**values):
    """Something is missing in the channel: say what, with the button that fixes it."""
    await say(m,db,key,bot_link((await bot.me()).username),**values)

async def pick_channel(bot,db,state,user,chat_id,quiet=False):
    """The channel is known, ask for its RT post. quiet = nobody asked us in the chat, so do not complain."""
    key=(user,chat_id)
    if quiet: await asyncio.sleep(3)     # chosen from the list? then that message is on its way and answers better
    now=time.time()
    for k in [k for k,t in RECENT.items() if now-t>15]: del RECENT[k]
    if key in RECENT: return
    RECENT[key]=now
    tell=lambda key,markup=None,**v:tell_plain(bot,db,user,key,markup,**v)
    try:
        for wait in (1,2,None):          # the rights may arrive a moment after the choice
            try: chat,count=await inspect_channel(bot,chat_id,user);break
            except (TelegramAPIError,DomainError):
                if wait is None: raise
                await asyncio.sleep(wait)
        old=await db.pool.fetchrow('SELECT * FROM channels WHERE tg_channel_id=$1 AND deleted_at IS NULL',chat.id)
        if old and old['owner_id']!=user: raise DomainError('Канал уже зарегистрирован другим администратором.')
    except (TelegramAPIError,DomainError) as e:
        RECENT.pop(key,None)
        if quiet: return
        link=bot_link((await bot.me()).username)
        return await (notify(bot,user,str(e),link) if isinstance(e,DomainError) else tell('b_reg.failed',link))
    if old and quiet: RECENT.pop(key,None);return             # an old channel got its rights back
    await state.set_state(Registration.promo)
    await state.set_data({'chat_id':chat.id,'title':chat.title,'username':chat.username,'known':old and old['id']})
    await tell('b_reg.known' if old else 'b_reg.promo',channel=chan({'title':chat.title,'username':chat.username}),subs=count)

async def tell_plain(bot,db,user,key,markup=None,**values):
    await notify(bot,user,await render(db,key,**values),markup)

@router.message(Command('add'))
@router.message(F.text.in_({ADD_CHANNEL,'Добавить канал'}))
async def add(m:Message,state:FSMContext,db:Database):
    await state.clear()
    await state.set_state(Registration.channel)
    await say(m,db,'b_reg.add',menu())

@router.message(F.chat_shared)
async def channel_shared(m:Message,state:FSMContext,bot:Bot,db:Database):
    await pick_channel(bot,db,state,m.from_user.id,m.chat_shared.chat_id)

@router.my_chat_member(F.chat.type=='channel')
async def bot_promoted(q:ChatMemberUpdated,bot:Bot,db:Database,dispatcher:Dispatcher):
    """Somebody made the bot an administrator by hand or through a link: go on in their private chat."""
    can=lambda x:x.status=='administrator' and x.can_post_messages and x.can_delete_messages
    if can(q.new_chat_member) and not can(q.old_chat_member):
        user=q.from_user.id
        await pick_channel(bot,db,dispatcher.fsm.get_context(bot=bot,chat_id=user,user_id=user),user,q.chat.id,quiet=True)

NOT_MENU=(~F.text.in_(MENU),~F.text.startswith('/'))      # the menu keeps working in the middle of the dialogue

def post_link_in(m):
    text=(m.text or '').strip()
    return text if POST_LINK.match(text) else None

@router.message(StateFilter(Registration.channel,Registration.promo),*NOT_MENU)
@router.message(StateFilter(None),F.forward_origin.type=='channel')      # a post forwarded out of the blue is a start too
async def promo(m:Message,state:FSMContext,bot:Bot,db:Database):
    user,origin,link=m.from_user.id,m.forward_origin,post_link_in(m)
    chosen=(await state.get_data()).get('chat_id')
    if not isinstance(origin,MessageOriginChannel) and not link:
        return await say(m,db,'b_reg.promo_bad' if chosen else 'b_reg.not_forward',None if chosen else menu())
    try:
        if link:
            ref,mid=parse_post_link(link)
            preview=None
        else:
            ref,mid=origin.chat.id,origin.message_id
            preview=extract_promo(m)
        chat,count=await inspect_channel(bot,ref,user)
        old=await db.pool.fetchrow('SELECT * FROM channels WHERE tg_channel_id=$1 AND deleted_at IS NULL',chat.id)
        if old and old['owner_id']!=user: raise DomainError('Канал уже зарегистрирован другим администратором.')
        if link: preview=await fetch_promo(bot,user,chat.id,mid)
    except DomainError as e:
        if chosen and origin and origin.chat.id!=chosen: return await say(m,db,'b_reg.other')
        return await m.answer(str(e),reply_markup=bot_link((await bot.me()).username) if 'права' in str(e) else None)
    except TelegramAPIError:
        if chosen and not link and origin.chat.id!=chosen: return await say(m,db,'b_reg.other')
        return await explain(m,db,bot,'b_reg.failed')
    if old:             # already here: only the post is replaced, the conditions stay
        await state.clear()
        return await say(m,db,'b_reg.replace',keyboard([('✅ Заменить РТ-пост',f"repromo:{old['id']}:{mid}")]),channel=chan(old))
    await state.set_state(Registration.dni)
    await state.set_data({'chat_id':chat.id,'mid':mid,'promo':preview})
    await say(m,db,'b_reg.dni',keyboard([('Рекламируем всё','dni:none')]),channel=chan({'title':chat.title,'username':chat.username}),subs=count)

@router.callback_query(F.data.regexp(r'^repromo:\d+:\d+$'))
async def replace_promo(q:CallbackQuery,bot:Bot,db:Database):
    _,cid,mid=q.data.split(':')
    try:
        ch=await db.owned(q.from_user.id,int(cid))
        await db.set_promo(q.from_user.id,ch['id'],int(mid),await fetch_promo(bot,q.from_user.id,ch['tg_channel_id'],int(mid)))
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    except TelegramAPIError: return await ack(q,'Не удалось прочитать пост. Проверьте права бота.',show_alert=True)
    await ack(q,'РТ-пост заменён')
    await set_keys(q,reply_markup=None)
    fresh=await db.owned(q.from_user.id,ch['id'])
    if fresh['promo_changed_at']!=ch['promo_changed_at']: await notify_post_edited(bot,db,fresh)

@router.message(Registration.dni,*NOT_MENU)
async def dni(m:Message,state:FSMContext,bot:Bot,db:Database,config:Config):
    if not m.text: return await say(m,db,'b_reg.dni_empty')
    words=[] if m.text.strip(' .!').casefold()=='нет' else parse_words(m.text)
    if any(len(x)>80 for x in words): return await say(m,db,'b_reg.dni_long')
    await finish(m,m.from_user.id,state,bot,db,config,words)

@router.callback_query(Registration.dni,F.data=='dni:none')
async def dni_none(q:CallbackQuery,state:FSMContext,bot:Bot,db:Database,config:Config):
    await ack(q)
    await set_keys(q,reply_markup=None)
    await finish(q.message,q.from_user.id,state,bot,db,config,[])

async def finish(m,user,state,bot,db,config,words):
    """Everything else has a sensible start value and is changed in the settings of the card."""
    d=await state.get_data()
    try:
        chat,count=await inspect_channel(bot,d['chat_id'],user)
        cid=await db.register(user,chat.id,chat.title,chat.username,count,[],words,0,24,d['mid'],promo=d['promo'])
    except (TelegramAPIError,DomainError) as e:
        return await (m.answer(str(e)) if isinstance(e,DomainError) else say(m,db,'b_reg.rights'))
    await state.clear()
    await say(m,db,'b_reg.done',keyboard([('🔍 Искать ВП',f'search:{cid}')],[app_button('⚙️ Изменить условия',f'{config.public_url}/?edit={cid}')]),
              channel=chan({'title':chat.title,'username':chat.username}),dni=', '.join(words) or 'нет ограничений')

@router.message(F.text=='🔍 Искать ВП')
async def find(m:Message,state:FSMContext,db:Database,config:Config,moderator=None):
    await leave(state)
    rows=await db.channels(m.from_user.id)
    if not rows: return await say(m,db,'b_find.no_channels',menu())
    if len(rows)>1: return await say(m,db,'b_find.which',keyboard(*[[(ch['title'][:60],f"search:{ch['id']}")] for ch in rows[:50]]))
    await show_candidate(m,m.from_user.id,rows[0]['id'],db,await admin_on(db,config,m.from_user.id),moderator)

@router.message(F.text=='Мои каналы')
async def my_channels(m:Message,state:FSMContext,db:Database,config:Config):
    await leave(state)
    rows=await db.channels(m.from_user.id)
    if not rows: return await say(m,db,'b_find.no_channels',menu())
    for ch in rows:
        status=await render(db,'b_card.active' if ch['is_active'] else 'b_card.paused')
        await send(m.answer,text=fill(Rich('{card}\n{state}'),card=await card(db,ch),state=status),
            reply_markup=keyboard([('🔍 Искать ВП',f"search:{ch['id']}")],
                [link_button('Открыть РТ-пост',post_url(ch)),app_button('⚙️ Настроить',f"{config.public_url}/?edit={ch['id']}")]),
            link_preview_options=LinkPreviewOptions(is_disabled=True))

async def show_candidate(m,user,cid,db,admin=False,ai=None):
    try: rows=await db.candidates(user,cid,admin)
    except DomainError as e: return await m.answer(str(e))
    checking,unchecked=0,()
    if ai and rows:
        found=await ai.select(await db.owned(user,cid),rows)
        rows,checking,unchecked=found['ready'],found['checking'],found['unchecked']
    if not rows and checking: return await say(m,db,'b_find.checking',n=checking)
    if not rows: return await say(m,db,'b_find.empty')
    b=rows[0]
    text=await card(db,b)
    if b['id'] in unchecked: text=fill(Rich('{note}\n\n{card}'),note=await render(db,'b_find.unchecked'),card=text)
    markup=keyboard(
        [('❤️ Предложить ВП',f"swipe:{cid}:{b['id']}:like")],
        [('👎 Пропустить',f"swipe:{cid}:{b['id']}:dislike"),('🚫 В ЧС',f"swipe:{cid}:{b['id']}:ban")],
        [link_button('Открыть РТ-пост',post_url(b))])
    if b['promo_photo_id']:
        # визитка с картинкой РТ-поста
        return await send(m.answer_photo,b['promo_photo_id'],text=text,caption=True,reply_markup=markup)
    await send(m.answer,text=text,reply_markup=markup,link_preview_options=LinkPreviewOptions(is_disabled=True))

@router.callback_query(F.data.regexp(r'^search:\d+$'))
async def search(q:CallbackQuery,db:Database,config:Config,moderator=None):
    try: await show_candidate(q.message,q.from_user.id,int(q.data.split(':')[1]),db,await admin_on(db,config,q.from_user.id),moderator)
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q)

@router.callback_query(F.data.regexp(r'^swipe:\d+:\d+:(like|dislike|ban)$'))
async def swipe(q:CallbackQuery,db:Database,bot:Bot,config:Config,moderator=None):
    _,cid,target,action=q.data.split(':')
    admin=await admin_on(db,config,q.from_user.id)
    try:
        if moderator and action=='like': await moderator.guard(await db.owned(q.from_user.id,int(cid)),int(target))
        result=await db.swipe(q.from_user.id,int(cid),int(target),action,admin)
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q,'Заявка отправлена' if result else 'Сохранено')
    await set_keys(q,reply_markup=None)
    await send_request(bot,db,result,config.public_url+'/?tab=deals')
    await show_candidate(q.message,q.from_user.id,int(cid),db,admin,moderator)

def partner_ch(d):
    return dict(username=d['a_username'],tg_channel_id=d['a_tg'],promo_post_message_id=d['a_promo_mid'])

@router.message(F.text=='Заявки')
async def inbox(m:Message,state:FSMContext,db:Database,config:Config):
    await leave(state)
    rows=[d for d in await db.deals(m.from_user.id) if d['status'] in ('pending','approved')]      # finished ones: Mini App, «Мои ВП»
    if not rows: return await say(m,db,'b_find.no_requests')
    for d in rows[:20]:
        buttons=[]
        if d['status']=='pending' and d['b_owner']==m.from_user.id:
            buttons.append([('✅ Принять',f"decision:{d['id']}:yes")]+([('⏰ Отложить',f"later:{d['id']}")] if d['b_accept_mode']=='asap' else [])+[('❌ Отклонить',f"decision:{d['id']}:no")])
        if d['cancellable']:
            buttons.append([('↩️ Отозвать заявку' if d['status']=='pending' else '🚫 Отменить ВП',f"cancel:{d['id']}")])
        buttons.append([link_button('Открыть РТ-пост',post_url(partner_ch(d)))])
        buttons.append([app_button('Открыть в приложении',config.public_url+'/?tab=deals')])
        text=await render(db,'b_card.deal',id=d['id'],sender=chan(d,'a_title','a_username'),receiver=chan(d,'b_title','b_username'),status=await render(db,'b_card.st_'+d['status']),
                          sender_hours=d['a_duration'],receiver_hours=d['b_duration'],link=linked('открыть',post_url(partner_ch(d))))
        await send(m.answer,text=text,reply_markup=keyboard(*buttons),
          link_preview_options=LinkPreviewOptions(is_disabled=True))

@router.callback_query(F.data.regexp(r'^decision:\d+:(yes|no)$'))
async def decision(q:CallbackQuery,db:Database,bot:Bot,config:Config):
    _,did,action=q.data.split(':')
    try: a,b,accepted,auto,times=await db.decide(q.from_user.id,int(did),action=='yes',await admin_on(db,config,q.from_user.id))
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q,f"ВП принят — пост выйдет: {when_text(times[b['id']],b['tz'])}" if accepted and not auto else ('ВП принят' if accepted else 'Отклонено'),show_alert=accepted and not auto)
    await set_keys(q,reply_markup=None)
    await send_decision(bot,db,int(did),a,b,accepted,auto,times)

POSTPONE={'tonight':('Сегодня 20:00',0,20),'tomorrow':('Завтра 12:00',1,12),'later':('Через 3 дня 12:00',3,12)}

@router.callback_query(F.data.regexp(r'^later:\d+$'))
async def later_menu(q:CallbackQuery):
    did=q.data.split(':')[1]
    await ack(q)
    await set_keys(q,reply_markup=keyboard(*[[(label,f"postpone:{did}:{key}")] for key,(label,_,_) in POSTPONE.items()],[('← Назад',f"back:{did}")]))

@router.callback_query(F.data.regexp(r'^back:\d+$'))
async def back(q:CallbackQuery):
    did=q.data.split(':')[1]
    await ack(q)
    await set_keys(q,reply_markup=keyboard([('✅ Принять',f"decision:{did}:yes"),('⏰ Отложить',f"later:{did}"),('❌ Отклонить',f"decision:{did}:no")]))

@router.callback_query(F.data.regexp(r'^postpone:\d+:(tonight|tomorrow|later)$'))
async def postpone(q:CallbackQuery,db:Database,bot:Bot,config:Config):
    from datetime import datetime,timedelta,time
    from zoneinfo import ZoneInfo
    _,did,key=q.data.split(':')
    deal=await db.pool.fetchrow('SELECT c.tz FROM vp_deals d JOIN channels c ON c.id=d.channel_b_id WHERE d.id=$1',int(did))
    if not deal: return await ack(q,'Заявка не найдена.',show_alert=True)
    _,days,hour=POSTPONE[key]
    zone=ZoneInfo(deal['tz'])
    at=datetime.combine(datetime.now(zone).date()+timedelta(days=days),time(hour),tzinfo=zone)
    try: a,b,accepted,auto,times=await db.decide(q.from_user.id,int(did),True,await admin_on(db,config,q.from_user.id),at)
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q,'ВП принят и отложен',show_alert=False)
    await set_keys(q,reply_markup=None)
    await send_decision(bot,db,int(did),a,b,True,auto,times,postponed=True)


# ---------- edited RT posts ----------
@router.edited_channel_post()
async def rt_post_edited(m:Message,bot:Bot,db:Database):
    ch=await db.pool.fetchrow('''SELECT * FROM channels WHERE tg_channel_id=$1 AND promo_post_message_id=$2
        AND deleted_at IS NULL''',m.chat.id,m.message_id)
    if not ch:
        return
    try:
        promo=extract_promo(m)
    except DomainError:
        return
    await db.store_promo(ch['id'],ch['promo_post_message_id'],promo)
    await notify_post_edited(bot,db,await db.pool.fetchrow('SELECT * FROM channels WHERE id=$1',ch['id']))

@router.callback_query(F.data=='edits:off')
async def edits_off(q:CallbackQuery,db:Database):
    await db.set_notify_edits(q.from_user.id,False)
    await ack(q,'Уведомления отключены. Включить снова: /notify или в приложении, Каналы → Уведомления.',show_alert=True)

@router.message(Command('edits'))
async def edits_toggle(m:Message,db:Database):
    on=not await db.notify_edits(m.from_user.id)
    await db.set_notify_edits(m.from_user.id,on)
    await say(m,db,'b_set.edits_on' if on else 'b_set.edits_off')

@router.callback_query(F.data.regexp(r'^cancel:\d+$'))
async def cancel_deal(q:CallbackQuery,db:Database,bot:Bot):
    try: was=await cancel_and_tell(bot,db,q.from_user.id,int(q.data.split(':')[1]))
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q,'Заявка отозвана' if was=='pending' else 'ВП отменён',show_alert=True)
    await set_keys(q,reply_markup=None)

@router.callback_query(F.data.regexp(r'^takedown:\d+$'))
async def takedown(q:CallbackQuery,db:Database):
    try: await db.release_post(q.from_user.id,int(q.data.split(':')[1]))
    except DomainError as e: return await ack(q,str(e),show_alert=True)
    await ack(q,'Пост партнёра снимется в течение пары минут.',show_alert=True)
    await set_keys(q,reply_markup=None)

# ---------- which notifications to receive ----------
NOTIFY_NAMES={'requests':'Новые заявки','decisions':'Ответы на мои заявки','posts':'Публикации и завершение ВП','cancels':'Отмены ВП',
              'problems':'Ошибки и снятые раньше срока посты','autopilot':'Отчёты автопилота','edits':'Изменения РТ-постов партнёров'}

async def notify_keyboard(db,user):
    on=await db.notify_prefs(user)
    return keyboard(*[[(('✅ ' if on[k] else '🔕 ')+NOTIFY_NAMES[k],f"notify:{k}")] for k in NOTIFY])

@router.message(Command('notify'))
async def notify_menu(m:Message,db:Database):
    await say(m,db,'b_set.notify',await notify_keyboard(db,m.from_user.id))

@router.callback_query(F.data.regexp(r'^notify:[a-z]+$'))
async def notify_toggle(q:CallbackQuery,db:Database):
    kind=q.data.split(':')[1]
    if kind not in NOTIFY: return await ack(q,'Недоступно.',show_alert=True)
    on=not (await db.notify_prefs(q.from_user.id))[kind]
    await db.set_notify(q.from_user.id,kind,on)
    await ack(q,'Включено' if on else 'Выключено')
    await set_keys(q,reply_markup=await notify_keyboard(db,q.from_user.id))

# ---------- admins: one-tap actions under a report ----------
@router.callback_query(F.data.regexp(r'^adm:(del|ban):\d+$'))
async def admin_action(q:CallbackQuery,db:Database,bot:Bot,config:Config):
    if q.from_user.id not in config.admin_ids:
        return await ack(q,'Недоступно.',show_alert=True)
    _,kind,ident=q.data.split(':');ident=int(ident)
    if kind=='ban':
        if ident in config.admin_ids: return await ack(q,'Администратора заблокировать нельзя.',show_alert=True)
        await ban_user(bot,db,q.from_user.id,ident)
        await ack(q,f'Пользователь {ident} заблокирован, его визитки удалены.',show_alert=True)
    else:
        ch=await db.pool.fetchrow('SELECT * FROM channels WHERE id=$1 AND deleted_at IS NULL',ident)
        if not ch: return await ack(q,'Визитка уже удалена.',show_alert=True)
        await drop_channel(bot,db,ident)
        await notify(bot,ch['owner_id'],await render(db,'b_req.admin_removed',channel=chan(ch)))
        await ack(q,'Визитка удалена.',show_alert=True)
