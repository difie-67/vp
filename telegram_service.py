import logging
import re
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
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

def card(ch):
    return (f"{ch['title']}\nПДП: {ch['subs_count']} · порог: {ch['min_subs']}\n"
            f"Теги: {', '.join(ch['tags']) or '—'}\nDNI: {', '.join(ch['dni_words']) or '—'}\n"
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

async def send_request(bot,result,app_url=None,note=None):
    if result:
        d,a,b=result
        decision=[('✅ Принять',f"decision:{d['id']}:yes")]+([('⏰ Отложить',f"later:{d['id']}")] if b['accept_mode']=='asap' else [])+[('❌ Отклонить',f"decision:{d['id']}:no")]
        rows=[decision,
              [link_button('Открыть РТ-пост',post_url(a))]]
        if app_url: rows.append([app_button('Открыть в приложении',app_url)])
        text=f"Входящая заявка ВП для «{b['title']}»\n\n"+card(a)+(f"\n\n{note}" if note else '')
        await notify(bot,b['owner_id'],text,keyboard(*rows))

def soon(t):
    from datetime import datetime,timezone,timedelta
    return t<=datetime.now(timezone.utc)+timedelta(minutes=3)

def at_text(t,tz):
    return 'сразу' if soon(t) else when_text(t,tz)

async def send_decision(bot,a,b,accepted,auto=False,times=None,postponed=False):
    """Tell the requester (channel A) what happened and exactly when posts go live."""
    tz=a['tz']
    if not accepted:
        return await notify(bot,a['owner_id'],f"ВП с «{b['title']}» отклонён.")
    if auto:
        slot=(times or {}).get('slot')
        when=f" Публикации — в ближайший слот автопилота ({when_text(slot,tz)})." if slot else ' Публикации — в слот автопилота.'
        return await notify(bot,a['owner_id'],f"«{b['title']}» принял заявку автопилота.{when}")
    mine,theirs=times[a['id']],times[b['id']]
    lines=[f"«{b['title']}» принял вашу заявку на ВП."]
    if postponed:
        lines.append(f"Они отложили публикацию: ваш пост у них — {at_text(theirs,tz)}, их пост у вас — {at_text(mine,tz)}. Поставил в очередь.")
    else:
        lines.append(f"Ваш пост у них выйдет {at_text(theirs,tz)}, их пост у вас — {at_text(mine,tz)} (по расписанию вашего канала). Всё в очереди, ничего делать не нужно.")
    await notify(bot,a['owner_id'],' '.join(lines))

async def send_release(bot,deal,a,b,times):
    """Autopilot slot reached: tell the partner exactly when both posts go live."""
    await notify(bot,b['owner_id'],f"ВП с «{a['title']}» (автопилот): их пост у вас выйдет {at_text(times[b['id']],b['tz'])}, "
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
