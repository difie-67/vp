import logging
import re
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LinkPreviewOptions, WebAppInfo
from database import DomainError
from schedule import when_text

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

def rating_text(r):
    """Reliability line of a card; None = has not hosted anybody's post yet."""
    if not r: return 'новый канал, завершённых ВП ещё нет'
    return f"{r['score']}% (додержано постов: {r['ok']}, снято раньше срока: {r['broken']})"

def card(ch,rating=False):
    return (f"{ch['title']}\nПДП: {ch['subs_count']} · порог: {ch['min_subs']}\n"
            +('' if rating is False else f"Надёжность: {rating_text(rating)}\n")+
            f"DNI: {', '.join(ch['dni_words']) or '—'}\n"
            f"Размещение чужого поста: {ch['vp_duration_hours']} ч\n"
            f"РТ-пост: {post_url(ch)}")[:3500]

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
        await bot.send_message(user,text,reply_markup=markup,link_preview_options=LinkPreviewOptions(is_disabled=True))
    except TelegramAPIError:
        log.warning('Notification not delivered to %s',user)

async def tell(bot,db,user,kind,text,markup=None):
    """A notification the person may have switched off (kinds: database.NOTIFY)."""
    if (await db.notify_prefs(user))[kind]:
        await notify(bot,user,text,markup)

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
    title=await db.pool.fetchval('SELECT title FROM channels WHERE id=$1',cid)
    partners=await db.open_partners(cid)
    until=await db.remove_channel(cid)
    for p in partners:
        await tell(bot,db,p['owner_id'],'cancels',f"Канал «{title}» больше не участвует в боте: заявки и ещё не вышедшие публикации с вашим «{p['title']}» отменены.")
    return until

async def ban_user(bot,db,admin,user):
    for ch in await db.channels(user):
        await drop_channel(bot,db,ch['id'])
    await db.ban(admin,user,True)

async def cancel_and_tell(bot,db,user,did):
    """-> what was cancelled: 'pending' (request withdrawn) or 'approved'."""
    d=await db.cancel_deal(user,did)
    a,b=[await db.pool.fetchrow('SELECT id,owner_id,title FROM channels WHERE id=$1',d[k]) for k in ('channel_a_id','channel_b_id')]
    mine,other=(a,b) if a['owner_id']==user else (b,a)
    if other['owner_id']!=user:
        if d['status']=='pending':
            await tell(bot,db,other['owner_id'],'requests',f"«{mine['title']}» отозвал заявку на ВП с вашим каналом «{other['title']}».")
        else:
            await tell(bot,db,other['owner_id'],'cancels',f"«{mine['title']}» отменил ВП с вашим каналом «{other['title']}». Посты не выйдут ни у вас, ни у них.")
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

async def send_request(bot,db,result,app_url=None,note=None):
    if result:
        d,a,b=result
        decision=[('✅ Принять',f"decision:{d['id']}:yes")]+([('⏰ Отложить',f"later:{d['id']}")] if b['accept_mode']=='asap' else [])+[('❌ Отклонить',f"decision:{d['id']}:no")]
        rows=[decision,
              [link_button('Открыть РТ-пост',post_url(a))]]
        if app_url: rows.append([app_button('Открыть в приложении',app_url)])
        text=f"Входящая заявка ВП для «{b['title']}»\n\n"+card(a,await db.rating(a['id']))+(f"\n\n{note}" if note else '')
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
    if not accepted:
        tail=' Автопилот продолжит поиск.' if auto else ' Другие каналы ждут в поиске.'
        return await tell(bot,db,a['owner_id'],'decisions',f"❌ «{b['title']}» отклонил заявку на ВП с вашим каналом «{a['title']}».{tail}")
    if auto:
        slot=(times or {}).get('slot')
        when=f" Публикации — в ближайший слот автопилота ({when_text(slot,tz)})." if slot else ' Публикации — в слот автопилота.'
        return await tell(bot,db,a['owner_id'],'decisions',f"✅ «{b['title']}» принял заявку автопилота.{when}",undo)
    mine,theirs=times[a['id']],times[b['id']]
    lines=[f"✅ «{b['title']}» принял вашу заявку на ВП."]
    if postponed:
        lines.append(f"Они отложили публикацию: ваш пост у них — {at_text(theirs,tz)}, их пост у вас — {at_text(mine,tz)}. Поставил в очередь.")
    else:
        lines.append(f"Ваш пост у них выйдет {at_text(theirs,tz)}, их пост у вас — {at_text(mine,tz)} (по расписанию вашего канала). Всё в очереди, ничего делать не нужно.")
    await tell(bot,db,a['owner_id'],'decisions',' '.join(lines),undo)

async def send_release(bot,db,deal,a,b,times):
    """Autopilot slot reached: tell the partner exactly when both posts go live."""
    await tell(bot,db,b['owner_id'],'posts',f"ВП с «{a['title']}» (автопилот): их пост у вас выйдет {at_text(times[b['id']],b['tz'])}, "
                                    f"ваш пост у них — {at_text(times[a['id']],b['tz'])}. Всё в очереди.")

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
        note=('Заявка ещё ждёт ответа.' if row['status']=='pending' else
              ('Опубликованные ранее копии не изменятся; то, что ещё в очереди, выйдет уже в новой версии.' if row['cancellable']
               else 'Уже опубликованные копии не изменятся.'))
        await notify(bot,user,f"✏️ Канал «{ch['title']}» изменил свой РТ-пост (ВП с «{row['partner_title']}»). Вот как он выглядит теперь ↓\n{note}")
        try:
            await bot.copy_message(chat_id=user,from_chat_id=ch['tg_channel_id'],message_id=ch['promo_post_message_id'],
                                   reply_markup=keyboard(*[b for b in buttons if b]))
        except TelegramAPIError:
            await notify(bot,user,(ch['promo_text'] or 'Не удалось показать пост — откройте его по ссылке.')[:3500],keyboard(*[b for b in buttons if b]))
