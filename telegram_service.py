import logging
import re
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LinkPreviewOptions, WebAppInfo
from database import DomainError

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
    return {'text':(m.text or m.caption or '')[:4096] or None,'media':m.content_type,
            'photo_id':thumb.file_id if thumb else None}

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

async def send_request(bot,result,app_url=None):
    if result:
        d,a,b=result
        rows=[[('✅ Принять',f"decision:{d['id']}:yes"),('❌ Отклонить',f"decision:{d['id']}:no")],
              [link_button('Открыть РТ-пост',post_url(a))]]
        if app_url: rows.append([app_button('Открыть в приложении',app_url)])
        await notify(bot,b['owner_id'],f"Входящая заявка ВП для «{b['title']}»\n\n"+card(a),keyboard(*rows))

async def send_decision(bot,a,b,accepted):
    status='принят. Публикации добавлены в очередь.' if accepted else 'отклонён.'
    await notify(bot,a['owner_id'],f"ВП с «{b['title']}» {status}")
