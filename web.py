import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import re
import time
from pathlib import Path
from aiohttp import web
from database import DomainError,NOTIFY
from auth import validate_init
from matching import parse_words
from linkpreview import fetch_image
from datetime import datetime,timedelta,timezone,time as dtime
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from autopilot import next_slot
from ai import AIError
from schedule import when_text
from texts import BOT,TextEdit,check,current,realign,render,send
from telegram_service import send_report,send_release,notify_post_edited,notify,drop_channel,ban_user,cancel_and_tell,send_request,send_decision,inspect_channel,chan,pick_channel_button,add_bot_link,parse_post_link,fetch_promo,post_url
from aiogram.exceptions import TelegramAPIError,TelegramBadRequest,TelegramForbiddenError

log=logging.getLogger(__name__)
STATIC=Path(__file__).with_name('static')

def response(value,status=200):
    return web.json_response(value,status=status,dumps=lambda v:json.dumps(v,default=str,ensure_ascii=False))

class Limits:
    """Token buckets per person: normal use never notices them, a script does."""
    RULES={'any':(240,4),'heavy':(20,1/15)}      # burst, refill per second; heavy = several calls to Telegram each
    def __init__(self): self.left={}
    def take(self,user,kind='any',n=1):
        size,rate=self.RULES[kind];now=time.monotonic()
        have,at=self.left.get((user,kind),(size,now));have=min(size,have+(now-at)*rate)
        ok=have>=n;self.left[(user,kind)]=(have-n if ok else have,now)
        if len(self.left)>5000: self.left={k:v for k,v in self.left.items() if now-v[1]<600}
        return ok

def heavy(r):
    if not r.app['limits'].take(r['user'],'heavy'): raise DomainError('Слишком много действий подряд. Подождите минуту.')

def keep_small(cache,limit,size):
    """Oldest out first, by weight: the host has 512 MB in all."""
    total=sum(size(v) for v in cache.values())
    while cache and total>limit: total-=size(cache.pop(next(iter(cache))))

NO_PICTURE={}   # links without a usable picture -> when to look again
EMOJI={}   # custom emoji id -> {'t':'img'|'video','u':data URL}
PHOTOS={}  # file_id -> (bytes, content_type); small in-memory cache for card backgrounds

def public(ch,user=None,owners=None,ratings=None):
    d={k:ch[k] for k in ('id','title','username','subs_count','tags','dni_words','min_subs','vp_duration_hours','post_interval_minutes','is_active')}
    pic=ch['banner_hash'] or ch['promo_photo_id'] or ch['promo_link']
    ents=ch['promo_entities']
    d.update(rt_url=post_url(ch),rt_text=ch['promo_text'] or '',rt_media=ch['promo_media'],
             rt_entities=json.loads(ents) if isinstance(ents,str) else (ents or []),rt_synced=ents is not None,
             photo=hashlib.md5(pic.encode()).hexdigest()[:10] if pic else None,
             banner=ch['banner_hash'] is not None,
             rating=(ratings or {}).get(ch['id']),
             own=user is not None and ch['owner_id']==user,show_owner=ch['show_owner'],admin=owner_card(ch,owners),
             auto='auto_enabled' in ch.keys() and bool(ch['auto_enabled']),
             policy={'mode':ch['accept_mode'],'days':list(ch['window_days']),'from':ch['window_from'].strftime('%H:%M'),
                     'to':ch['window_to'].strftime('%H:%M'),'tz':ch['tz'],'set':ch['policy_set']})
    return d

def owner_card(ch,owners):
    """Owner profile — only when the owner chose to show it on this card."""
    u=ch['show_owner'] and owners and owners.get(ch['owner_id'])
    if not u: return None
    return {'name':' '.join(x for x in (u['first_name'],u['last_name']) if x) or None,'username':u['username']}

async def pubs(r,rows):
    owners=await r.app['db'].owners(rows)
    ratings=await r.app['db'].ratings([x['id'] for x in rows])
    return [public(x,r['user'],owners,ratings) for x in rows]

def parse_policy(p):
    """Client policy dict -> validated tuple (mode, days, from, to, tz)."""
    mode=p['mode']
    days=sorted({int(x) for x in p['days']})
    f=dtime(*(int(x) for x in str(p['from']).split(':')[:2]))
    t=dtime(*(int(x) for x in str(p['to']).split(':')[:2]))
    tz=p['tz']
    ZoneInfo(tz)
    if mode not in ('asap','window') or (mode=='window' and (not days or not all(0<=x<=6 for x in days) or not f<t)):
        raise ValueError()
    return mode,days or [0,1,2,3,4,5,6],f,t,tz

async def admin_flag(r):
    """Admin mode = user is listed in ADMIN_IDS and switched the mode on: owners are not filtered."""
    return r['user'] in r.app['config'].admin_ids and await r.app['db'].admin_mode(r['user'])

def check_rules(d):
    tags,dni=[],parse_words(d.get('dni') or '')   # topics were dropped: the RT post speaks for itself
    minimum,duration=int(d['min_subs']),int(d['duration'])
    if any(len(x)>80 for x in dni) or not 0<=minimum<=100_000_000 or duration not in (12,24):
        raise ValueError()
    return tags,dni,minimum,duration

@web.middleware
async def api_auth(req,handler):
    if not req.path.startswith('/api/'):
        return await handler(req)
    try:
        tg=validate_init(req.headers.get('X-Telegram-Init-Data',''),req.app['config'].token)
        req['user']=tg['id']
    except (ValueError,TypeError,KeyError):
        return response({'error':'Откройте приложение из Telegram заново.'},401)
    if not req.app['limits'].take(req['user']):
        return response({'error':'Слишком много запросов. Подождите немного.'},429)
    db=req.app['db']
    if req['user'] in db.banned and req['user'] not in req.app['config'].admin_ids:
        return response({'error':'Доступ закрыт администратором.'},403)
    try:
        await db.touch_user(req['user'],tg.get('username'),tg.get('first_name'),tg.get('last_name'))
        return await handler(req)
    except DomainError as e:
        return response({'error':str(e)},409)
    except (ValueError,TypeError,KeyError,OverflowError):
        return response({'error':'Некорректные данные.'},400)
    except TelegramBadRequest:
        return response({'error':'Не удалось найти канал или пост. Проверьте ссылку и что бот добавлен в администраторы канала.'},409)
    except TelegramAPIError:
        return response({'error':'Telegram не подтвердил права или доступ к каналу.'},409)
    except web.HTTPException:
        raise
    except Exception:
        log.exception('API request failed')
        return response({'error':'Ошибка сервера. Попробуйте позже.'},500)

async def me(r):
    cfg=r.app['config']
    ai=r.app.get('moderator')
    admin=r['user'] in cfg.admin_ids
    health=(await ai.health() if ai else {'state':'off'}) if admin else {}       # the state of the AI is the admins' business
    return response({'id':r['user'],'ai':{k:health.get(k) for k in ('state','until')} if admin else None,'bot':r.app.get('bot_username'),'admin_available':admin,
                     'admin_mode':await admin_flag(r),'notify':await r.app['db'].notify_prefs(r['user'])})

async def prefs(r):
    d=await r.json()
    if d['kind'] not in NOTIFY or type(d['on']) is not bool: raise ValueError()
    await r.app['db'].set_notify(r['user'],d['kind'],d['on'])
    return response({'notify':await r.app['db'].notify_prefs(r['user'])})

async def report(r):
    db=r.app['db']
    ch=await db.pool.fetchrow('SELECT * FROM channels WHERE id=$1 AND deleted_at IS NULL',int(r.match_info['cid']))
    if not ch: raise DomainError('Визитка не найдена.')
    if ch['owner_id']==r['user']: raise DomainError('Это ваш канал.')
    new,on,by=await db.add_report(ch['id'],r['user'])
    if new:
        await send_report(r.app['bot'],db,r.app['config'].admin_ids,ch,r['user'],on,by)
    return response({'ok':True,'duplicate':not new})

async def admin_mode(r):
    if r['user'] not in r.app['config'].admin_ids:
        raise DomainError('Админ-режим недоступен.')
    data=await r.json()
    if type(data['enabled']) is not bool: raise ValueError()
    await r.app['db'].set_admin_mode(r['user'],data['enabled'])
    return response({'admin_mode':data['enabled']})

async def channels(r):
    return response(await pubs(r,await r.app['db'].channels(r['user'])))

async def connect_start(r):
    """The button for Telegram's own channel list inside the Mini App, and a link for apps that do not know it."""
    heavy(r)
    await fsm(r).clear()      # an earlier choice must not look like the new one
    link=add_bot_link(r.app.get('bot_username'))
    try: ident=(await r.app['bot'].save_prepared_keyboard_button(user_id=r['user'],button=pick_channel_button())).id
    except TelegramAPIError as e:
        log.warning('No prepared button: %s',e);ident=None
    return response({'button':ident,'link':link})

def fsm(r):
    return r.app['dp'].fsm.get_context(bot=r.app['bot'],chat_id=r['user'],user_id=r['user'])

async def connect_state(r):
    """Which channel has the person just chosen? (handlers.bot.pick_channel puts it there)"""
    d=await fsm(r).get_data()
    known=d.get('chat_id') and d.get('title')
    return response({'channel':{'title':d['title'],'username':d['username'],'id':d.get('known')} if known else None})

async def create_channel(r):
    d=await r.json()
    tags,dni,minimum,duration=check_rules(d)
    ref,mid=parse_post_link(d['post_link'])
    heavy(r)
    bot,db=r.app['bot'],r.app['db']
    chat,count=await inspect_channel(bot,ref,r['user'])
    existing=await db.pool.fetchval('SELECT owner_id FROM channels WHERE tg_channel_id=$1 AND deleted_at IS NULL',chat.id)
    if existing not in (None,r['user']):
        raise DomainError('Канал уже зарегистрирован другим администратором.')
    promo=await fetch_promo(bot,r['user'],chat.id,mid)
    cid=await db.register(r['user'],chat.id,chat.title,chat.username,count,tags,dni,minimum,duration,mid,promo=promo)
    if d.get('policy'):
        await db.set_policy(r['user'],cid,*parse_policy(d['policy']))
    if 'dp' in r.app: await fsm(r).clear()      # the chat is not waiting for this channel's post any more
    return response({'id':cid})

PAGE=30   # cards per answer; the app asks for more when the pile runs low

async def candidates(r):
    db,cid=r.app['db'],int(r.match_info['cid'])
    ai,since=r.app.get('moderator'),r.query.get('since','')
    own=await db.owned(r['user'],cid)
    if ai and since.isdigit():                 # the app is watching a check: answer as soon as something moves
        await ai.changed(int(since),15)
    version=ai.version if ai else 0            # read before the state: a change in between is then never missed
    rows=await db.candidates(r['user'],cid,await admin_flag(r))
    found=await ai.select(own,rows) if ai else {'ready':rows,'unchecked':set(),'checking':0,'more':False,'steps':[],'stage':'queue'}
    ready,unchecked=found.pop('ready'),found.pop('unchecked')
    items=[{**x,'unchecked':x['id'] in unchecked} for x in await pubs(r,ready[:PAGE])]
    return response({**found,'items':items,'more':found['more'] or len(ready)>PAGE,'version':version,'unchecked':bool(unchecked)})

async def swipe(r):
    data=await r.json()
    ai=r.app.get('moderator')
    if ai and data['action']=='like':       # cards are filtered, but anybody can call the address directly
        await ai.guard(await r.app['db'].owned(r['user'],int(r.match_info['cid'])),int(data['target']))
    result=await r.app['db'].swipe(r['user'],int(r.match_info['cid']),int(data['target']),data['action'],await admin_flag(r),
                                   data.get('revive') is True)
    await send_request(r.app['bot'],r.app['db'],result,r.app['config'].public_url+'/?tab=deals')
    return response({'ok':True})

async def admin_ai(r):
    require_admin(r)
    db,ai=r.app['db'],r.app.get('moderator')
    return response({'enabled':ai is not None,'health':await ai.health() if ai else None,'paused':bool(ai and ai.client.paused),'queued':len(ai.queue) if ai else 0,
        'model':ai and ai.client.last_model,'error':ai and ai.client.last_error,
        'notes':[dict(x) for x in await db.ai_notes()],
        'verdicts':[{'key':x['key'],'allowed':x['allowed'],'post':x['post_title'],'channel':x['dni_title'],'dni':x['dni_words'],
                     'reason':x['reason'],'model':x['model'],'at':x['created_at'],'text':(x['promo_text'] or '')[:600]}
                    for x in await db.verdicts_journal()],
        'log':[dict(x) for x in await db.ai_log()]})

async def admin_ai_probe(r):
    require_admin(r)
    ai=r.app.get('moderator')
    if not ai: raise DomainError('Нейронка не подключена: задайте OPENROUTER_API_KEY.')
    ai.probe()
    return response({'ok':True})

async def admin_ai_chat(r):
    require_admin(r)
    ai=r.app.get('moderator')
    if not ai: raise DomainError('Нейронка не подключена: задайте OPENROUTER_API_KEY.')
    history=[{'role':m['role'],'content':str(m['content'])[:2000]} for m in (await r.json())['messages'][-12:]
             if m.get('role') in ('user','assistant')]
    if not history: raise ValueError()
    try:
        return response(await ai.talk(history))
    except AIError as e:
        raise DomainError('Модель не ответила: '+str(e)[:200])

async def admin_ai_note(r):
    require_admin(r)
    text=' '.join(str((await r.json())['text']).split())[:300]
    if not text: raise ValueError()
    await r.app['db'].add_note(text)
    return response({'ok':True})

async def admin_ai_forget(r):
    require_admin(r)
    await r.app['db'].delete_note(int(r.match_info['id']))
    return response({'ok':True})

async def admin_ai_allow(r):
    require_admin(r)
    d=await r.json()
    await r.app['db'].set_verdict(str(d['key']),d.get('allowed') is not False)
    return response({'ok':True})

async def admin_ai_recheck(r):
    require_admin(r)
    await r.app['db'].clear_verdicts()
    return response({'ok':True})

def image_type(data):
    """Only real raster pictures are shown: anything else would be a broken-image square on the card."""
    if data[:3]==b'\xff\xd8\xff': return 'image/jpeg'
    if data[:8]==b'\x89PNG\r\n\x1a\n': return 'image/png'
    if data[:4]==b'GIF8': return 'image/gif'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP': return 'image/webp'
    return None

async def photo(r):
    db,cid=r.app['db'],int(r.match_info['cid'])
    cache={'Cache-Control':'private, max-age=86400'}   # safe: the client's URL carries the picture's version
    own=await db.banner(cid)
    if own:
        return web.Response(body=own['data'],content_type=own['mime'],headers=cache)
    ch=await db.pool.fetchrow('SELECT promo_photo_id,promo_link FROM channels WHERE id=$1',cid)
    key=ch and (ch['promo_photo_id'] or ch['promo_link'])
    if not key:
        raise web.HTTPNotFound()
    if NO_PICTURE.get(key,0)>time.time(): raise web.HTTPNotFound()
    if key not in PHOTOS:
        if ch['promo_photo_id']:
            bot=r.app['bot']
            file=await bot.get_file(key)
            data=(await bot.download_file(file.file_path)).read()
        else:
            got=await fetch_image(key)   # link-preview banner of the post
            data=got[0] if got else b''
        kind=image_type(data)
        if not kind:
            log.warning('Channel %s: the post picture is not a raster image (%s bytes)',cid,len(data))
            NO_PICTURE[key]=time.time()+900
            if len(NO_PICTURE)>1000: NO_PICTURE.clear()
            raise web.HTTPNotFound()
        PHOTOS[key]=(data,kind)
        got=PHOTOS[key]
        keep_small(PHOTOS,40_000_000,lambda v:len(v[0]))
    else: got=PHOTOS[key]
    data,kind=got
    return web.Response(body=data,content_type=kind,headers=cache)

async def put_banner(r):
    data=await r.read()
    kind=image_type(data)
    if not kind or len(data)>900_000:
        raise DomainError('Нужна картинка JPG, PNG или WEBP до 900 КБ.')
    db,cid=r.app['db'],int(r.match_info['cid'])
    await db.set_banner(r['user'],cid,data,kind)
    return response(public(await db.owned(r['user'],cid),r['user']))

async def delete_banner(r):
    db,cid=r.app['db'],int(r.match_info['cid'])
    await db.set_banner(r['user'],cid,None,None)
    return response(public(await db.owned(r['user'],cid),r['user']))

async def admin_forget(r):
    require_admin(r)
    d=await r.json()
    cid=d.get('channel')
    await r.app['db'].forget(int(cid) if cid else None,d.get('bans') is True)
    return response({'ok':True})

async def one_emoji(bot,sticker):
    fid,kind=(sticker.file_id,'video') if sticker.is_video else (sticker.file_id,'img')
    if sticker.is_animated:   # .tgs needs a lottie player: use the static thumbnail instead
        if not sticker.thumbnail: return None
        fid,kind=sticker.thumbnail.file_id,'img'
    file=await bot.get_file(fid)
    data=(await bot.download_file(file.file_path)).read()
    mime='video/webm' if kind=='video' else (mimetypes.guess_type(file.file_path)[0] or 'image/webp')
    return {'t':kind,'u':f"data:{mime};base64,{base64.b64encode(data).decode()}"}

async def emoji(r):
    """Premium (custom) emoji of RT posts, so the original formatting can be shown."""
    ids=[str(x) for x in (await r.json())['ids']][:60]
    if not all(x.isdigit() for x in ids): raise ValueError()
    missing=[x for x in ids if x not in EMOJI]
    if missing:
        heavy(r)
        bot=r.app['bot']
        stickers=await bot.get_custom_emoji_stickers(custom_emoji_ids=missing)
        done=await asyncio.gather(*(one_emoji(bot,x) for x in stickers),return_exceptions=True)
        for st,res in zip(stickers,done):
            if isinstance(res,dict): EMOJI[st.custom_emoji_id]=res
    found={x:EMOJI[x] for x in ids if x in EMOJI}
    keep_small(EMOJI,30_000_000,lambda v:len(v['u']))
    return response(found)

def autopilot_view(ap):
    return {'mode':ap['mode'],'no_limit':ap['no_limit'],'enabled':ap['enabled'],'weekdays':list(ap['weekdays']),'time':ap['at_time'].strftime('%H:%M'),'tz':ap['tz'],
            'quota':ap['quota'],'gap':ap['gap_minutes'],'next_run':ap['next_run']}

async def get_autopilot(r):
    db,cid=r.app['db'],int(r.match_info['cid'])
    await db.owned(r['user'],cid)
    ap=await db.autopilot(cid)
    view=autopilot_view(ap) if ap else {'mode':'slots','no_limit':False,'enabled':False,'weekdays':[3],'time':'17:00','tz':None,'quota':5,'gap':30,'next_run':None}
    deals=await db.auto_deals(cid)
    view['taken']=(await db.auto_progress(ap))[0] if ap else 0
    owners=await db.owners(deals)
    ratings=await db.ratings([x['id'] for x in deals])
    view['ready']=[dict(public(x,r['user'],owners,ratings),deal_id=x['deal_id']) for x in deals if x['status']=='approved']
    view['waiting']=[dict(public(x,r['user'],owners,ratings),deal_id=x['deal_id']) for x in deals if x['status']=='pending']
    return response(view)

async def put_autopilot(r):
    d=await r.json()
    db,cid=r.app['db'],int(r.match_info['cid'])
    weekdays=sorted({int(x) for x in d['weekdays']})
    hh,mm=(int(x) for x in str(d['time']).split(':'))
    quota,gap,enabled=int(d['quota']),int(d['gap']),d['enabled']
    mode,no_limit=d.get('mode','slots'),d.get('no_limit',False)
    if mode not in ('slots','now') or type(no_limit) is not bool: raise ValueError()
    try:
        ZoneInfo(d['tz'])
    except (ZoneInfoNotFoundError,ValueError,TypeError):
        raise ValueError()
    if not weekdays or not all(0<=x<=6 for x in weekdays) or not 1<=quota<=50 or not 1<=gap<=1440 or type(enabled) is not bool:
        raise ValueError()
    at=dtime(hh,mm)
    now=await db.pool.fetchval('SELECT now()')
    before=await db.autopilot(cid)
    await db.save_autopilot(r['user'],cid,enabled,weekdays,at,d['tz'],quota,gap,next_slot(weekdays,at,d['tz'],now) if enabled and mode=='slots' else None,mode,no_limit)
    await db.pool.execute('UPDATE channels SET tz=$2 WHERE id=$1',cid,d['tz'])
    if before and before['enabled'] and before['mode']=='slots' and not (enabled and mode=='slots'):
        for deal,a,b,times in await db.release_auto(cid,now,gap):   # no slots any more: accepted partners go out right away
            await send_release(r.app['bot'],db,deal,a,b,times)
    if enabled:
        task=asyncio.create_task(r.app['autopilot'].tick(cid))   # start searching right now, not at the slot
        r.app['bg'].add(task);task.add_done_callback(r.app['bg'].discard)
    return await get_autopilot(r)

async def history(r):
    rows=await r.app['db'].history(r['user'],int(r.match_info['cid']),await admin_flag(r))
    return response(await pubs(r,rows))

async def deals(r):
    db=r.app['db']
    rows=await db.deals(r['user'])
    chans={x['id']:x for x in await db.pool.fetch('SELECT * FROM channels WHERE id=ANY($1)',
        list({i for d in rows for i in (d['channel_a_id'],d['channel_b_id'])}))}
    owners=await db.owners(list(chans.values()))
    ratings=await db.ratings(list(chans))
    posts={}
    for p in await db.pool.fetch('''SELECT q.deal_id,q.status,q.scheduled_publish_at,q.published_at,q.scheduled_delete_at,ch.title,
        q.removed_early_at
        FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id WHERE deal_id=ANY($1) ORDER BY q.id''',[d['id'] for d in rows]):
        posts.setdefault(p['deal_id'],[]).append({k:v for k,v in p.items() if k!='deal_id'})
    results=[]
    for d in rows:
        incoming=d['b_owner']==r['user']
        item={k:d[k] for k in ('id','status','a_title','b_title','a_duration','b_duration','created_at')}
        # partner = the other side of the deal; for incoming requests it is the candidate (channel A)
        item.update(cancellable=d['cancellable'],auto=d['auto'],queued=d['queued_at'] is not None,incoming=incoming,partner=public(chans[d['channel_a_id' if incoming else 'channel_b_id']],r['user'],owners,ratings),
                    mine=public(chans[d['channel_b_id' if incoming else 'channel_a_id']],r['user']),posts=posts.get(d['id'],[]))
        results.append(item)
    return response(results)

async def cancel_deal(r):
    return response({'ok':True,'was':await cancel_and_tell(r.app['bot'],r.app['db'],r['user'],int(r.match_info['did']))})

async def decision(r):
    data=await r.json()
    if type(data['accept']) is not bool: raise ValueError()
    at=None
    if data.get('at'):
        at=datetime.fromisoformat(str(data['at']).replace('Z','+00:00'))
        if at.tzinfo is None or at>datetime.now(timezone.utc)+timedelta(days=90): raise ValueError()
    did=int(r.match_info['did'])
    a,b,accepted,auto,times=await r.app['db'].decide(r['user'],did,data['accept'],await admin_flag(r),at)
    await send_decision(r.app['bot'],r.app['db'],did,a,b,accepted,auto,times,postponed=at is not None)
    when=None
    if accepted and not auto: when=when_text(times[b['id']],b['tz'])
    return response({'ok':True,'when':when,'auto':bool(auto)})

async def settings(r):
    d=await r.json()
    cid=int(r.match_info['cid'])
    db=r.app['db']
    channel=await db.owned(r['user'],cid)
    tags,dni,minimum,duration=check_rules(d)
    interval=int(d['interval'])
    if not 1<=interval<=1440 or type(d['active']) is not bool:
        raise ValueError()
    link=(d.get('post_link') or '').strip()
    if link or (d['active'] and not channel['is_active']): heavy(r)
    # Telegram round-trips are slow: only talk to it when switching the channel on or replacing the RT post
    if (d['active'] and not channel['is_active']) or link:
        chat,count=await inspect_channel(r.app['bot'],channel['tg_channel_id'],r['user'])
        await db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',cid,chat.title,chat.username,count)
    if link:
        ref,mid=parse_post_link(link)
        target=await r.app['bot'].get_chat(ref)
        if target.id!=channel['tg_channel_id']:
            raise DomainError('РТ-пост должен быть из этого же канала.')
        await db.set_promo(r['user'],cid,mid,await fetch_promo(r.app['bot'],r['user'],channel['tg_channel_id'],mid))
        fresh=await db.owned(r['user'],cid)
        if fresh['promo_changed_at']!=channel['promo_changed_at']: await notify_post_edited(r.app['bot'],db,fresh)
    if r.app.get('moderator') and sorted(dni)!=sorted(channel['dni_words']):
        r.app['moderator'].forget(cid)
    await db.update_settings(r['user'],cid,tags,dni,minimum,duration,interval,d['active'])
    if d.get('policy'):
        await db.set_policy(r['user'],cid,*parse_policy(d['policy']))
    if type(d.get('show_owner')) is bool:
        await db.pool.execute('UPDATE channels SET show_owner=$2 WHERE id=$1',cid,d['show_owner'])
    return response(public(await db.owned(r['user'],cid),r['user']))

async def put_policy(r):
    d=await r.json()
    cid=int(r.match_info['cid'])
    await r.app['db'].set_policy(r['user'],cid,*parse_policy(d))
    return response(public(await r.app['db'].owned(r['user'],cid),r['user']))

async def delete_channel(r):
    db=r.app['db']
    cid=int(r.match_info['cid'])
    await db.owned(r['user'],cid)
    until=await drop_channel(r.app['bot'],db,cid)
    return response({'ok':True,'keep_bot_until':until})

def require_admin(r):
    if r['user'] not in r.app['config'].admin_ids:
        raise DomainError('Только для администраторов.')

def person(u,uid):
    return {'id':uid,'name':' '.join(x for x in (u and u['first_name'],u and u['last_name']) if x) or None,'username':u and u['username']}

async def admin_overview(r):
    require_admin(r)
    channels,stats,banned=await r.app['db'].overview()
    rows=[]
    ratings=await r.app['db'].ratings([c['id'] for c in channels])
    for c in channels:
        d=public(c,r['user'],None,ratings)
        d.update(owner=person({'first_name':c['o_first'],'last_name':c['o_last'],'username':c['o_username']},c['owner_id']),
                 deals=c['deals_total'],reports=c['reports_total'],rt_text=(c['promo_text'] or '')[:160],rt_entities=[])
        rows.append(d)
    return response({'stats':dict(stats),'channels':rows,'banned':[person(b,b['user_id']) for b in banned]})

async def admin_delete_channel(r):
    require_admin(r)
    db=r.app['db']
    ch=await db.pool.fetchrow('SELECT * FROM channels WHERE id=$1 AND deleted_at IS NULL',int(r.match_info['cid']))
    if not ch: raise DomainError('Визитка не найдена.')
    await drop_channel(r.app['bot'],db,ch['id'])
    await notify(r.app['bot'],ch['owner_id'],await render(db,'b_req.admin_removed',channel=chan(ch)))
    return response({'ok':True})

async def admin_ban(r):
    require_admin(r)
    d=await r.json()
    uid,banned=int(d['user_id']),d['banned']
    if type(banned) is not bool or uid<=0: raise ValueError()
    if uid in r.app['config'].admin_ids: raise DomainError('Администратора заблокировать нельзя.')
    if banned: await ban_user(r.app['bot'],r.app['db'],r['user'],uid)
    else: await r.app['db'].ban(r['user'],uid,False)
    return response({'ok':True})

async def admin_excuse(r):
    require_admin(r)
    await r.app['db'].excuse(int((await r.json())['channel']))
    return response({'ok':True})

# ---------- wording: originals live in texts.json (Mini App) and bot_texts.json (chat), admins' versions in the database ----------
CATALOG=json.loads((STATIC/'texts.json').read_text('utf-8'))
VERSION=hashlib.md5(b''.join((STATIC/f).read_bytes() for f in ('app.js','style.css'))).hexdigest()[:10]

async def admin_texts(r):
    require_admin(r)
    db=r.app['db']
    return response({'groups':CATALOG['groups'],'bot_groups':BOT['groups'],'defaults':{**CATALOG['texts'],**BOT['texts']},
                     'changed':await db.ui_texts(),'entities':await db.ui_entities()})

async def admin_set_text(r):
    require_admin(r)
    d=await r.json()
    key,value=d['key'],d.get('value')
    db,bot=r.app['db'],key in BOT['texts']
    original=(BOT if bot else CATALOG)['texts'].get(key)
    if original is None: raise DomainError('Такого текста нет.')
    if value is not None:
        value=str(value).replace('\r\n','\n').strip()
        # typed in the app as plain text: premium emoji and bold of the untouched parts stay
        value=check(original,realign(await current(db,key),value) if bot else value)
    ents=getattr(value,'entities',[])
    await db.set_ui_text(r['user'],key,value,ents)
    return response({'key':key,'value':value or original,'changed':value is not None,'entities':ents})

async def admin_compose_text(r):
    """Premium emoji cannot be typed in the app, so the admin sends the new wording to the bot as a message."""
    require_admin(r)
    key=(await r.json())['key']
    if key not in BOT['texts']: raise DomainError('Такого текста нет.')
    bot,user=r.app['bot'],r['user']
    try:
        await bot.send_message(user,'Пришлите новый текст одним сообщением: можно с премиум-эмодзи, жирным, курсивом, цитатой и ссылками. '
            'Слова в фигурных скобках оставьте, вместо них подставятся данные. Сейчас текст такой, его можно скопировать и поправить ↓\n/cancel — отмена.')
        await send(bot.send_message,user,text=await current(r.app['db'],key))
    except TelegramForbiddenError:
        raise DomainError('Сначала нажмите /start в чате с ботом.')
    state=r.app['dp'].fsm.get_context(bot=bot,chat_id=user,user_id=user)
    await state.set_state(TextEdit.wait);await state.set_data({'key':key,'at':time.time()})
    return response({'ok':True})

def routes(app):
    app['limits']=Limits()
    app.router.add_get('/',index)
    app.router.add_static('/static/',STATIC)
    app.router.add_get('/api/me',me)
    app.router.add_post('/api/admin_mode',admin_mode)
    app.router.add_post('/api/prefs',prefs)
    app.router.add_post('/api/channels/{cid}/report',report)
    app.router.add_get('/api/channels',channels)
    app.router.add_post('/api/channels',create_channel)
    app.router.add_post('/api/connect',connect_start)
    app.router.add_get('/api/connect',connect_state)
    app.router.add_get('/api/channels/{cid}/candidates',candidates)
    app.router.add_get('/api/channels/{cid}/photo',photo)
    app.router.add_get('/api/channels/{cid}/history',history)
    app.router.add_post('/api/emoji',emoji)
    app.router.add_get('/api/channels/{cid}/autopilot',get_autopilot)
    app.router.add_put('/api/channels/{cid}/autopilot',put_autopilot)
    app.router.add_post('/api/channels/{cid}/swipe',swipe)
    app.router.add_put('/api/channels/{cid}',settings)
    app.router.add_delete('/api/channels/{cid}',delete_channel)
    app.router.add_get('/api/admin/overview',admin_overview)
    app.router.add_delete('/api/admin/channels/{cid}',admin_delete_channel)
    app.router.add_post('/api/admin/ban',admin_ban)
    app.router.add_get('/api/admin/ai',admin_ai)
    app.router.add_post('/api/admin/ai/chat',admin_ai_chat)
    app.router.add_post('/api/admin/ai/probe',admin_ai_probe)
    app.router.add_post('/api/admin/ai/notes',admin_ai_note)
    app.router.add_delete('/api/admin/ai/notes/{id}',admin_ai_forget)
    app.router.add_post('/api/admin/ai/allow',admin_ai_allow)
    app.router.add_post('/api/admin/ai/recheck',admin_ai_recheck)
    app.router.add_post('/api/admin/forget',admin_forget)
    app.router.add_put('/api/channels/{cid}/banner',put_banner)
    app.router.add_delete('/api/channels/{cid}/banner',delete_banner)
    app.router.add_put('/api/channels/{cid}/policy',put_policy)
    app.router.add_get('/api/deals',deals)
    app.router.add_post('/api/deals/{did}/decision',decision)
    app.router.add_post('/api/deals/{did}/cancel',cancel_deal)
    app.router.add_post('/api/admin/excuse',admin_excuse)
    app.router.add_get('/api/admin/texts',admin_texts)
    app.router.add_put('/api/admin/texts',admin_set_text)
    app.router.add_post('/api/admin/texts/compose',admin_compose_text)

async def index(r):
    """The page comes with its wording inside: no extra request and no flash of the original text."""
    texts=dict(CATALOG['texts'])
    try:
        texts.update((k,v) for k,v in (await r.app['db'].ui_texts()).items() if k in texts)
    except Exception:
        log.exception('Could not read the edited texts, showing the originals')
    data=json.dumps(texts,ensure_ascii=False).replace('<','\\u003c')   # nothing in a text can close the script tag
    page=(STATIC/'index.html').read_text('utf-8')
    page=re.sub(r'/static/(app\.js|style\.css)',lambda m:f'{m.group(0)}?v={VERSION}',page)   # a new release is never served from an old cache
    return web.Response(text=page.replace('/*TEXTS*/{}',data,1),content_type='text/html',headers={'Cache-Control':'no-store'})
