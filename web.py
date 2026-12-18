import json
import logging
from pathlib import Path
from aiohttp import web
from database import DomainError
from auth import validate_init_data
from matching import parse_words
from telegram_service import send_request,send_decision,inspect_channel
from aiogram.exceptions import TelegramAPIError

log=logging.getLogger(__name__)
STATIC=Path(__file__).with_name('static')

def response(value,status=200):
    return web.json_response(value,status=status,dumps=lambda v:json.dumps(v,default=str,ensure_ascii=False))

def public(ch):
    return {k:ch[k] for k in ('id','title','username','subs_count','tags','dni_words','min_subs','vp_duration_hours','post_interval_minutes','is_active')}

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
    except TelegramAPIError:
        return response({'error':'Telegram не подтвердил права или доступ к каналу.'},409)
    except Exception:
        log.exception('API request failed')
        return response({'error':'Ошибка сервера. Попробуйте позже.'},500)

async def channels(r):
    return response([public(x) for x in await r.app['db'].channels(r['user'])])

async def candidates(r):
    return response([public(x) for x in await r.app['db'].candidates(r['user'],int(r.match_info['cid']))])

async def swipe(r):
    data=await r.json()
    result=await r.app['db'].swipe(r['user'],int(r.match_info['cid']),int(data['target']),data['action'])
    await send_request(r.app['bot'],result)
    return response({'ok':True})

async def deals(r):
    rows=await r.app['db'].deals(r['user'])
    results=[]
    for d in rows:
        item={k:d[k] for k in ('id','status','a_title','b_title','a_subs','a_tags','a_dni','a_duration','b_duration','created_at')}
        item['incoming']=d['b_owner']==r['user']
        item['posts']=[dict(x) for x in await r.app['db'].pool.fetch(
           'SELECT q.status,q.scheduled_publish_at,q.published_at,q.scheduled_delete_at,ch.title FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id WHERE deal_id=$1 ORDER BY q.id',d['id'])]
        results.append(item)
    return response(results)

async def decision(r):
    data=await r.json()
    if type(data['accept']) is not bool: raise ValueError()
    a,b,accepted=await r.app['db'].decide(r['user'],int(r.match_info['did']),data['accept'])
    await send_decision(r.app['bot'],a,b,accepted)
    return response({'ok':True})

async def settings(r):
    d=await r.json()
    cid=int(r.match_info['cid'])
    db=r.app['db']
    channel=await db.owned(r['user'],cid)
    tags,dni=parse_words(d['tags']),parse_words(d['dni'])
    minimum,duration,interval=int(d['min_subs']),int(d['duration']),int(d['interval'])
    if not tags or any(len(x)>80 for x in tags+dni) or not 0<=minimum<=100_000_000 or duration not in (12,24) or not 1<=interval<=1440 or type(d['active']) is not bool:
        raise ValueError()
    if d['active']:
        chat,count=await inspect_channel(r.app['bot'],channel['tg_channel_id'],r['user'])
        await db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',cid,chat.title,chat.username,count)
    await db.update_settings(r['user'],cid,tags,dni,minimum,duration,interval,d['active'])
    return response({'ok':True})

def routes(app):
    app.router.add_get('/',index)
    app.router.add_static('/static/',STATIC)
    app.router.add_get('/api/channels',channels)
    app.router.add_get('/api/channels/{cid}/candidates',candidates)
    app.router.add_post('/api/channels/{cid}/swipe',swipe)
    app.router.add_put('/api/channels/{cid}',settings)
    app.router.add_get('/api/deals',deals)
    app.router.add_post('/api/deals/{did}/decision',decision)

async def index(r):
    return web.FileResponse(STATIC/'index.html',headers={'Cache-Control':'no-store'})
