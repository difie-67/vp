import time
from aiogram import Router,F,Bot
from aiogram.filters import Command,CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State,StatesGroup
from aiogram.types import Message,CallbackQuery,MessageOriginChannel,ReplyKeyboardMarkup,KeyboardButton,WebAppInfo,LinkPreviewOptions
from aiogram.exceptions import TelegramAPIError
from database import Database,DomainError,NOTIFY
from matching import parse_words
from schedule import when_text
from telegram_service import notify,notify_post_edited,drop_channel,ban_user,cancel_and_tell,card,keyboard,inspect_channel,send_request,send_decision,extract_promo,link_button,app_button,post_url
from config import Config
from middleware import Guard
from texts import BOT,Rich,TextEdit,check,fill,from_message,render,say,send

router=Router()
router.message.filter(F.chat.type=='private')
router.callback_query.filter(F.message.chat.type=='private')
router.message.outer_middleware(Guard())
router.callback_query.outer_middleware(Guard())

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
    dni=State()
    minimum=State()
    duration=State()
    promo=State()

def menu(config):
    return ReplyKeyboardMarkup(keyboard=[
      [KeyboardButton(text='Открыть ВП',web_app=WebAppInfo(url=config.public_url))],
      [KeyboardButton(text='Добавить канал'),KeyboardButton(text='🔍 Искать ВП')],
      [KeyboardButton(text='Мои каналы'),KeyboardButton(text='Заявки')]],resize_keyboard=True)

@router.message(CommandStart())
async def start(m:Message,state:FSMContext,db:Database,config:Config):
    await state.clear()
    await say(m,db,'b_start.hello',menu(config))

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
async def cancel(m:Message,state:FSMContext,db:Database,config:Config):
    await state.clear()
    await say(m,db,'b_start.cancelled',menu(config))

MENU={'Добавить канал','🔍 Искать ВП','Мои каналы','Заявки'}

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

@router.message(Command('add'))
@router.message(F.text=='Добавить канал')
async def add(m:Message,state:FSMContext,db:Database):
    await state.clear()
    await state.set_state(Registration.channel)
    await say(m,db,'b_reg.add')

@router.message(Registration.channel)
async def channel(m:Message,state:FSMContext,bot:Bot,db:Database):
    origin=m.forward_origin
    if not isinstance(origin,MessageOriginChannel):
        return await say(m,db,'b_reg.not_forward')
    try:
        chat,count=await inspect_channel(bot,origin.chat.id,m.from_user.id)
        existing=await db.pool.fetchrow('SELECT owner_id FROM channels WHERE tg_channel_id=$1 AND deleted_at IS NULL',chat.id)
        if existing and existing['owner_id']!=m.from_user.id:
            raise DomainError('Канал уже зарегистрирован другим администратором.')
    except (TelegramAPIError,DomainError) as e:
        return await (m.answer(str(e)) if isinstance(e,DomainError) else say(m,db,'b_reg.failed'))
    await state.update_data(chat_id=chat.id)
    await state.set_state(Registration.dni)
    await say(m,db,'b_reg.dni',channel=chat.title,subs=count)

@router.message(Registration.dni)
async def dni(m:Message,state:FSMContext,db:Database):
    if not m.text: return await say(m,db,'b_reg.dni_empty')
    words=[] if m.text.strip().casefold()=='нет' else parse_words(m.text)
    if any(len(x)>80 for x in words): return await say(m,db,'b_reg.dni_long')
    await state.update_data(dni=words)
    await state.set_state(Registration.minimum)
    await say(m,db,'b_reg.minimum')

@router.message(Registration.minimum)
async def minimum(m:Message,state:FSMContext,db:Database):
    try:
        n=int(m.text or '')
        if not 0<=n<=100_000_000: raise ValueError
    except ValueError:
        return await say(m,db,'b_reg.minimum_bad')
    await state.update_data(min_subs=n)
    await state.set_state(Registration.duration)
    await say(m,db,'b_reg.duration',
       keyboard([('12 часов','duration:12'),('24 часа','duration:24')]))

@router.callback_query(Registration.duration,F.data.in_({'duration:12','duration:24'}))
async def duration(q:CallbackQuery,state:FSMContext,db:Database):
    await ack(q)
    await state.update_data(duration=int(q.data.split(':')[1]))
    await state.set_state(Registration.promo)
    await say(q.message,db,'b_reg.promo')

@router.message(Registration.duration)
async def duration_text(m:Message,db:Database):
    await say(m,db,'b_reg.duration_bad')

@router.message(Registration.promo)
async def promo(m:Message,state:FSMContext,bot:Bot,db:Database,config:Config):
    d=await state.get_data()
    origin=m.forward_origin
    if not isinstance(origin,MessageOriginChannel) or origin.chat.id!=d['chat_id'] or m.media_group_id:
        return await say(m,db,'b_reg.promo_bad')
    try:
        preview=extract_promo(m)
        chat,count=await inspect_channel(bot,d['chat_id'],m.from_user.id)
        await db.register(m.from_user.id,chat.id,chat.title,chat.username,count,[],d['dni'],
                          d['min_subs'],d['duration'],origin.message_id,promo=preview)
    except (TelegramAPIError,DomainError) as e:
        return await (m.answer(str(e)) if isinstance(e,DomainError) else say(m,db,'b_reg.rights'))
    await state.clear()
    await say(m,db,'b_reg.done',menu(config))

@router.message(F.text.in_({'🔍 Искать ВП','Мои каналы'}))
async def my_channels(m:Message,db:Database):
    rows=await db.channels(m.from_user.id)
    if not rows: return await say(m,db,'b_find.no_channels')
    for ch in rows:
        state=await render(db,'b_card.active' if ch['is_active'] else 'b_card.paused')
        await send(m.answer,text=fill(Rich('{card}\n{state}'),card=await card(db,ch),state=state),
            reply_markup=keyboard([('🔍 Искать ВП',f"search:{ch['id']}")],[link_button('Открыть РТ-пост',post_url(ch))]),
            link_preview_options=LinkPreviewOptions(is_disabled=True))

async def show_candidate(m,user,cid,db,admin=False,ai=None):
    try: rows=await db.candidates(user,cid,admin)
    except DomainError as e: return await m.answer(str(e))
    checking=0
    if ai and rows:
        rows,checking=await ai.filter(await db.owned(user,cid),rows)
    if not rows and checking: return await say(m,db,'b_find.checking',n=checking)
    if not rows: return await say(m,db,'b_find.empty')
    b=rows[0]
    text=await card(db,b)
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
async def inbox(m:Message,db:Database,config:Config):
    rows=await db.deals(m.from_user.id)
    if not rows: return await say(m,db,'b_find.no_requests')
    for d in rows[:20]:
        buttons=[]
        if d['status']=='pending' and d['b_owner']==m.from_user.id:
            buttons.append([('✅ Принять',f"decision:{d['id']}:yes")]+([('⏰ Отложить',f"later:{d['id']}")] if d['b_accept_mode']=='asap' else [])+[('❌ Отклонить',f"decision:{d['id']}:no")])
        if d['cancellable']:
            buttons.append([('↩️ Отозвать заявку' if d['status']=='pending' else '🚫 Отменить ВП',f"cancel:{d['id']}")])
        buttons.append([link_button('Открыть РТ-пост',post_url(partner_ch(d)))])
        buttons.append([app_button('Открыть в приложении',config.public_url+'/?tab=deals')])
        text=await render(db,'b_card.deal',id=d['id'],sender=d['a_title'],receiver=d['b_title'],status=await render(db,'b_card.st_'+d['status']),
                          sender_hours=d['a_duration'],receiver_hours=d['b_duration'],link=post_url(partner_ch(d)))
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
        await notify(bot,ch['owner_id'],await render(db,'b_req.admin_removed',channel=ch['title']))
        await ack(q,'Визитка удалена.',show_alert=True)
