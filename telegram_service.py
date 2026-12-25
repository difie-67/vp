import logging
import re
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LinkPreviewOptions, WebAppInfo, KeyboardButton, KeyboardButtonRequestChat, ChatAdministratorRights
from database import DomainError
from schedule import when_text
from texts import Rich,fill,join,linked,render,send

log=logging.getLogger(__name__)

POST_LINK=re.compile(r'^(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(?:(c)/(\d{5,15})|([A-Za-z][A-Za-z0-9_]{3,31}))/(\d+)(?:[/?#].*)?$')
MEDIA_TYPES=('text','photo','video','animation','document','audio','voice','sticker')

def parse_post_link(text):
    """https://t.me/name/12 or https://t.me/c/123456/12 -> (chat reference, message id)."""
    m=POST_LINK.match((text or '').strip())
    if not m or (m.group(3) or '').lower() in ('c','s','joinchat','addstickers'):
        raise DomainError('Нужна ссылка на пост вида https://t.me/канал/123 (в Telegram: «Копировать ссылку» на посте).')
    chat=int('-100'+m.group(2)) if m.group(1) else '@'+m.group(3)
    return chat,int(m.group(4))

def post_url(ch):
    if ch['username']:
        return f"https://t.me/{ch['username']}/{ch['promo_post_message_id']}"
    cid=str(ch['tg_channel_id'])
    return f"https://t.me/c/{cid[4:] if cid.startswith('-100') else abs(int(cid))}/{ch['promo_post_message_id']}"

def chan(ch,title='title',username='username'):
    """Channel name that opens the channel. A private one has no address that would work for strangers."""
    return linked(ch[title],f"https://t.me/{ch[username]}") if ch[username] else ch[title]

def chan_list(rows,title='title',username='username'):
    names=[fill(Rich('«{c}»'),c=chan(r,title,username)) for r in rows[:10]]
    return fill(Rich('{names}{more}'),names=join(names),more=' и другие' if len(rows)>10 else '')

# ---------- connecting a channel: Telegram itself shows the person's channels and gives the bot its rights ----------
def _rights(**on):
    names=[k for k,f in ChatAdministratorRights.model_fields.items() if f.is_required()]
    return ChatAdministratorRights(**{**dict.fromkeys(names,False),**on})

ADD_CHANNEL='➕ Добавить канал'

def pick_channel_button(text=ADD_CHANNEL):
    """Lists only channels where the person may appoint admins: elsewhere Telegram would refuse at the last step."""
    need=dict(can_post_messages=True,can_delete_messages=True)
    return KeyboardButton(text=text,request_chat=KeyboardButtonRequestChat(request_id=1,chat_is_channel=True,
        user_administrator_rights=_rights(can_promote_members=True,**need),bot_administrator_rights=_rights(**need)))

def add_bot_link(username):
    """The same through a link, for apps that do not know the button."""
    return f"https://t.me/{username}?startchannel&admin=post_messages+delete_messages"

async def card(db,ch):
    r=await db.rating(ch['id'])   # None = has not hosted anybody's post yet
    rating=await (render(db,'b_card.rating',percent=r['score'],kept=r['ok'],broken=r['broken']) if r else render(db,'b_card.rating_new'))
    return await render(db,'b_card.card',channel=chan(ch),subs=ch['subs_count'],minimum=ch['min_subs'],rating=rating,
                        dni=(', '.join(ch['dni_words']) or '—')[:1500],hours=ch['vp_duration_hours'],link=linked('открыть',post_url(ch)))

def keyboard(*rows):
    """Rows of (label, callback_data) tuples or ready-made InlineKeyboardButtons."""
    return InlineKeyboardMarkup(inline_keyboard=[[x if isinstance(x,InlineKeyboardButton)
        else InlineKeyboardButton(text=x[0],callback_data=x[1]) for x in row] for row in rows])

def link_button(label,url):
    return InlineKeyboardButton(text=label,url=url)

def app_button(label,url):
    return InlineKeyboardButton(text=label,web_app=WebAppInfo(url=url))

async def notify(bot,user,text,markup=None):
    try:
        await send(bot.send_message,user,text=text,reply_markup=markup,link_preview_options=LinkPreviewOptions(is_disabled=True))
    except TelegramAPIError:
        log.warning('Notification not delivered to %s',user)

async def tell(bot,db,user,kind,text,markup=None):
    """A notification the person may have switched off (kinds: database.NOTIFY)."""
    if (await db.notify_prefs(user))[kind]:
        await notify(bot,user,text,markup)

async def tell_text(bot,db,user,kind,key,markup=None,**values):
    await tell(bot,db,user,kind,await render(db,key,**values),markup)

async def post_alive(bot,chat_id,message_id):
    """Is our published post still in the channel? True / False / None (could not find out).
    The Bot API has no "get message", so we ask for an edit that cannot change anything: a post without buttons is
    asked to stay without buttons. Telegram answers "not modified" / "can't be edited" when the post exists and
    "message to edit not found" when it does not."""
    try:
        await bot.edit_message_reply_markup(chat_id=chat_id,message_id=message_id,reply_markup=None)
        return True
    except TelegramBadRequest as e:
        text=str(e).lower()
        if 'message to edit not found' in text or 'message_id_invalid' in text: return False
        if 'not modified' in text or "can't be edited" in text: return True
    except TelegramRetryAfter:
        raise
    except TelegramAPIError:
        pass
    return None

async def drop_channel(bot,db,cid):
    """Remove a channel and tell the partners whose requests or planned posts went with it."""
    gone=await db.pool.fetchrow('SELECT title,username FROM channels WHERE id=$1',cid)
    partners=await db.open_partners(cid)
    until=await db.remove_channel(cid)
    for p in partners:
        await tell(bot,db,p['owner_id'],'cancels',await render(db,'b_req.gone',partner=chan(gone),channel=chan(p)))
    return until

async def ban_user(bot,db,admin,user):
    for ch in await db.channels(user):
        await drop_channel(bot,db,ch['id'])
    await db.ban(admin,user,True)

async def cancel_and_tell(bot,db,user,did):
    """-> what was cancelled: 'pending' (request withdrawn) or 'approved'."""
    d=await db.cancel_deal(user,did)
    a,b=[await db.pool.fetchrow('SELECT id,owner_id,title,username FROM channels WHERE id=$1',d[k]) for k in ('channel_a_id','channel_b_id')]
    mine,other=(a,b) if a['owner_id']==user else (b,a)
    if other['owner_id']!=user:
        if d['status']=='pending':
            await tell(bot,db,other['owner_id'],'requests',await render(db,'b_req.withdrawn',partner=chan(mine),channel=chan(other)))
        else:
            await tell(bot,db,other['owner_id'],'cancels',await render(db,'b_req.cancelled',partner=chan(mine),channel=chan(other)))
    return d['status']

async def inspect_channel(bot,chat_id,user):
    chat=await bot.get_chat(chat_id)
    if chat.type!='channel':
        raise DomainError('Нужен именно Telegram-канал.')
    me=await bot.get_chat_member(chat.id,bot.id)
    owner=await bot.get_chat_member(chat.id,user)
    if me.status!='administrator' or not me.can_post_messages or not me.can_delete_messages:
        raise DomainError('Боту нужны права публикации и удаления сообщений.')
    if owner.status not in ('creator','administrator'):
        raise DomainError('Вы должны быть администратором канала.')
    if chat.has_protected_content:
        raise DomainError('В канале запрещена пересылка. Отключите защиту контента.')
    return chat,await bot.get_chat_member_count(chat.id)

def extract_promo(m):
    """Preview of an RT post (text + picture for the card background) from a Message."""
    if m.media_group_id:
        raise DomainError('Нужен одиночный РТ-пост, не альбом.')
    if m.content_type not in MEDIA_TYPES:
        raise DomainError('Выберите текстовый или обычный медиа-пост.')
    thumb=None
    if m.photo:
        thumb=m.photo[-1]
    else:
        media=m.video or m.animation or m.document
        thumb=getattr(media,'thumbnail',None) if media else None
    text=m.text or m.caption or ''
    ents=[e.model_dump(mode='json',exclude_none=True) for e in (m.entities or m.caption_entities or [])]
    return {'text':text[:4096] or None,'media':m.content_type,'photo_id':thumb.file_id if thumb else None,
            'photo_uid':getattr(thumb,'file_unique_id',None),
            'entities':[e for e in ents if e['offset']+e['length']<=len(text.encode('utf-16-le'))//2 and e['offset']<4096],
            'link':preview_link(m,text,ents)}

def preview_link(m,text,ents):
    """The URL Telegram builds a link-preview banner from (often a hidden link used as a cover picture)."""
    lpo=getattr(m,'link_preview_options',None)
    if lpo and lpo.is_disabled:
        return None
    if lpo and lpo.url:
        return lpo.url[:1000]
    u16=text.encode('utf-16-le')
    for e in ents:
        if e['type']=='text_link':
            return e['url'][:1000]
        if e['type']=='url':
            return u16[e['offset']*2:(e['offset']+e['length'])*2].decode('utf-16-le')[:1000]
    return None

async def fetch_promo(bot,user,chat_id,message_id):
    """Read a channel post through a short-lived forward into the owner's own chat."""
    try:
        m=await bot.forward_message(chat_id=user,from_chat_id=chat_id,message_id=message_id)
    except TelegramForbiddenError:
        raise DomainError('Сначала нажмите /start в чате с ботом — иначе он не сможет проверить пост.')
    except TelegramBadRequest:
        raise DomainError('Пост не найден. Проверьте ссылку: пост должен существовать в вашем канале.')
    try:
        await bot.delete_message(user,m.message_id)
    except TelegramAPIError:
        pass
    return extract_promo(m)

async def send_request(bot,db,result,app_url=None,slot=None):
    """slot = (when, zone) for a request of the autopilot."""
    if result:
        d,a,b=result
        decision=[('✅ Принять',f"decision:{d['id']}:yes")]+([('⏰ Отложить',f"later:{d['id']}")] if b['accept_mode']=='asap' else [])+[('❌ Отклонить',f"decision:{d['id']}:no")]
        rows=[decision,
              [link_button('Открыть РТ-пост',post_url(a))]]
        if app_url: rows.append([app_button('Открыть в приложении',app_url)])
        about=await card(db,a)
        text=(await render(db,'b_req.incoming_auto',channel=chan(b),card=about,when=slot[0],zone=slot[1]) if slot else
              await render(db,'b_req.incoming',channel=chan(b),card=about))
        await tell(bot,db,b['owner_id'],'requests',text,keyboard(*rows))

def soon(t):
    from datetime import datetime,timezone,timedelta
    return t<=datetime.now(timezone.utc)+timedelta(minutes=3)

def at_text(t,tz):
    return 'сразу' if soon(t) else when_text(t,tz)

async def send_decision(bot,db,did,a,b,accepted,auto=False,times=None,postponed=False):
    """Tell the requester (channel A) what happened and exactly when posts go live."""
    tz=a['tz']
    undo=keyboard([('🚫 Отменить ВП',f"cancel:{did}")])
    say=lambda key,markup=undo,**v:tell_text(bot,db,a['owner_id'],'decisions',key,markup,partner=chan(b),**v)
    if not accepted:
        return await say('b_req.declined_auto' if auto else 'b_req.declined',None,channel=chan(a))
    if auto:
        slot=(times or {}).get('slot')
        return await (say('b_req.accepted_auto',when=when_text(slot,tz)) if slot else say('b_req.accepted_auto_noslot'))
    await say('b_req.accepted_later' if postponed else 'b_req.accepted',theirs=at_text(times[b['id']],tz),mine=at_text(times[a['id']],tz))

async def send_release(bot,db,deal,a,b,times):
    """Autopilot slot reached: tell the partner exactly when both posts go live."""
    await tell_text(bot,db,b['owner_id'],'posts','b_post.auto_out',partner=chan(a),
                    mine=at_text(times[b['id']],b['tz']),theirs=at_text(times[a['id']],b['tz']))

async def backfill_previews(db,bot,pause=0.6):
    """Channels registered before previews existed: read their RT post once more."""
    import asyncio
    rows=await db.pool.fetch('SELECT id,owner_id,tg_channel_id,promo_post_message_id FROM channels WHERE promo_entities IS NULL ORDER BY id')
    for ch in rows:
        try:
            promo=await fetch_promo(bot,ch['owner_id'],ch['tg_channel_id'],ch['promo_post_message_id'])
            await db.store_promo(ch['id'],ch['promo_post_message_id'],promo)
        except (DomainError,TelegramAPIError) as e:
            log.warning('Preview backfill failed for channel %s: %s',ch['id'],e)
        except Exception:
            log.exception('Preview backfill crashed for channel %s',ch['id'])
        await asyncio.sleep(pause)

async def backfill_owners(db,bot,pause=0.3):
    """Profiles (name, @username) of channel owners registered before the bot kept them."""
    import asyncio
    rows=await db.pool.fetch('SELECT DISTINCT owner_id FROM channels WHERE owner_id NOT IN (SELECT user_id FROM users)')
    for row in rows:
        try:
            u=await bot.get_chat(row['owner_id'])
            await db.touch_user(row['owner_id'],u.username,u.first_name,u.last_name)
        except TelegramAPIError as e:
            log.warning('Profile backfill failed for %s: %s',row['owner_id'],e)
            await db.pool.execute('INSERT INTO users(user_id) VALUES($1) ON CONFLICT DO NOTHING',row['owner_id'])
        await asyncio.sleep(pause)

def person_line(u,uid):
    if not u: return f"id {uid}"
    name=' '.join(x for x in (u['first_name'],u['last_name']) if x)
    return ' · '.join(x for x in (name,'@'+u['username'] if u['username'] else None,f"id {uid}") if x)

async def send_report(bot,db,admin_ids,ch,reporter,on_channel,by_reporter):
    """One tap on «пожаловаться» -> admins get the card, its owner and the reporter, with one-tap actions."""
    owner=await db.profile(ch['owner_id']);rep=await db.profile(reporter)
    text=(f"🚩 Жалоба на визитку «{ch['title']}»"+(f" (@{ch['username']})" if ch['username'] else '')+
          f"\nПДП: {ch['subs_count']}\nВладелец: {person_line(owner,ch['owner_id'])}\n"
          f"Пожаловался: {person_line(rep,reporter)}\n"
          f"Жалоб на эту визитку: {on_channel} · всего от этого человека: {by_reporter}")
    if ch['promo_text']:
        text+="\n\n«"+ch['promo_text'][:300]+('…' if len(ch['promo_text'])>300 else '')+"»"
    rows=[[link_button('Открыть РТ-пост',post_url(ch))],[('🗑 Удалить визитку',f"adm:del:{ch['id']}")]]
    if ch['owner_id'] not in admin_ids: rows.append([('⛔ Бан владельца',f"adm:ban:{ch['owner_id']}")])
    if reporter not in admin_ids and reporter!=ch['owner_id']: rows.append([('⛔ Бан жалобщика',f"adm:ban:{reporter}")])
    for admin in admin_ids:
        await notify(bot,admin,text,keyboard(*rows))

async def notify_post_edited(bot,db,ch):
    """The RT post of `ch` was edited: everybody in an open deal with it sees the new version right away."""
    for row in await db.edit_audience(ch['id']):
        user=row['owner_id']
        if user==ch['owner_id'] or not await db.notify_edits(user):
            continue
        buttons=[[link_button('Открыть РТ-пост',post_url(ch))]]
        if row['status']=='pending':
            buttons.append([('❌ Отклонить заявку',f"decision:{row['deal_id']}:no") if row['acceptor'] else ('↩️ Отозвать заявку',f"cancel:{row['deal_id']}")])
        elif row['cancellable']:
            buttons.append([('🚫 Отменить ВП',f"cancel:{row['deal_id']}")])
        buttons.append([('🔕 Не уведомлять об изменениях','edits:off')])
        key='b_edit.pending' if row['status']=='pending' else 'b_edit.queued' if row['cancellable'] else 'b_edit.published'
        await notify(bot,user,await render(db,key,partner=chan(ch),channel=chan(row,'partner_title','partner_username')))
        try:
            await bot.copy_message(chat_id=user,from_chat_id=ch['tg_channel_id'],message_id=ch['promo_post_message_id'],
                                   reply_markup=keyboard(*[b for b in buttons if b]))
        except TelegramAPIError:
            await notify(bot,user,(ch['promo_text'] or '')[:3500] or await render(db,'b_edit.no_preview'),keyboard(*[b for b in buttons if b]))
