import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
from pathlib import Path
from aiohttp import web
from database import DomainError
from auth import validate_init_data
from matching import parse_words
from linkpreview import fetch_image
from telegram_service import send_request,send_decision,inspect_channel,parse_post_link,fetch_promo,post_url
from aiogram.exceptions import TelegramAPIError,TelegramBadRequest

log=logging.getLogger(__name__)
STATIC=Path(__file__).with_name('static')

def response(value,status=200):
    return web.json_response(value,status=status,dumps=lambda v:json.dumps(v,default=str,ensure_ascii=False))

EMOJI={}   # custom emoji id -> {'t':'img'|'video','u':data URL}
PHOTOS={}  # file_id -> (bytes, content_type); small in-memory cache for card backgrounds

def public(ch,user=None):
    d={k:ch[k] for k in ('id','title','username','subs_count','tags','dni_words','min_subs','vp_duration_hours','post_interval_minutes','is_active')}
    pic=ch['promo_photo_id'] or ch['promo_link']
    ents=ch['promo_entities']
    d.update(rt_url=post_url(ch),rt_text=ch['promo_text'] or '',rt_media=ch['promo_media'],
             rt_entities=json.loads(ents) if isinstance(ents,str) else (ents or []),rt_synced=ents is not None,
             photo=hashlib.md5(pic.encode()).hexdigest()[:10] if pic else None,
             own=user is not None and ch['owner_id']==user)
    return d

async def admin_flag(r):
    """Admin mode = user is listed in ADMIN_IDS and switched the mode on: owners are not filtered."""
    return r['user'] in r.app['config'].admin_ids and await r.app['db'].admin_mode(r['user'])

def check_rules(d):
    tags,dni=parse_words(d['tags']),parse_words(d.get('dni') or '')
    minimum,duration=int(d['min_subs']),int(d['duration'])
    if not tags or any(len(x)>80 for x in tags+dni) or not 0<=minimum<=100_000_000 or duration not in (12,24):
        raise ValueError()
    return tags,dni,minimum,duration

@web.middleware
async def api_auth(req,handler):
    if not req.path.startswith('/api/'):
        return await handler(req)
    try:
        req['user']=validate_init_data(req.headers.get('X-Telegram-Init-Data',''),req.app['config'].token)
    except (ValueError,TypeError,KeyError):
        return response({'error':'Откройте приложение из Telegram заново.'},401)
    try:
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
    return response({'id':r['user'],'bot':r.app.get('bot_username'),'admin_available':r['user'] in cfg.admin_ids,
                     'admin_mode':await admin_flag(r)})

async def admin_mode(r):
    if r['user'] not in r.app['config'].admin_ids:
        raise DomainError('Админ-режим недоступен.')
    data=await r.json()
    if type(data['enabled']) is not bool: raise ValueError()
    await r.app['db'].set_admin_mode(r['user'],data['enabled'])
    return response({'admin_mode':data['enabled']})

async def channels(r):
    return response([public(x,r['user']) for x in await r.app['db'].channels(r['user'])])

async def create_channel(r):
    d=await r.json()
    tags,dni,minimum,duration=check_rules(d)
    ref,mid=parse_post_link(d['post_link'])
    bot,db=r.app['bot'],r.app['db']
    chat,count=await inspect_channel(bot,ref,r['user'])
    existing=await db.pool.fetchval('SELECT owner_id FROM channels WHERE tg_channel_id=$1',chat.id)
    if existing not in (None,r['user']):
        raise DomainError('Канал уже зарегистрирован другим администратором.')
    promo=await fetch_promo(bot,r['user'],chat.id,mid)
    cid=await db.register(r['user'],chat.id,chat.title,chat.username,count,tags,dni,minimum,duration,mid,promo=promo)
    return response({'id':cid})

async def candidates(r):
    rows=await r.app['db'].candidates(r['user'],int(r.match_info['cid']),await admin_flag(r))
    return response([public(x,r['user']) for x in rows])

async def swipe(r):
    data=await r.json()
    result=await r.app['db'].swipe(r['user'],int(r.match_info['cid']),int(data['target']),data['action'],await admin_flag(r),
                                   data.get('revive') is True)
    await send_request(r.app['bot'],result,r.app['config'].public_url+'/?tab=deals')
    return response({'ok':True})

async def photo(r):
    ch=await r.app['db'].pool.fetchrow('SELECT promo_photo_id,promo_link FROM channels WHERE id=$1',int(r.match_info['cid']))
    key=ch and (ch['promo_photo_id'] or ch['promo_link'])
    if not key:
        raise web.HTTPNotFound()
    if key not in PHOTOS:
        if ch['promo_photo_id']:
            bot=r.app['bot']
            file=await bot.get_file(key)
            buf=await bot.download_file(file.file_path)
            PHOTOS[key]=(buf.read(),mimetypes.guess_type(file.file_path)[0] or 'image/jpeg')
        else:
            got=await fetch_image(key)   # link-preview banner of the post
            if not got:
                raise web.HTTPNotFound()
            PHOTOS[key]=got
        while len(PHOTOS)>80: PHOTOS.pop(next(iter(PHOTOS)))
    data,kind=PHOTOS[key]
    return web.Response(body=data,content_type=kind,headers={'Cache-Control':'private, max-age=86400'})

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
        bot=r.app['bot']
        stickers=await bot.get_custom_emoji_stickers(custom_emoji_ids=missing)
        done=await asyncio.gather(*(one_emoji(bot,x) for x in stickers),return_exceptions=True)
        for st,res in zip(stickers,done):
            if isinstance(res,dict): EMOJI[st.custom_emoji_id]=res
        while len(EMOJI)>500: EMOJI.pop(next(iter(EMOJI)))
    return response({x:EMOJI[x] for x in ids if x in EMOJI})

async def history(r):
    rows=await r.app['db'].history(r['user'],int(r.match_info['cid']),await admin_flag(r))
    return response([public(x,r['user']) for x in rows])

async def deals(r):
    db=r.app['db']
    rows=await db.deals(r['user'])
    chans={x['id']:x for x in await db.pool.fetch('SELECT * FROM channels WHERE id=ANY($1)',
        list({i for d in rows for i in (d['channel_a_id'],d['channel_b_id'])}))}
    posts={}
    for p in await db.pool.fetch('''SELECT q.deal_id,q.status,q.scheduled_publish_at,q.published_at,q.scheduled_delete_at,ch.title
        FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id WHERE deal_id=ANY($1) ORDER BY q.id''',[d['id'] for d in rows]):
        posts.setdefault(p['deal_id'],[]).append({k:v for k,v in p.items() if k!='deal_id'})
    results=[]
    for d in rows:
        incoming=d['b_owner']==r['user']
        item={k:d[k] for k in ('id','status','a_title','b_title','a_duration','b_duration','created_at')}
        # partner = the other side of the deal; for incoming requests it is the candidate (channel A)
        item.update(incoming=incoming,partner=public(chans[d['channel_a_id' if incoming else 'channel_b_id']],r['user']),
                    mine=public(chans[d['channel_b_id' if incoming else 'channel_a_id']],r['user']),posts=posts.get(d['id'],[]))
        results.append(item)
    return response(results)

async def decision(r):
    data=await r.json()
    if type(data['accept']) is not bool: raise ValueError()
    a,b,accepted=await r.app['db'].decide(r['user'],int(r.match_info['did']),data['accept'],await admin_flag(r))
    await send_decision(r.app['bot'],a,b,accepted)
    return response({'ok':True})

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
    if d['active'] or link:
        chat,count=await inspect_channel(r.app['bot'],channel['tg_channel_id'],r['user'])
        await db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',cid,chat.title,chat.username,count)
    if link:
        ref,mid=parse_post_link(link)
        target=await r.app['bot'].get_chat(ref)
        if target.id!=channel['tg_channel_id']:
            raise DomainError('РТ-пост должен быть из этого же канала.')
        await db.set_promo(r['user'],cid,mid,await fetch_promo(r.app['bot'],r['user'],channel['tg_channel_id'],mid))
    await db.update_settings(r['user'],cid,tags,dni,minimum,duration,interval,d['active'])
    return response({'ok':True})

def routes(app):
    app.router.add_get('/',index)
    app.router.add_static('/static/',STATIC)
    app.router.add_get('/api/me',me)
    app.router.add_post('/api/admin_mode',admin_mode)
    app.router.add_get('/api/channels',channels)
    app.router.add_post('/api/channels',create_channel)
    app.router.add_get('/api/channels/{cid}/candidates',candidates)
    app.router.add_get('/api/channels/{cid}/photo',photo)
    app.router.add_get('/api/channels/{cid}/history',history)
    app.router.add_post('/api/emoji',emoji)
    app.router.add_post('/api/channels/{cid}/swipe',swipe)
    app.router.add_put('/api/channels/{cid}',settings)
    app.router.add_get('/api/deals',deals)
    app.router.add_post('/api/deals/{did}/decision',decision)

async def index(r):
    return web.FileResponse(STATIC/'index.html',headers={'Cache-Control':'no-store'})
