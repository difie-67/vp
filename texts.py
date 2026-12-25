"""Wording of the bot's chat messages. Originals live in bot_texts.json, admins' versions in ui_texts.
Formatting and premium emoji are kept as Telegram entities (offsets in UTF-16 units), never as markup in the text."""
import difflib
import json
import logging
import re
from pathlib import Path
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.state import State,StatesGroup
from aiogram.types import MessageEntity
from database import DomainError

log=logging.getLogger(__name__)
BOT=json.loads(Path(__file__).with_name('bot_texts.json').read_text('utf-8'))
SLOT=re.compile(r'\{(\w+)\}')
LIMIT=1000
KEEP=('bold','italic','underline','strikethrough','spoiler','code','pre','blockquote','expandable_blockquote','text_link','custom_emoji')

class TextEdit(StatesGroup):
    wait=State()

def u16(s): return len(s.encode('utf-16-le'))//2

class Rich(str):
    """A string that remembers its formatting."""
    def __new__(cls,text,entities=()):
        s=super().__new__(cls,text);s.entities=list(entities);return s

def linked(text,url):
    return Rich(text,[{'type':'text_link','offset':0,'length':u16(text),'url':url}])

def join(parts,sep=', '):
    """str.join that keeps the formatting."""
    parts=list(parts)
    return fill(Rich(sep.join('{p%d}'%i for i in range(len(parts)))),**{'p%d'%i:p for i,p in enumerate(parts)})

def fill(template,**values):
    """Put values into {slots}; formatting of the template and of the values moves along."""
    out,pos,moves,inner='',0,[],[]
    for m in SLOT.finditer(template):
        if m[1] not in values: continue
        x=values[m[1]]
        if not isinstance(x,str): x=str(x)
        out+=template[pos:m.start()]
        moves.append((u16(template[:m.start()]),u16(template[:m.end()]),u16(x)))
        inner+=[{**e,'offset':e['offset']+u16(out)} for e in getattr(x,'entities',())]
        out+=x;pos=m.end()
    out+=template[pos:]
    def at(p,end):
        shift=0
        for a,b,size in moves:
            if a<p<b: p=b if end else a      # half of a slot was formatted: take it whole
            if b<=p: shift+=size-(b-a)
        return p+shift
    outer=[]
    for e in getattr(template,'entities',()):
        start=at(e['offset'],False);stop=at(e['offset']+e['length'],True)
        if stop>start: outer.append({**e,'offset':start,'length':stop-start})
    return Rich(out,outer+inner)

def cut(text,size):
    """Shorten to `size` UTF-16 units together with the formatting."""
    if u16(text)<=size: return text
    s=text.encode('utf-16-le')[:size*2].decode('utf-16-le','ignore');n=u16(s)
    return Rich(s,[{**e,'length':min(e['length'],n-e['offset'])} for e in getattr(text,'entities',())
                   if e['offset']<n and (e['type']!='custom_emoji' or e['offset']+e['length']<=n)])

def realign(old,new):
    """The words were changed as plain text: keep the formatting of every piece that is still there."""
    if not old.entities: return Rich(new)
    where={}
    for a,b,n in difflib.SequenceMatcher(None,old,new,autojunk=False).get_matching_blocks():
        where.update((a+i,b+i) for i in range(n))
    index={}                                    # UTF-16 offset -> character number
    p=0
    for i,c in enumerate(old): index[p]=i;p+=u16(c)
    index[p]=len(old)
    kept=[]
    for e in old.entities:
        a,b=index.get(e['offset']),index.get(e['offset']+e['length'])
        if a is None or b is None or b<=a or a not in where or b-1 not in where: continue
        x,y=where[a],where[b-1]+1
        if e['type']=='custom_emoji' and new[x:y]!=old[a:b]: continue
        kept.append({**e,'offset':u16(new[:x]),'length':u16(new[x:y])})
    return Rich(new,kept)

def from_message(m):
    """Text of an admin's message with the formatting worth keeping (links and names Telegram finds by itself are not)."""
    return Rich(m.text,[e.model_dump(mode='json',exclude_none=True) for e in (m.entities or []) if e.type in KEEP])

def check(original,value):
    """-> the text to store or None (= the original). Slots have to stay, otherwise data would silently disappear."""
    if not value or (value==original and not getattr(value,'entities',None)): return None
    if u16(value)>LIMIT: raise DomainError(f'Слишком длинный текст: не больше {LIMIT} символов.')
    need=set(SLOT.findall(original))
    if set(SLOT.findall(value))!=need:
        raise DomainError('Оставьте вставки в фигурных скобках как есть: '+', '.join('{%s}'%x for x in sorted(need)) if need else 'В этом тексте не может быть вставок в фигурных скобках.')
    return value

async def current(db,key):
    row=await db.ui_text(key)
    return Rich(row['value'],json.loads(row['entities'] or '[]')) if row else Rich(BOT['texts'][key])

async def render(db,key,**values):
    return fill(await current(db,key),**values)

async def send(method,*args,text,caption=False,**kw):
    """Send with formatting; if Telegram refuses it, the message still arrives as plain text."""
    text=cut(text,1024 if caption else 4096)
    ents=[MessageEntity(**e) for e in getattr(text,'entities',())]
    body={'caption':text} if caption else {}
    pos=args if caption else (*args,text)
    if ents:
        try: return await method(*pos,**body,**{'caption_entities' if caption else 'entities':ents},**kw)
        except TelegramBadRequest as e:
            if not re.search('entit|emoji|document_invalid',str(e),re.I): raise
            log.warning('Formatting refused, sending plain text: %s',e)
    return await method(*pos,**body,**kw)

async def say(m,db,key,markup=None,**values):
    """Answer in the chat with an editable text."""
    return await send(m.answer,text=await render(db,key,**values),reply_markup=markup)
