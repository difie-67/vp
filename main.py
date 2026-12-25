import asyncio
import logging
import hmac
from aiohttp import web,ClientSession,ClientTimeout,ClientError
from aiogram import Bot,Dispatcher
from aiogram.types import Update,BotCommand,MenuButtonWebApp,WebAppInfo
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.storage.memory import MemoryStorage,SimpleEventIsolation
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from config import Config
from database import Database
from handlers.bot import router
from scheduler import Worker
from autopilot import Autopilot
from ai import OpenRouter,Moderator
from telegram_service import backfill_previews,backfill_owners
from web import api_auth,routes

logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log=logging.getLogger(__name__)

async def health(r):
    try:
        await asyncio.wait_for(r.app['db'].pool.fetchval('SELECT 1'),3)
        return web.json_response({'status':'ok'})
    except Exception:
        return web.json_response({'status':'unavailable'},status=503)

async def keep_awake(url):
    # Free Render stops a service after 15 minutes without inbound requests. A call to our own public address
    # goes out and comes back through Render's proxy, so it counts; localhost would not.
    try:
        async with ClientSession(timeout=ClientTimeout(total=30)) as http:
            async with http.get(url+'/health') as r:
                if r.status!=200: log.warning('Keep-awake ping: HTTP %s',r.status)
                return r.status
    except (ClientError,asyncio.TimeoutError) as e:
        log.warning('Keep-awake ping failed: %s',type(e).__name__)

async def webhook(r):
    config=r.app['config']
    if not hmac.compare_digest(r.headers.get('X-Telegram-Bot-Api-Secret-Token',''),config.webhook_secret):
        raise web.HTTPForbidden()
    try:
        update=Update.model_validate(await r.json(),context={'bot':r.app['bot']})
    except (ValueError,TypeError):
        raise web.HTTPBadRequest()
    try:
        await r.app['dp'].feed_update(
            r.app['bot'], update, config=config, db=r.app['db'], moderator=r.app.get('moderator')
        )
    except Exception:       # an error answer makes Telegram repeat the same update and hold up the next ones
        log.exception('Update %s failed',update.update_id)
    return web.Response(text='ok')

async def startup(app):
    config=app['config']
    db=await Database.connect(config.database_url)
    app['db']=db
    bot=app['bot']
    app['bot_username']=(await bot.get_me()).username
    await bot.set_my_commands([BotCommand(command='start',description='Открыть меню'),
          BotCommand(command='add',description='Добавить канал'),BotCommand(command='notify',description='Настроить уведомления'),
          BotCommand(command='cancel',description='Отменить действие')])
    try:     # the only way into the Mini App from the chat, so it has to be there; one set in BotFather is kept
        if (await bot.get_chat_menu_button()).type!='web_app':
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text='Приложение',web_app=WebAppInfo(url=config.public_url)))
    except TelegramAPIError:
        log.warning('Could not set the menu button')
    await bot.set_webhook(config.public_url+'/webhook',secret_token=config.webhook_secret,
                          allowed_updates=app['dp'].resolve_used_update_types(),max_connections=10)
    app['moderator']=None
    if config.openrouter_key:
        app['moderator']=Moderator(db,OpenRouter(config.openrouter_key,config.ai_model))
    app['worker']=worker=Worker(db,bot,config.post_mode,app['moderator'])
    scheduler=AsyncIOScheduler(timezone='UTC')
    scheduler.add_job(worker.tick,'interval',seconds=60,max_instances=1,coalesce=True,misfire_grace_time=60)
    scheduler.add_job(worker.watch,'interval',seconds=120,max_instances=1,coalesce=True)
    scheduler.add_job(worker.expire,'interval',minutes=10,max_instances=1,coalesce=True)
    scheduler.add_job(worker.refresh,'interval',minutes=10,max_instances=1,coalesce=True)
    app['autopilot']=Autopilot(db,bot,config.public_url+'/?tab=deals',config.admin_ids,app['moderator'])
    scheduler.add_job(app['autopilot'].tick,'interval',seconds=90,max_instances=1,coalesce=True)
    if config.keep_awake:   # every 5 minutes: two pings may fail in a row and the service still stays up
        scheduler.add_job(keep_awake,'interval',args=[config.public_url],minutes=5,max_instances=1,coalesce=True,misfire_grace_time=60)
    scheduler.start()
    app['scheduler']=scheduler
    app['startup_tick']=asyncio.create_task(worker.tick())
    async def backfills():
        await backfill_owners(db,bot)
        await backfill_previews(db,bot)
    app['backfill']=asyncio.create_task(backfills())

async def finish(app):
    if 'worker' in app:
        try: await asyncio.wait_for(app['worker'].stop(),15)
        except asyncio.TimeoutError: log.warning('The queue did not finish in time')

async def cleanup(app):
    if 'scheduler' in app:
        app['scheduler'].shutdown(wait=False)
    for name in ('startup_tick','backfill'):
        if name in app:
            app[name].cancel()
            await asyncio.gather(app[name],return_exceptions=True)
    await app['dp'].storage.close()
    await app['bot'].session.close()
    if 'db' in app: await app['db'].pool.close()

def build(config):
    app=web.Application(middlewares=[api_auth],client_max_size=1024**2)
    app['config']=config
    app['bg']=set()
    app['bot']=Bot(config.token)
    dp=Dispatcher(storage=MemoryStorage(),events_isolation=SimpleEventIsolation())
    dp.include_router(router)
    dp['dispatcher']=dp       # a handler that talks to somebody else than the sender needs their dialogue state
    app['dp']=dp
    app.router.add_get('/health',health)
    app.router.add_post('/webhook',webhook)
    routes(app)
    app.on_startup.append(startup)
    app.on_shutdown.append(finish)
    app.on_cleanup.append(cleanup)
    return app

if __name__=='__main__':
    config=Config.load()
    web.run_app(build(config),host='0.0.0.0',port=config.port,shutdown_timeout=5)   # the host gives 30 seconds in all

