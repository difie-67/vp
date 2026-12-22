import logging
from datetime import timedelta
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter, TelegramBadRequest, TelegramForbiddenError
from telegram_service import tell, inspect_channel, post_alive, keyboard
from database import DomainError

log=logging.getLogger(__name__)

class Worker:
    def __init__(self,db,bot,mode):
        self.db=db
        self.bot=bot
        self.mode=mode

    async def report(self,c,job,message,kind='problems'):
        rows=await c.fetch('''SELECT DISTINCT owner_id FROM channels WHERE id IN
          (SELECT channel_a_id FROM vp_deals WHERE id=$1 UNION SELECT channel_b_id FROM vp_deals WHERE id=$1)''',job['deal_id'])
        for row in rows:
            await tell(self.bot,self.db,row['owner_id'],kind,f"ВП #{job['deal_id']}: {message}")

    async def settle(self,c,did):
        done=await c.fetchval('''UPDATE vp_deals SET status=CASE WHEN EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status='failed')
           THEN 'cancelled' ELSE 'completed' END, completed_at=now()
           WHERE id=$1 AND status='approved' AND NOT EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status NOT IN ('failed','deleted')) RETURNING status''',did)
        if done=='completed':
            names=await c.fetchrow('''SELECT a.title AS a,b.title AS b FROM vp_deals d JOIN channels a ON a.id=d.channel_a_id
                JOIN channels b ON b.id=d.channel_b_id WHERE d.id=$1''',did)
            await self.report(c,{'deal_id':did},f"«{names['a']}» ↔ «{names['b']}» завершён, оба поста отстояли срок и сняты.",'posts')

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
        await self.report(c,job,f"пост опубликован в «{job['title']}»: {link}",'posts')

    # ---------- is the partner's post still there? ----------
    async def watch(self):
        """Look at every live post about once in 15 minutes. One miss proves nothing: it has to repeat."""
        async with self.db.pool.acquire() as c:
            jobs=await c.fetch("""SELECT q.*,ch.tg_channel_id,ch.title,ch.owner_id FROM post_queue q
                JOIN channels ch ON ch.id=q.target_channel_id
                WHERE q.status='published' AND q.scheduled_delete_at>now()+interval '10 minutes'
                AND (q.checked_at IS NULL OR q.checked_at<now()-CASE WHEN q.missing_since IS NULL
                     THEN interval '15 minutes' ELSE interval '90 seconds' END)
                ORDER BY q.checked_at NULLS FIRST LIMIT 40""")
            for job in jobs:
                try:
                    alive=await post_alive(self.bot,job['tg_channel_id'],job['published_message_id'])
                except TelegramRetryAfter:
                    return
                if alive is False and job['missing_since']:
                    await self.removed_early(c,job)
                    continue
                await c.execute("""UPDATE post_queue SET checked_at=now(),
                    seen_at=CASE WHEN $2::boolean THEN now() ELSE seen_at END,
                    missing_since=CASE WHEN $2::boolean THEN NULL WHEN NOT $2::boolean THEN coalesce(missing_since,now())
                      ELSE missing_since END WHERE id=$1""",job['id'],alive)

    async def removed_early(self,c,job):
        """Confirmed: the channel dropped the partner's post before its time."""
        async with c.transaction():
            row=await c.fetchrow("""UPDATE post_queue SET status='failed',error='Removed before the deadline',
                removed_early_at=missing_since WHERE id=$1 AND status='published' RETURNING *""",job['id'])
            if not row: return
            await self.cancel_waiting(c,job['deal_id'])   # not published yet -> it will not be
        other=await c.fetchrow("""SELECT q.id,q.status,ch.owner_id,ch.title FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
            WHERE q.deal_id=$1 AND q.id<>$2""",job['deal_id'],job['id'])
        await self.settle(c,job['deal_id'])
        hours=max(0,(row['removed_early_at']-row['published_at']).total_seconds()/3600)
        lived=f"{hours:.0f} ч" if hours>=1 else 'меньше часа'
        await tell(self.bot,self.db,job['owner_id'],'problems',
            f"⚠️ Пост партнёра «{other['title']}» пропал из «{job['title']}» раньше срока: {lived} вместо {row['duration_hours']} ч. "
            "Это снижает надёжность канала. Если это ошибка, напишите администратору бота.")
        live=other['status']=='published'
        await tell(self.bot,self.db,other['owner_id'],'problems',
            f"⚠️ «{job['title']}» снял ваш пост раньше срока: {lived} вместо {row['duration_hours']} ч. Это отразится на его надёжности."
            +(' Можете сразу снять их пост у себя, на вашу надёжность это не повлияет.' if live else ' Их пост у вас не выйдет.' if other['status']=='failed' else ''),
            keyboard([('🗑 Снять их пост у меня',f"takedown:{other['id']}")]) if live else None)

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
            if 'not found' in str(e).lower():
                due=job['scheduled_delete_at']
                if job['missing_since'] and job['missing_since']<due-timedelta(minutes=30):
                    return await self.removed_early(c,job)
                if job['seen_at'] and job['seen_at']>due-timedelta(hours=1):   # was there almost to the end: fair enough
                    await c.execute("UPDATE post_queue SET status='deleted' WHERE id=$1",job['id'])
                    return await self.settle(c,job['deal_id'])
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
                await tell(self.bot,self.db,ch['owner_id'],'problems',f"«{ch['title']}» приостановлен. {e if isinstance(e,DomainError) else 'Проверьте права бота и настройки канала.'}")
            except TelegramAPIError:
                log.warning('Could not refresh channel %s',ch['id'])
            else:
                await self.db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',
                    ch['id'],chat.title,chat.username,count)
