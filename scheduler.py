import logging
from datetime import timedelta
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter, TelegramBadRequest, TelegramForbiddenError
from telegram_service import notify, inspect_channel
from database import DomainError

log=logging.getLogger(__name__)

class Worker:
    def __init__(self,db,bot,mode):
        self.db=db
        self.bot=bot
        self.mode=mode

    async def report(self,c,job,message):
        rows=await c.fetch('''SELECT DISTINCT owner_id FROM channels WHERE id IN
          (SELECT channel_a_id FROM vp_deals WHERE id=$1 UNION SELECT channel_b_id FROM vp_deals WHERE id=$1)''',job['deal_id'])
        for row in rows:
            await notify(self.bot,row['owner_id'],f"ВП #{job['deal_id']}: {message}")

    async def settle(self,c,did):
        await c.execute('''UPDATE vp_deals SET status=CASE WHEN EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status='failed')
           THEN 'cancelled' ELSE 'completed' END, completed_at=now()
           WHERE id=$1 AND status='approved' AND NOT EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status NOT IN ('failed','deleted'))''',did)

    async def tick(self):
        async with self.db.pool.acquire() as c:
            if not await c.fetchval('SELECT pg_try_advisory_lock(81003)'):
                return
            try:
                # A crash between Telegram's send and DB commit is ambiguous.
                # Never resend an ambiguous publication automatically.
                stale=await c.fetch("""UPDATE post_queue SET status='failed',error='Publication result unknown after restart'
                  WHERE status='publishing' RETURNING *""")
                for job in stale:
                    await self.cancel_waiting(c,job['deal_id'])
                    await self.settle(c,job['deal_id'])
                    await self.report(c,job,'не удалось подтвердить публикацию после сбоя. Проверьте канал вручную.')
                for _ in range(50):
                    job=await c.fetchrow("""SELECT q.*, ch.tg_channel_id,ch.owner_id,ch.title,ch.username,
                       ch.post_interval_minutes FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
                       WHERE q.status='published' AND q.scheduled_delete_at<=now()
                       ORDER BY q.scheduled_delete_at LIMIT 1""")
                    if not job: break
                    await self.delete(c,job)
                for _ in range(50):
                    async with c.transaction():
                        await c.execute('SELECT pg_advisory_xact_lock(81002)')
                        job=await c.fetchrow("""SELECT q.*,ch.tg_channel_id,ch.owner_id,ch.title,ch.username,
                           ch.post_interval_minutes FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
                           WHERE q.status='waiting_publish' AND q.scheduled_publish_at<=now()
                           AND NOT EXISTS (SELECT 1 FROM channels src WHERE src.tg_channel_id=q.source_chat_id
                             AND src.mod_status='pending')   -- edited post still being checked
                           AND NOT EXISTS (SELECT 1 FROM post_queue p WHERE p.target_channel_id=q.target_channel_id
                             AND p.status='waiting_publish' AND (p.scheduled_publish_at,p.id)<(q.scheduled_publish_at,q.id))
                           AND NOT EXISTS (SELECT 1 FROM post_queue p WHERE p.target_channel_id=q.target_channel_id
                             AND p.published_at + make_interval(mins=>coalesce(q.spacing_minutes,ch.post_interval_minutes)) > now())
                           ORDER BY q.scheduled_publish_at,q.id LIMIT 1""")
                        if not job: break
                        await c.execute("UPDATE post_queue SET status='publishing',claimed_at=now() WHERE id=$1",job['id'])
                    await self.publish(c,job)
            finally:
                await c.execute('SELECT pg_advisory_unlock(81003)')

    async def cancel_waiting(self,c,did):
        await c.execute("""UPDATE post_queue SET status='failed',error='Counterpart publication failed'
          WHERE deal_id=$1 AND status='waiting_publish'""",did)

    async def publish(self,c,job):
        try:
            await inspect_channel(self.bot,job['tg_channel_id'],job['owner_id'])
            source_owner=await c.fetchval('SELECT owner_id FROM channels WHERE tg_channel_id=$1',job['source_chat_id'])
            if source_owner is None:
                raise DomainError('Source channel not found')
            await inspect_channel(self.bot,job['source_chat_id'],source_owner)
            method=self.bot.forward_message if self.mode=='forward' else self.bot.copy_message
            result=await method(chat_id=job['tg_channel_id'],from_chat_id=job['source_chat_id'],
                                message_id=job['source_message_id'])
        except TelegramRetryAfter as e:
            await c.execute("""UPDATE post_queue SET status='waiting_publish',
               scheduled_publish_at=now()+make_interval(secs=>$2) WHERE id=$1""",job['id'],float(e.retry_after))
            return
        except (TelegramAPIError,DomainError) as e:
            await c.execute("UPDATE post_queue SET status='failed',error=$2 WHERE id=$1",job['id'],str(e)[:500])
            await self.cancel_waiting(c,job['deal_id'])
            await self.settle(c,job['deal_id'])
            await self.report(c,job,f"ошибка публикации в «{job['title']}». Проверьте права бота и РТ-пост. При сетевой ошибке проверьте наличие поста вручную.")
            return
        await c.execute("""UPDATE post_queue SET status='published',published_at=now(),published_message_id=$2,
            scheduled_delete_at=now()+make_interval(hours=>duration_hours) WHERE id=$1""",job['id'],result.message_id)
        link=(f"https://t.me/{job['username']}/{result.message_id}" if job['username'] else
              f"https://t.me/c/{str(job['tg_channel_id']).removeprefix('-100')}/{result.message_id}")
        await self.report(c,job,f"пост опубликован в «{job['title']}»: {link}")

    async def delete(self,c,job):
        try:
            await self.bot.delete_message(job['tg_channel_id'],job['published_message_id'])
        except TelegramRetryAfter as e:
            await c.execute("UPDATE post_queue SET scheduled_delete_at=now()+make_interval(secs=>$2) WHERE id=$1",
                            job['id'],float(e.retry_after))
            return
        except TelegramAPIError as e:
            # Retry transport failures; permanent errors (including missing post) are terminal.
            from aiogram.exceptions import TelegramNetworkError, TelegramServerError
            if isinstance(e,(TelegramNetworkError,TelegramServerError)) and job['published_at']:
                if (await c.fetchval('SELECT now()')) < job['published_at']+timedelta(hours=47):
                    await c.execute("UPDATE post_queue SET scheduled_delete_at=now()+interval '2 minutes' WHERE id=$1",job['id'])
                    return
            await c.execute("UPDATE post_queue SET status='failed',error=$2 WHERE id=$1",job['id'],str(e)[:500])
            await self.report(c,job,f"не удалось удалить пост в «{job['title']}» (возможно, удалён вручную или изменились права). Требуется проверка.")
        else:
            await c.execute("UPDATE post_queue SET status='deleted' WHERE id=$1",job['id'])
        await self.settle(c,job['deal_id'])

    async def refresh(self):
        for ch in await self.db.pool.fetch('SELECT * FROM channels WHERE is_active'):
            try:
                chat,count=await inspect_channel(self.bot,ch['tg_channel_id'],ch['owner_id'])
            except (DomainError,TelegramBadRequest,TelegramForbiddenError) as e:
                await self.db.pool.execute('UPDATE channels SET is_active=false WHERE id=$1',ch['id'])
                await notify(self.bot,ch['owner_id'],f"«{ch['title']}» приостановлен. Проверьте права и настройки.")
            except TelegramAPIError:
                log.warning('Could not refresh channel %s',ch['id'])
            else:
                await self.db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',
                    ch['id'],chat.title,chat.username,count)
