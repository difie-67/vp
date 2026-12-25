import asyncio
import logging
from datetime import timedelta
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter, TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramServerError
from telegram_service import tell_text, inspect_channel, post_alive, keyboard, chan, chan_list
from database import DomainError
from schedule import next_allowed,policy_of
from texts import linked

log=logging.getLogger(__name__)
ANSWER_TTL=timedelta(days=3)   # an unanswered request closes itself after this

class Worker:
    def __init__(self,db,bot,mode,moderator=None):
        self.db=db
        self.bot=bot
        self.mode=mode
        self.moderator=moderator
        self.stopping=False
        self.idle=asyncio.Event();self.idle.set()

    async def stop(self):
        """Before a restart: finish the post in hand, take no new ones. A send cut in half is a post nobody will delete."""
        self.stopping=True
        await self.idle.wait()

    async def report(self,c,job,key,kind='problems',**values):
        rows=await c.fetch('''SELECT DISTINCT owner_id FROM channels WHERE id IN
          (SELECT channel_a_id FROM vp_deals WHERE id=$1 UNION SELECT channel_b_id FROM vp_deals WHERE id=$1)''',job['deal_id'])
        for row in rows:
            await tell_text(self.bot,self.db,row['owner_id'],kind,key,id=job['deal_id'],**values)

    async def settle(self,c,did):
        done=await c.fetchval('''UPDATE vp_deals SET status=CASE WHEN EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status='failed')
           THEN 'cancelled' ELSE 'completed' END, completed_at=now()
           WHERE id=$1 AND status='approved' AND NOT EXISTS(
           SELECT 1 FROM post_queue WHERE deal_id=$1 AND status NOT IN ('failed','deleted')) RETURNING status''',did)
        if done=='completed':
            names=await c.fetchrow('''SELECT a.title AS a,b.title AS b,a.username AS au,b.username AS bu FROM vp_deals d JOIN channels a ON a.id=d.channel_a_id
                JOIN channels b ON b.id=d.channel_b_id WHERE d.id=$1''',did)
            await self.report(c,{'deal_id':did},'b_post.done','posts',sender=chan(names,'a','au'),receiver=chan(names,'b','bu'))

    async def tick(self):
        async with self.db.pool.acquire() as c:
            if not await c.fetchval('SELECT pg_try_advisory_lock(81003)'):
                return
            self.idle.clear()
            try:
                # A crash between Telegram's send and DB commit is ambiguous.
                # Never resend an ambiguous publication automatically.
                await c.execute("UPDATE post_queue SET status='waiting_publish' WHERE status='publishing' AND unsent")
                stale=await c.fetch("""UPDATE post_queue SET status='failed',error='Publication result unknown after restart'
                  WHERE status='publishing' RETURNING *""")
                for job in stale:
                    await self.cancel_waiting(c,job['deal_id'])
                    await self.settle(c,job['deal_id'])
                    await self.report(c,job,'b_post.unsure')
                for _ in range(50):
                    job=await c.fetchrow("""SELECT q.*, ch.tg_channel_id,ch.owner_id,ch.title,ch.username,
                       ch.post_interval_minutes FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
                       WHERE q.status='published' AND q.scheduled_delete_at<=now()
                       ORDER BY q.scheduled_delete_at LIMIT 1""")
                    if not job or self.stopping: break
                    try:
                        await self.delete(c,job)
                    except Exception:              # one broken job must not hold up everybody else's deadlines
                        log.exception('Deleting job %s failed',job['id'])
                        await c.execute("UPDATE post_queue SET scheduled_delete_at=now()+interval '5 minutes' WHERE id=$1",job['id'])
                for _ in range(50):
                    if self.stopping: break
                    async with c.transaction():
                        await c.execute('SELECT pg_advisory_xact_lock(81002)')
                        job=await c.fetchrow("""SELECT q.*,ch.tg_channel_id,ch.owner_id,ch.title,ch.username,
                           ch.post_interval_minutes,ch.accept_mode,ch.window_days,ch.window_from,ch.window_to,ch.tz,now() AS now
                           FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
                           WHERE q.status='waiting_publish' AND q.scheduled_publish_at<=now()
                           AND NOT EXISTS (SELECT 1 FROM post_queue p WHERE p.target_channel_id=q.target_channel_id
                             AND p.status='waiting_publish' AND (p.scheduled_publish_at,p.id)<(q.scheduled_publish_at,q.id))
                           AND NOT EXISTS (SELECT 1 FROM post_queue p WHERE p.target_channel_id=q.target_channel_id
                             AND p.published_at + make_interval(mins=>coalesce(q.spacing_minutes,ch.post_interval_minutes)) > now())
                           ORDER BY q.scheduled_publish_at,q.id LIMIT 1""")
                        if not job: break
                        if job['spacing_minutes'] is None and job['now']-job['scheduled_publish_at']>timedelta(minutes=30):
                            later=next_allowed(policy_of(job),job['now'])      # the bot was down and the channel's hours are over
                            if later>job['now']:
                                await c.execute('UPDATE post_queue SET scheduled_publish_at=$2 WHERE id=$1',job['id'],later)
                                continue
                        await c.execute("UPDATE post_queue SET status='publishing',claimed_at=now(),unsent=true WHERE id=$1",job['id'])
                    await self.publish(c,job)
            finally:
                self.idle.set()
                await c.execute('SELECT pg_advisory_unlock(81003)')

    async def cancel_waiting(self,c,did):
        await c.execute("""UPDATE post_queue SET status='failed',error='Counterpart publication failed'
          WHERE deal_id=$1 AND status='waiting_publish'""",did)

    async def again(self,c,job,seconds):
        await c.execute("""UPDATE post_queue SET status='waiting_publish',attempts=attempts+1,
            scheduled_publish_at=now()+make_interval(secs=>$2) WHERE id=$1""",job['id'],float(seconds))

    async def swapped(self,c,job):
        """The post was edited after the partner had agreed. -> 'bad' (falls under their DNI now), 'wait' or None.
        No verdict within an hour: publish, the partner was told about the edit and had that hour to cancel."""
        if not self.moderator: return None
        src=await c.fetchrow('SELECT * FROM channels WHERE tg_channel_id=$1',job['source_chat_id'])
        dst=await c.fetchrow('SELECT * FROM channels WHERE id=$1',job['target_channel_id'])
        agreed=await c.fetchval('SELECT decided_at FROM vp_deals WHERE id=$1',job['deal_id'])
        changed=src and src['promo_changed_at']
        if not changed or not agreed or changed<=agreed: return None
        verdict=await self.moderator.verdict(src,dst)
        if verdict is None and job['now']-changed<timedelta(hours=1): return 'wait'
        return 'bad' if verdict is False else None

    async def publish(self,c,job):
        edited=await self.swapped(c,job)
        if edited=='wait': return await self.again(c,job,180)
        if edited=='bad':
            await c.execute("UPDATE post_queue SET status='failed',error='Edited post hits DNI' WHERE id=$1",job['id'])
            await self.db.void(c,job['deal_id'],'Counterpart publication failed')
            await self.settle(c,job['deal_id'])
            return await self.report(c,job,'b_post.changed',channel=chan(job))
        sending=False
        try:
            await inspect_channel(self.bot,job['tg_channel_id'],job['owner_id'])
            source_owner=await c.fetchval('SELECT owner_id FROM channels WHERE tg_channel_id=$1',job['source_chat_id'])
            if source_owner is None:
                raise DomainError('Source channel not found')
            await inspect_channel(self.bot,job['source_chat_id'],source_owner)
            await c.execute('UPDATE post_queue SET unsent=false WHERE id=$1',job['id']);sending=True
            method=self.bot.forward_message if self.mode=='forward' else self.bot.copy_message
            result=await method(chat_id=job['tg_channel_id'],from_chat_id=job['source_chat_id'],
                                message_id=job['source_message_id'])
        except TelegramRetryAfter as e:
            return await self.again(c,job,e.retry_after)
        except (TelegramAPIError,DomainError) as e:
            shaky=isinstance(e,(TelegramNetworkError,TelegramServerError))
            if shaky and not sending and job['attempts']<60:      # nothing was sent yet: safe to try again for two hours
                return await self.again(c,job,120)
            await c.execute("UPDATE post_queue SET status='failed',error=$2 WHERE id=$1",job['id'],str(e)[:500])
            if shaky and sending: await self.cancel_waiting(c,job['deal_id'])     # it may be up: people have to look
            else: await self.db.void(c,job['deal_id'],'Counterpart publication failed')
            await self.settle(c,job['deal_id'])
            await self.report(c,job,'b_post.unsure' if shaky and sending else 'b_post.failed',**({} if shaky and sending else {'channel':chan(job)}))
            return
        await c.execute("""UPDATE post_queue SET status='published',published_at=now(),published_message_id=$2,
            scheduled_delete_at=now()+make_interval(hours=>duration_hours) WHERE id=$1""",job['id'],result.message_id)
        link=(f"https://t.me/{job['username']}/{result.message_id}" if job['username'] else
              f"https://t.me/c/{str(job['tg_channel_id']).removeprefix('-100')}/{result.message_id}")
        await self.report(c,job,'b_post.published','posts',channel=chan(job),link=linked('посмотреть',link))

    # ---------- is the partner's post still there? ----------
    async def watch(self):
        """Look at every live post about once in 15 minutes. One miss proves nothing: it has to repeat."""
        async with self.db.pool.acquire() as c:
            jobs=await c.fetch("""SELECT q.*,ch.tg_channel_id,ch.title,ch.username,ch.owner_id FROM post_queue q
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
                if alive is None and not job['access_lost_at']: await self.access_lost(c,job)
                if alive and job['access_lost_at']: await c.execute('UPDATE post_queue SET access_lost_at=NULL WHERE id=$1',job['id'])
                if alive is False and job['missing_since']:
                    await self.removed_early(c,job)
                    continue
                await c.execute("""UPDATE post_queue SET checked_at=now(),
                    seen_at=CASE WHEN $2::boolean THEN now() ELSE seen_at END,
                    missing_since=CASE WHEN $2::boolean THEN NULL WHEN NOT $2::boolean THEN coalesce(missing_since,now())
                      ELSE missing_since END WHERE id=$1""",job['id'],alive)

    async def access_lost(self,c,job):
        """The host threw the bot out, so its promise cannot be checked: the partner may take the other post down."""
        try:
            await inspect_channel(self.bot,job['tg_channel_id'],job['owner_id']);return
        except (DomainError,TelegramBadRequest,TelegramForbiddenError): pass
        except TelegramAPIError: return
        await c.execute('UPDATE post_queue SET access_lost_at=now() WHERE id=$1',job['id'])
        other=await c.fetchrow("""SELECT q.id,ch.owner_id FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
            WHERE q.deal_id=$1 AND q.id<>$2 AND q.status='published'""",job['deal_id'],job['id'])
        await tell_text(self.bot,self.db,job['owner_id'],'problems','b_early.restore',channel=chan(job))
        if other:
            await tell_text(self.bot,self.db,other['owner_id'],'problems','b_early.no_access',
                keyboard([('🗑 Снять их пост у меня',f"takedown:{other['id']}")]),partner=chan(job))

    async def removed_early(self,c,job):
        """Confirmed: the channel dropped the partner's post before its time."""
        async with c.transaction():
            row=await c.fetchrow("""UPDATE post_queue SET status='failed',error='Removed before the deadline',
                removed_early_at=missing_since WHERE id=$1 AND status='published' RETURNING *""",job['id'])
            if not row: return
            await self.cancel_waiting(c,job['deal_id'])   # not published yet -> it will not be
        other=await c.fetchrow("""SELECT q.id,q.status,ch.owner_id,ch.title,ch.username FROM post_queue q JOIN channels ch ON ch.id=q.target_channel_id
            WHERE q.deal_id=$1 AND q.id<>$2""",job['deal_id'],job['id'])
        await self.settle(c,job['deal_id'])
        hours=max(0,(row['removed_early_at']-row['published_at']).total_seconds()/3600)
        lived=f"{hours:.0f} ч" if hours>=1 else 'меньше часа'
        spent=dict(lived=lived,hours=row['duration_hours'])
        await tell_text(self.bot,self.db,job['owner_id'],'problems','b_early.yours',partner=chan(other),channel=chan(job),**spent)
        key={'published':'b_early.theirs_live','failed':'b_early.theirs_unpublished'}.get(other['status'],'b_early.theirs')
        await tell_text(self.bot,self.db,other['owner_id'],'problems',key,
            keyboard([('🗑 Снять их пост у меня',f"takedown:{other['id']}")]) if other['status']=='published' else None,partner=chan(job),**spent)

    async def never_returned(self,c,job,error):
        """The deadline came and the bot still cannot reach the host channel: counts as an early removal."""
        await c.execute("UPDATE post_queue SET status='failed',error=$2,removed_early_at=access_lost_at WHERE id=$1",job['id'],error[:500])
        await self.settle(c,job['deal_id'])
        partner=await c.fetchrow('SELECT owner_id,title,username FROM channels WHERE tg_channel_id=$1',job['source_chat_id'])
        await tell_text(self.bot,self.db,job['owner_id'],'problems','b_early.not_restored',channel=chan(job),partner=chan(partner))
        await tell_text(self.bot,self.db,partner['owner_id'],'problems','b_early.partner_not_restored',partner=chan(job))

    async def expire(self):
        """Requests nobody answered in time are closed, the sender gets one message per channel. Those of a running
        autopilot are left to the autopilot: it reports them itself and looks for others."""
        async with self.db.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            rows=await c.fetch("""UPDATE vp_deals d SET status='cancelled',decided_at=now() FROM channels a,channels b
                WHERE d.status='pending' AND d.created_at<now()-$1::interval AND a.id=d.channel_a_id AND b.id=d.channel_b_id
                AND NOT (d.auto AND a.is_active AND EXISTS(SELECT 1 FROM autopilot p WHERE p.channel_id=a.id AND p.enabled))
                RETURNING a.id,a.owner_id,a.title,a.username,b.id AS partner_id,b.title AS partner,b.username AS partner_username""",ANSWER_TTL)
            for r in rows:      # like an own withdrawal: the pair stays reachable through "skipped earlier"
                await c.execute("UPDATE swipes SET action='dislike',created_at=now() WHERE from_channel_id=$1 AND to_channel_id=$2 AND action='like'",r['id'],r['partner_id'])
        mine={}
        for r in rows: mine.setdefault(r['id'],[]).append(r)
        for rows in mine.values():
            await tell_text(self.bot,self.db,rows[0]['owner_id'],'decisions','b_req.expired',channel=chan(rows[0]),
                            names=chan_list(rows,'partner','partner_username'))

    async def delete(self,c,job):
        try:
            await self.bot.delete_message(job['tg_channel_id'],job['published_message_id'])
        except TelegramRetryAfter as e:
            await c.execute("UPDATE post_queue SET scheduled_delete_at=now()+make_interval(secs=>$2) WHERE id=$1",
                            job['id'],float(e.retry_after))
            return
        except TelegramAPIError as e:
            # Retry transport failures; permanent errors (including missing post) are terminal.
            if isinstance(e,(TelegramNetworkError,TelegramServerError)) and job['published_at']:
                if (await c.fetchval('SELECT now()')) < job['published_at']+timedelta(days=7):   # channel admins may delete posts of any age
                    await c.execute("UPDATE post_queue SET scheduled_delete_at=now()+interval '2 minutes' WHERE id=$1",job['id'])
                    return
            if job['access_lost_at'] and job['access_lost_at']<job['scheduled_delete_at']-timedelta(hours=1):
                return await self.never_returned(c,job,str(e))
            if 'not found' in str(e).lower():
                due=job['scheduled_delete_at']
                if job['missing_since'] and job['missing_since']<due-timedelta(minutes=30):
                    return await self.removed_early(c,job)
                if job['seen_at'] and job['seen_at']>due-timedelta(hours=1):   # was there almost to the end: fair enough
                    await c.execute("UPDATE post_queue SET status='deleted' WHERE id=$1",job['id'])
                    return await self.settle(c,job['deal_id'])
            await c.execute("UPDATE post_queue SET status='failed',error=$2 WHERE id=$1",job['id'],str(e)[:500])
            await self.report(c,job,'b_post.not_deleted',channel=chan(job))
        else:
            await c.execute("UPDATE post_queue SET status='deleted' WHERE id=$1",job['id'])
        await self.settle(c,job['deal_id'])

    async def refresh(self):
        for ch in await self.db.pool.fetch('SELECT * FROM channels WHERE is_active'):
            try:
                chat,count=await inspect_channel(self.bot,ch['tg_channel_id'],ch['owner_id'])
            except (DomainError,TelegramBadRequest,TelegramForbiddenError) as e:
                await self.db.pool.execute('UPDATE channels SET is_active=false WHERE id=$1',ch['id'])
                await tell_text(self.bot,self.db,ch['owner_id'],'problems','b_post.paused',channel=chan(ch),
                                reason=str(e) if isinstance(e,DomainError) else 'Проверьте права бота и настройки канала.')
            except TelegramAPIError:
                log.warning('Could not refresh channel %s',ch['id'])
            else:
                await self.db.pool.execute('UPDATE channels SET title=$2,username=$3,subs_count=$4 WHERE id=$1',
                    ch['id'],chat.title,chat.username,count)
