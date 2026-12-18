import logging
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from database import DomainError

log=logging.getLogger(__name__)

def card(ch):
    return (f"{ch['title']}\nПДП: {ch['subs_count']} · порог: {ch['min_subs']}\n"
            f"Теги: {', '.join(ch['tags']) or '—'}\nDNI: {', '.join(ch['dni_words']) or '—'}\n"
            f"Размещение чужого поста: {ch['vp_duration_hours']} ч")[:3500]

def keyboard(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label,callback_data=data)
         for label,data in row] for row in rows])

async def notify(bot,user,text,markup=None):
    try:
        await bot.send_message(user,text,reply_markup=markup)
    except TelegramAPIError:
        log.warning('Notification not delivered to %s',user)

async def inspect_channel(bot,chat_id,user):
    chat=await bot.get_chat(chat_id)
    if chat.type!='channel':
        raise DomainError('Нужен именно Telegram-канал.')
    me=await bot.get_chat_member(chat_id,bot.id)
    owner=await bot.get_chat_member(chat_id,user)
    if me.status!='administrator' or not me.can_post_messages or not me.can_delete_messages:
        raise DomainError('Боту нужны права публикации и удаления сообщений.')
    if owner.status not in ('creator','administrator'):
        raise DomainError('Вы должны быть администратором канала.')
    if chat.has_protected_content:
        raise DomainError('В канале запрещена пересылка. Отключите защиту контента.')
    return chat,await bot.get_chat_member_count(chat_id)

async def send_request(bot,result):
    if result:
        d,a,b=result
        await notify(bot,b['owner_id'],f"Входящая заявка ВП для «{b['title']}»\n\n"+card(a),
           keyboard([('✅ Принять',f"decision:{d['id']}:yes"),('❌ Отклонить',f"decision:{d['id']}:no")]))

async def send_decision(bot,a,b,accepted):
    status='принят. Публикации добавлены в очередь.' if accepted else 'отклонён.'
    await notify(bot,a['owner_id'],f"ВП с «{b['title']}» {status}")
