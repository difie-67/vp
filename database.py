import json
from pathlib import Path
from datetime import timedelta
import asyncpg
from matching import compatible
from schedule import next_allowed,policy_of

class DomainError(Exception):
    pass

# what a person can switch off, one by one
NOTIFY=('requests','decisions','posts','cancels','problems','autopilot','edits')
UNRELIABLE=70   # channels that kept fewer posts than this (percent) go to the end of the search

class Database:
    def __init__(self, pool):
        self.pool = pool
        self.banned=set()
        self.seen={}   # user_id -> last time the profile was written

    @classmethod
    async def connect(cls, dsn):
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=6, command_timeout=30)
        try:
            async with pool.acquire() as c, c.transaction():
                await c.execute('SELECT pg_advisory_xact_lock(81001)')
                await c.execute(Path(__file__).with_name('schema.sql').read_text())
        except Exception:
            await pool.close()
            raise
        db=cls(pool)
        db.banned={r['user_id'] for r in await pool.fetch('SELECT user_id FROM banned_users')}
        return db

    async def owned(self, user, channel_id, conn=None):
        row = await (conn or self.pool).fetchrow('SELECT * FROM channels WHERE id=$1 AND owner_id=$2 AND deleted_at IS NULL',channel_id,user)
        if not row:
            raise DomainError('Канал не найден или не принадлежит вам.')
        return row

    async def channels(self,user):
        return await self.pool.fetch('''SELECT c.*,coalesce(a.enabled,false) AS auto_enabled FROM channels c
            LEFT JOIN autopilot a ON a.channel_id=c.id WHERE c.owner_id=$1 AND c.deleted_at IS NULL ORDER BY c.id''',user)

    async def own_channels(self,user):
        """Does this person want their own channels to be offered to each other (a test with one account)?"""
        return bool(await self.pool.fetchval('SELECT admin_mode FROM user_prefs WHERE user_id=$1',user))

    async def set_own_channels(self,user,enabled):
        await self.pool.execute('''INSERT INTO user_prefs(user_id,admin_mode) VALUES($1,$2)
            ON CONFLICT(user_id) DO UPDATE SET admin_mode=EXCLUDED.admin_mode''',user,enabled)

    async def register(self,user,chat_id,title,username,subs,tags,dni,min_subs,duration,promo_id,promo=None):
        promo=promo or {}
        row = await self.pool.fetchrow('''
            INSERT INTO channels(owner_id,tg_channel_id,title,username,subs_count,tags,dni_words,min_subs,
               vp_duration_hours,promo_post_chat_id,promo_post_message_id,promo_text,promo_media,promo_photo_id,
               promo_entities,promo_link,promo_photo_uid)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$2,$10,$11,$12,$13,$14::jsonb,$15,$16)
            ON CONFLICT(tg_channel_id) DO UPDATE SET owner_id=EXCLUDED.owner_id,deleted_at=NULL,title=EXCLUDED.title,username=EXCLUDED.username,
               subs_count=EXCLUDED.subs_count,tags=EXCLUDED.tags,dni_words=EXCLUDED.dni_words,
               min_subs=EXCLUDED.min_subs,vp_duration_hours=EXCLUDED.vp_duration_hours,
               promo_post_message_id=EXCLUDED.promo_post_message_id,promo_text=EXCLUDED.promo_text,
               promo_media=EXCLUDED.promo_media,promo_photo_id=EXCLUDED.promo_photo_id,
               promo_entities=EXCLUDED.promo_entities,promo_link=EXCLUDED.promo_link,
               promo_photo_uid=EXCLUDED.promo_photo_uid,is_active=true,
               promo_changed_at=CASE WHEN channels.promo_entities IS NOT NULL AND (
                   channels.promo_post_message_id<>EXCLUDED.promo_post_message_id OR channels.promo_text IS DISTINCT FROM EXCLUDED.promo_text
                   OR channels.promo_media IS DISTINCT FROM EXCLUDED.promo_media OR channels.promo_link IS DISTINCT FROM EXCLUDED.promo_link
                   OR channels.promo_entities<>EXCLUDED.promo_entities OR channels.promo_photo_uid<>EXCLUDED.promo_photo_uid)
                 THEN now() ELSE channels.promo_changed_at END
            WHERE channels.owner_id=EXCLUDED.owner_id OR channels.deleted_at IS NOT NULL RETURNING id
            ''',user,chat_id,title,username,subs,tags,dni,min_subs,duration,promo_id,
            promo.get('text'),promo.get('media'),promo.get('photo_id'),
            json.dumps(promo.get('entities') or []),promo.get('link'),promo.get('photo_uid'))
        if not row:
            raise DomainError('Этот канал уже зарегистрирован другим администратором.')
        await self.follow_promo(row['id'])
        return row['id']

    async def follow_promo(self,cid):
        """The RT post was replaced: what is still in the queue goes out as the new one. Otherwise the old post could be
        rewritten unnoticed, because only edits of the current post are watched."""
        await self.pool.execute('''UPDATE post_queue q SET source_message_id=c.promo_post_message_id FROM channels c WHERE c.id=$1
            AND q.source_chat_id=c.promo_post_chat_id AND q.status='waiting_publish' AND q.source_message_id<>c.promo_post_message_id''',cid)

    async def set_promo(self,user,cid,message_id,promo):
        await self.owned(user,cid)
        await self.store_promo(cid,message_id,promo)

    async def store_promo(self,cid,message_id,promo):
        await self.pool.execute('''UPDATE channels SET promo_post_message_id=$2,promo_text=$3,promo_media=$4,
            promo_photo_id=$5,promo_entities=$6::jsonb,promo_link=$7,promo_photo_uid=$8,
            -- a really different post (not a re-read of the same one) gives refused pairs another chance
            promo_changed_at=CASE WHEN promo_entities IS NOT NULL AND (promo_post_message_id<>$2 OR promo_text IS DISTINCT FROM $3
                OR promo_media IS DISTINCT FROM $4 OR promo_link IS DISTINCT FROM $7 OR promo_entities<>$6::jsonb
                OR promo_photo_uid<>$8) THEN now() ELSE promo_changed_at END
            WHERE id=$1''',cid,message_id,promo.get('text'),
            promo.get('media'),promo.get('photo_id'),json.dumps(promo.get('entities') or []),promo.get('link'),promo.get('photo_uid'))
        await self.follow_promo(cid)

    async def update_settings(self,user,cid,tags,dni,min_subs,duration,interval,active):
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            await self.owned(user,cid,c)
            await c.execute('''UPDATE channels SET tags=$2,dni_words=$3,min_subs=$4,
                vp_duration_hours=$5,post_interval_minutes=$6,is_active=$7 WHERE id=$1''',
                cid,tags,dni,min_subs,duration,interval,active)

    async def eligible(self,c,a,b, ignore_swipe=False, admin=False, past=None):
        """`past` = (swipes, deals) of this pair when the caller has already read them."""
        if not compatible(a,b,admin):
            return False
        swipes=past[0] if past else await c.fetch("""SELECT * FROM swipes WHERE
            (from_channel_id=$1 AND to_channel_id=$2) OR
            (from_channel_id=$2 AND to_channel_id=$1)""",a['id'],b['id'])
        if any(s['action']=='ban' for s in swipes):
            return False
        previous=next((s for s in swipes if s['from_channel_id']==a['id']),None)
        deals=past[1] if past else await c.fetch("""SELECT *, completed_at > now()-interval '7 days' AND NOT forgotten AS cooling
          FROM vp_deals WHERE
          (channel_a_id=$1 AND channel_b_id=$2) OR (channel_a_id=$2 AND channel_b_id=$1)
          """,a['id'],b['id'])
        if any(d['status'] in ('pending','approved') or
               (d['status']=='completed' and d['cooling']) for d in deals):
            return False
        if previous and not ignore_swipe:
            # a new version of the refused post brings the pair back (only a ban is forever)
            def edited(ch):
                return ch['promo_changed_at'] is not None and ch['promo_changed_at']>previous['created_at']
            if edited(b) or (previous['action']=='like' and edited(a)):
                return True
            return previous['action']=='like' and any(
                d['status']=='completed' and d['completed_at'] >= previous['created_at']
                for d in deals)
        return True

    async def candidates(self,user,cid,admin=False,limit=100):
        async with self.pool.acquire() as c:
            a=await self.owned(user,cid,c)
            rows=await c.fetch('''SELECT * FROM channels WHERE is_active AND deleted_at IS NULL AND id<>$4 AND ($5 OR owner_id<>$1)
                AND subs_count >= $2 AND min_subs <= $3 ORDER BY id''',user,a['min_subs'],a['subs_count'],cid,admin)
            rated=await self.ratings([b['id'] for b in rows],c)
            def order(b):   # closest audience first; those who remove posts early go last
                score=rated.get(b['id'],{}).get('score')
                return score is not None and score<UNRELIABLE,abs(b['subs_count']-a['subs_count']),b['id']
            rows=sorted(rows,key=order)
            past={}                                    # the whole history of this channel in two queries
            for s in await c.fetch('SELECT * FROM swipes WHERE from_channel_id=$1 OR to_channel_id=$1',cid):
                past.setdefault(s['to_channel_id'] if s['from_channel_id']==cid else s['from_channel_id'],([],[]))[0].append(s)
            for d in await c.fetch("""SELECT *, completed_at > now()-interval '7 days' AND NOT forgotten AS cooling
                  FROM vp_deals WHERE channel_a_id=$1 OR channel_b_id=$1""",cid):
                past.setdefault(d['channel_b_id'] if d['channel_a_id']==cid else d['channel_a_id'],([],[]))[1].append(d)
            result=[]
            for b in rows:
                if await self.eligible(c,a,b,admin=admin,past=past.get(b['id'],([],[]))):
                    result.append(b)
                    if len(result)==limit: break
            return result

    async def history(self,user,cid,admin=False):
        """Candidates this channel skipped earlier and that could still be proposed."""
        async with self.pool.acquire() as c:
            a=await self.owned(user,cid,c)
            rows=await c.fetch('''SELECT b.* FROM swipes s JOIN channels b ON b.id=s.to_channel_id
                WHERE s.from_channel_id=$1 AND s.action='dislike' AND b.is_active ORDER BY s.created_at DESC LIMIT 80''',cid)
            return [b for b in rows if await self.eligible(c,a,b,ignore_swipe=True,admin=admin)][:40]

    async def swipe(self,user,cid,target,action,admin=False,revive=False,auto=False):
        if action not in ('like','dislike','ban'):
            raise DomainError('Неизвестное действие.')
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            a=await self.owned(user,cid,c)
            b=await c.fetchrow('SELECT * FROM channels WHERE id=$1',target)
            if revive:
                # only a plain skip may be taken back; a declined like or a ban stays final
                prev=await c.fetchval('SELECT action FROM swipes WHERE from_channel_id=$1 AND to_channel_id=$2',cid,target)
                if action!='like' or prev!='dislike':
                    raise DomainError('Вернуть можно только пропущенного кандидата.')
            if not b or not await self.eligible(c,a,b,ignore_swipe=revive,admin=admin):
                if b and await c.fetchval("SELECT EXISTS(SELECT 1 FROM vp_deals WHERE channel_a_id=$1 AND channel_b_id=$2 AND status='pending')",target,cid):
                    raise DomainError(f"«{b['title']}» уже предложил вам ВП. Ответьте в разделе «Заявки».")   # both pressed at once
                raise DomainError('Кандидат больше недоступен. Обновите поиск.')
            await c.execute('''INSERT INTO swipes(from_channel_id,to_channel_id,action) VALUES($1,$2,$3)
                ON CONFLICT(from_channel_id,to_channel_id) DO UPDATE SET action=EXCLUDED.action,created_at=now()''',cid,target,action)
            if action=='like':
                d=await c.fetchrow('INSERT INTO vp_deals(channel_a_id,channel_b_id,auto) VALUES($1,$2,$3) RETURNING *',cid,target,auto)
                return d,a,b
            return None

    async def deals(self,user):
        return await self.pool.fetch('''SELECT d.*, a.title AS a_title,b.title AS b_title,
            a.owner_id AS a_owner,b.owner_id AS b_owner,a.subs_count AS a_subs,b.subs_count AS b_subs,
            a.tags AS a_tags,a.dni_words AS a_dni,a.vp_duration_hours AS a_duration,
            b.vp_duration_hours AS b_duration,a.username AS a_username,b.username AS b_username,a.tg_channel_id AS a_tg,
            a.promo_post_message_id AS a_promo_mid,b.accept_mode AS b_accept_mode,
            (d.status='pending' AND a.owner_id=$1) OR (d.status='approved' AND NOT EXISTS(SELECT 1 FROM post_queue q
              WHERE q.deal_id=d.id AND q.status<>'waiting_publish')) AS cancellable
            FROM vp_deals d JOIN channels a ON a.id=d.channel_a_id JOIN channels b ON b.id=d.channel_b_id
            WHERE a.owner_id=$1 OR b.owner_id=$1 ORDER BY d.created_at DESC LIMIT 100''',user)

    async def queue_pair(self,c,did,a,b,base,pins=None,a_spacing=None):
        """Schedule both posts of a deal (A's post goes to B, B's post goes to A), neither before `base`.
        Every channel publishes at ITS OWN earliest allowed moment (its weekly window): if both may publish now
        they go out together, otherwise each waits for its own window. A time pinned by a person (postpone,
        autopilot slot) is kept as chosen and not moved by the window.
        Returns {channel_id: publish time}."""
        pins=pins or {}
        times={}
        for (target,spacing),source in zip(((a,a_spacing),(b,None)),(b,a)):
            pin=pins.get(target['id'])
            when=max(pin or base,base)
            gap=timedelta(minutes=spacing or target['post_interval_minutes'])
            # the first free place, not "after everything": one post postponed for a month must not hold up the others
            busy=[r['t'] for r in await c.fetch('''SELECT coalesce(published_at,scheduled_publish_at) AS t FROM post_queue
                WHERE target_channel_id=$1 AND status<>'failed' AND coalesce(published_at,scheduled_publish_at)>$2 ORDER BY 1''',
                target['id'],when-gap)]
            def free(t):
                for x in busy:
                    if abs(t-x)<gap: t=x+gap
                return t
            when=free(when)
            while not pin:
                allowed=next_allowed(policy_of(target),when)
                if allowed==when: break
                when=free(allowed)
            await c.execute('''INSERT INTO post_queue(deal_id,target_channel_id,source_chat_id,source_message_id,
                 duration_hours,scheduled_publish_at,spacing_minutes) VALUES($1,$2,$3,$4,$5,$6,$7)''',
                 did,target['id'],source['promo_post_chat_id'],source['promo_post_message_id'],
                 target['vp_duration_hours'],when,spacing)
            times[target['id']]=when
        await c.execute('UPDATE vp_deals SET queued_at=now() WHERE id=$1',did)
        return times

    async def decide(self,user,did,accept,admin=False,at=None):
        """-> (a, b, accepted, auto, times). `at` = postpone: B's post goes live exactly then, A's not earlier.
        Autopilot deals wait for the initiator's slot, so `times` holds only {'slot': next slot} for them."""
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            d=await c.fetchrow('SELECT * FROM vp_deals WHERE id=$1 FOR UPDATE',did)
            if not d or d['status']!='pending':
                raise DomainError('Заявка уже обработана или не найдена.')
            a=await c.fetchrow('SELECT * FROM channels WHERE id=$1',d['channel_a_id'])
            b=await self.owned(user,d['channel_b_id'],c)
            if not accept:
                await c.execute("UPDATE vp_deals SET status='cancelled',decided_at=now() WHERE id=$1",did)
                return a,b,False,d['auto'],None
            if not compatible(a,b,admin) or await c.fetchval('''SELECT EXISTS(SELECT 1 FROM swipes
                WHERE action='ban' AND ((from_channel_id=$1 AND to_channel_id=$2) OR
                 (from_channel_id=$2 AND to_channel_id=$1)))''',a['id'],b['id']):
                raise DomainError('Условия каналов изменились. Отклоните заявку.')
            now=await c.fetchval('SELECT now()')
            if at is not None and at<=now:
                raise DomainError('Выберите время в будущем.')
            if at is not None and b['accept_mode']=='window':
                raise DomainError('У канала включены разрешённые дни — публикация и так выйдет в ближайшее окно.')
            await c.execute("UPDATE vp_deals SET status='approved',decided_at=now(),postpone_until=$2 WHERE id=$1",did,at)
            slot=d['auto'] and await c.fetchrow('SELECT next_run FROM autopilot WHERE channel_id=$1 AND enabled AND mode=$2',a['id'],'slots')
            if slot:                 # no schedule or switched off meanwhile -> an ordinary deal, nobody would release it
                return a,b,True,True,{'slot':slot['next_run']}
            times=await self.queue_pair(c,did,a,b,at or now,{b['id']:at} if at else None)
            return a,b,True,False,times

    # ---------- autopilot ----------
    async def autopilot(self,cid):
        return await self.pool.fetchrow('SELECT * FROM autopilot WHERE channel_id=$1',cid)

    async def save_autopilot(self,user,cid,enabled,weekdays,at,tz,quota,gap,next_run,mode='slots',no_limit=False):
        """started_at = since when partners count towards the target of the mode without a schedule."""
        await self.owned(user,cid)
        await self.pool.execute('''INSERT INTO autopilot(channel_id,enabled,weekdays,at_time,tz,quota,gap_minutes,next_run,mode,no_limit,started_at)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,now()) ON CONFLICT(channel_id) DO UPDATE SET enabled=EXCLUDED.enabled,
            weekdays=EXCLUDED.weekdays,at_time=EXCLUDED.at_time,tz=EXCLUDED.tz,quota=EXCLUDED.quota,
            gap_minutes=EXCLUDED.gap_minutes,next_run=EXCLUDED.next_run,mode=EXCLUDED.mode,no_limit=EXCLUDED.no_limit,
            started_at=CASE WHEN autopilot.enabled AND EXCLUDED.enabled AND autopilot.mode=EXCLUDED.mode AND autopilot.no_limit=EXCLUDED.no_limit
              THEN autopilot.started_at ELSE now() END''',cid,enabled,weekdays,at,tz,quota,gap,next_run,mode,no_limit)

    async def auto_progress(self,ap):
        """-> (partners who accepted since the start, requests without an answer). A swap that fell through does not count."""
        return tuple(await self.pool.fetchrow('''SELECT count(*) FILTER (WHERE status<>'pending'),count(*) FILTER (WHERE status='pending')
            FROM vp_deals WHERE auto AND channel_a_id=$1 AND (status='pending' OR (status IN ('approved','completed')
              AND decided_at>=$2))''',ap['channel_id'],ap['started_at']))

    async def auto_deals(self,cid):
        """Autopilot deals of a channel still in play: waiting for an answer or accepted and waiting for the slot."""
        return await self.pool.fetch('''SELECT d.id AS deal_id,d.status,b.* FROM vp_deals d JOIN channels b ON b.id=d.channel_b_id
            WHERE d.auto AND d.channel_a_id=$1 AND (d.status='pending' OR (d.status='approved' AND d.queued_at IS NULL))
            ORDER BY d.decided_at NULLS LAST,d.id''',cid)

    async def release_auto(self,cid,slot,gap):
        """Slot time: queue every accepted autopilot deal. The initiator's own posts go out `gap` minutes apart
        at the slot; partners' posts follow their own windows (or the time they postponed to), never before the slot.
        -> [(deal, a, b, times)]"""
        out=[]
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            a=await c.fetchrow('SELECT * FROM channels WHERE id=$1',cid)
            deals=await c.fetch('''SELECT * FROM vp_deals WHERE auto AND channel_a_id=$1 AND status='approved'
                AND queued_at IS NULL ORDER BY decided_at,id FOR UPDATE''',cid)
            for k,d in enumerate(deals):
                b=await c.fetchrow('SELECT * FROM channels WHERE id=$1',d['channel_b_id'])
                mine=max(slot+timedelta(minutes=k*gap),d['postpone_until'] or slot)
                pins={a['id']:mine}
                if d['postpone_until']:
                    pins[b['id']]=max(d['postpone_until'],slot)
                times=await self.queue_pair(c,d['id'],a,b,max(slot,d['postpone_until'] or slot),pins,gap)
                out.append((d,a,b,times))
        return out

    # ---------- when foreign posts may appear in a channel ----------
    async def set_policy(self,user,cid,mode,days,t_from,t_to,tz):
        await self.owned(user,cid)
        await self.pool.execute('''UPDATE channels SET accept_mode=$2,window_days=$3,window_from=$4,window_to=$5,tz=$6,
            policy_set=true WHERE id=$1''',cid,mode,days,t_from,t_to,tz)

    # ---------- people, removal, bans ----------
    async def touch_user(self,user,username=None,first=None,last=None):
        """Remember who uses the bot (profile for the admin overview); written at most every 10 minutes per user."""
        import time
        if time.time()-self.seen.get(user,0)<600:
            return
        self.seen[user]=time.time()
        await self.pool.execute('''INSERT INTO users(user_id,username,first_name,last_name) VALUES($1,$2,$3,$4)
            ON CONFLICT(user_id) DO UPDATE SET username=EXCLUDED.username,first_name=EXCLUDED.first_name,
            last_name=EXCLUDED.last_name,last_seen=now()''',user,username,first,last)

    async def owners(self,rows):
        ids=list({r['owner_id'] for r in rows if r['show_owner']})
        if not ids: return {}
        return {u['user_id']:u for u in await self.pool.fetch('SELECT * FROM users WHERE user_id=ANY($1)',ids)}

    async def void(self,c,did,why):
        """One half of a swap will not happen -> neither does the other: what is waiting is dropped, what is already
        up comes down with the next tick. Nobody gets advertising for free."""
        await c.execute("UPDATE post_queue SET status='failed',error=$2 WHERE deal_id=$1 AND status='waiting_publish'",did,why)
        await c.execute("UPDATE post_queue SET scheduled_delete_at=now() WHERE deal_id=$1 AND status='published' AND scheduled_delete_at>now()",did)

    async def close_deals(self,c,cid,why):
        """Cancel everything not yet published for a channel."""
        await c.execute("UPDATE vp_deals SET status='cancelled',decided_at=now() WHERE status='pending' AND (channel_a_id=$1 OR channel_b_id=$1)",cid)
        for r in await c.fetch("""SELECT DISTINCT deal_id FROM post_queue WHERE status='waiting_publish'
            AND deal_id IN (SELECT id FROM vp_deals WHERE channel_a_id=$1 OR channel_b_id=$1)""",cid):
            await self.void(c,r['deal_id'],why)
        await c.execute("""UPDATE vp_deals d SET status='cancelled',completed_at=now() WHERE status='approved'
            AND (channel_a_id=$1 OR channel_b_id=$1) AND NOT EXISTS (SELECT 1 FROM post_queue q WHERE q.deal_id=d.id
            AND q.status IN ('waiting_publish','publishing','published'))""",cid)

    async def open_partners(self,cid):
        """Who loses a request or a planned publication if this channel disappears right now."""
        return await self.pool.fetch('''SELECT DISTINCT p.owner_id,p.title,p.username FROM vp_deals d
            JOIN channels me ON me.id=$1
            JOIN channels p ON p.id=CASE WHEN d.channel_a_id=$1 THEN d.channel_b_id ELSE d.channel_a_id END
            WHERE (d.channel_a_id=$1 OR d.channel_b_id=$1) AND p.owner_id<>me.owner_id AND p.deleted_at IS NULL
            AND (d.status='pending' OR (d.status='approved' AND (d.queued_at IS NULL OR EXISTS(
              SELECT 1 FROM post_queue q WHERE q.deal_id=d.id AND q.status='waiting_publish'))))''',cid)

    async def remove_channel(self,cid):
        """Unlink a channel: out of search, requests and autopilot closed. Posts already live elsewhere still get
        deleted on schedule. -> latest time a post of a partner is still due to be removed from this channel."""
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            await c.execute("UPDATE channels SET deleted_at=now(),is_active=false WHERE id=$1",cid)
            await c.execute("UPDATE autopilot SET enabled=false,next_run=NULL WHERE channel_id=$1",cid)
            await self.close_deals(c,cid,'Channel removed')
            await c.execute("DELETE FROM swipes WHERE action<>'ban' AND (from_channel_id=$1 OR to_channel_id=$1)",cid)
            await c.execute('DELETE FROM channel_banners WHERE channel_id=$1',cid)
            await c.execute('UPDATE channels SET banner_hash=NULL WHERE id=$1',cid)
            return await c.fetchval("SELECT max(scheduled_delete_at) FROM post_queue WHERE target_channel_id=$1 AND status='published'",cid)

    async def ban(self,admin,user,banned):
        if banned:
            await self.pool.execute('INSERT INTO banned_users(user_id,banned_by) VALUES($1,$2) ON CONFLICT DO NOTHING',user,admin)
            self.banned.add(user)
            for ch in await self.pool.fetch('SELECT id FROM channels WHERE owner_id=$1 AND deleted_at IS NULL',user):
                await self.remove_channel(ch['id'])
        else:
            await self.pool.execute('DELETE FROM banned_users WHERE user_id=$1',user)
            self.banned.discard(user)

    async def overview(self):
        """Everything registered, with who registered it (admin only)."""
        channels=await self.pool.fetch('''SELECT c.*,u.username AS o_username,u.first_name AS o_first,u.last_name AS o_last,
              coalesce(a.enabled,false) AS auto_enabled,
              (SELECT count(*) FROM vp_deals d WHERE d.channel_a_id=c.id OR d.channel_b_id=c.id) AS deals_total,
              (SELECT count(*) FROM reports r WHERE r.channel_id=c.id) AS reports_total
            FROM channels c LEFT JOIN users u ON u.user_id=c.owner_id LEFT JOIN autopilot a ON a.channel_id=c.id
            WHERE c.deleted_at IS NULL ORDER BY c.owner_id,c.id''')
        stats=await self.pool.fetchrow('''SELECT (SELECT count(*) FROM users) AS users,
            (SELECT count(DISTINCT owner_id) FROM channels WHERE deleted_at IS NULL) AS owners,
            (SELECT count(*) FROM channels WHERE deleted_at IS NULL) AS channels,
            (SELECT count(*) FROM channels WHERE deleted_at IS NULL AND is_active) AS active,
            (SELECT count(*) FROM vp_deals) AS deals,(SELECT count(*) FROM banned_users) AS banned''')
        banned=await self.pool.fetch('''SELECT b.user_id,u.username,u.first_name,u.last_name FROM banned_users b
            LEFT JOIN users u ON u.user_id=b.user_id ORDER BY b.banned_at DESC''')
        return channels,stats,banned

    # ---------- reports ----------
    async def add_report(self,cid,reporter):
        """-> (new?, reports on this channel, reports by this person). One report per person and channel."""
        if await self.pool.fetchval("SELECT count(*) FROM reports WHERE reporter_id=$1 AND created_at>now()-interval '1 day'",reporter)>=20:
            raise DomainError('Слишком много жалоб за сутки.')
        new=await self.pool.fetchval('INSERT INTO reports(channel_id,reporter_id) VALUES($1,$2) ON CONFLICT DO NOTHING RETURNING id',cid,reporter) is not None
        on=await self.pool.fetchval('SELECT count(*) FROM reports WHERE channel_id=$1',cid)
        by=await self.pool.fetchval('SELECT count(*) FROM reports WHERE reporter_id=$1',reporter)
        return new,on,by

    async def profile(self,user):
        return await self.pool.fetchrow('SELECT * FROM users WHERE user_id=$1',user)

    # ---------- notifications ----------
    async def notify_prefs(self,user):
        row=await self.pool.fetchrow('SELECT muted,notify_edits FROM user_prefs WHERE user_id=$1',user)
        return {k:(row['notify_edits'] if k=='edits' else k not in row['muted']) if row else True for k in NOTIFY}

    async def set_notify(self,user,kind,on):
        if kind not in NOTIFY:
            raise DomainError('Неизвестный вид уведомлений.')
        if kind=='edits':
            return await self.set_notify_edits(user,on)
        await self.pool.execute('''INSERT INTO user_prefs(user_id,muted) VALUES($1,CASE WHEN $3 THEN '{}'::text[] ELSE ARRAY[$2::text] END)
            ON CONFLICT(user_id) DO UPDATE SET muted=CASE WHEN $3 THEN array_remove(user_prefs.muted,$2::text)
              ELSE array_append(array_remove(user_prefs.muted,$2::text),$2::text) END''',user,kind,on)

    # ---------- reliability: how often a channel kept the partner's post to the end ----------
    async def ratings(self,ids,conn=None):
        """-> {channel_id: {'ok','broken','score'}} for channels that have hosted something of somebody else:
        swaps between one's own channels would be a free way to a perfect score."""
        if not ids: return {}
        rows=await (conn or self.pool).fetch('''SELECT q.target_channel_id AS id,count(*) FILTER (WHERE q.status='deleted') AS ok,
              count(*) FILTER (WHERE q.removed_early_at IS NOT NULL AND NOT q.excused) AS broken
            FROM post_queue q JOIN vp_deals d ON d.id=q.deal_id JOIN channels a ON a.id=d.channel_a_id JOIN channels b ON b.id=d.channel_b_id
            WHERE q.target_channel_id=ANY($1::bigint[]) AND a.owner_id<>b.owner_id GROUP BY 1''',list(ids))
        return {r['id']:{'ok':r['ok'],'broken':r['broken'],'score':100*r['ok']//(r['ok']+r['broken'])}
                for r in rows if r['ok']+r['broken']}

    async def rating(self,cid):
        return (await self.ratings([cid])).get(cid)

    async def excuse(self,cid):
        """Admin: the early removals recorded so far do not count (a mistake, an agreement of both sides)."""
        await self.pool.execute('UPDATE post_queue SET excused=true WHERE target_channel_id=$1 AND removed_early_at IS NOT NULL',cid)

    async def release_post(self,user,job_id):
        """The partner removed our post early: their post may leave our channel right away, without any penalty."""
        done=await self.pool.fetchval('''UPDATE post_queue q SET scheduled_delete_at=now() FROM channels c
            WHERE q.id=$1 AND c.id=q.target_channel_id AND c.owner_id=$2 AND q.status='published'
            AND EXISTS(SELECT 1 FROM post_queue o WHERE o.deal_id=q.deal_id AND o.id<>q.id
              AND (o.removed_early_at IS NOT NULL OR (o.access_lost_at IS NOT NULL AND o.status='published')))
            RETURNING q.id''',job_id,user)
        if not done:
            raise DomainError('Этот пост уже снят или снять его раньше срока нельзя.')

    # ---------- texts of the Mini App and of the bot edited by admins ----------
    async def ui_texts(self):
        return {r['key']:r['value'] for r in await self.pool.fetch('SELECT key,value FROM ui_texts')}

    async def ui_text(self,key):
        return await self.pool.fetchrow('SELECT value,entities::text AS entities FROM ui_texts WHERE key=$1',key)

    async def ui_entities(self):
        return {r['key']:json.loads(r['e']) for r in await self.pool.fetch('SELECT key,entities::text AS e FROM ui_texts WHERE entities IS NOT NULL')}

    async def set_ui_text(self,admin,key,value,entities=None):
        """None = back to the original wording."""
        if value is None:
            return await self.pool.execute('DELETE FROM ui_texts WHERE key=$1',key)
        await self.pool.execute('''INSERT INTO ui_texts(key,value,updated_by,entities) VALUES($1,$2,$3,$4::jsonb) ON CONFLICT(key)
            DO UPDATE SET value=EXCLUDED.value,entities=EXCLUDED.entities,updated_by=EXCLUDED.updated_by,updated_at=now()''',
            key,value,admin,json.dumps(entities) if entities else None)

    # ---------- edited RT posts ----------
    async def notify_edits(self,user):
        v=await self.pool.fetchval('SELECT notify_edits FROM user_prefs WHERE user_id=$1',user)
        return True if v is None else v

    async def set_notify_edits(self,user,on):
        await self.pool.execute('''INSERT INTO user_prefs(user_id,notify_edits) VALUES($1,$2)
            ON CONFLICT(user_id) DO UPDATE SET notify_edits=EXCLUDED.notify_edits''',user,on)

    async def edit_audience(self,cid):
        """Open deals of a channel whose RT post just changed: who should hear about it."""
        return await self.pool.fetch('''SELECT d.id AS deal_id,d.status,p.id AS partner_id,p.title AS partner_title,p.username AS partner_username,p.owner_id,
              d.channel_b_id=p.id AS acceptor,
              NOT EXISTS(SELECT 1 FROM post_queue q WHERE q.deal_id=d.id AND q.status IN ('publishing','published')) AS cancellable
            FROM vp_deals d JOIN channels p ON p.id=CASE WHEN d.channel_a_id=$1 THEN d.channel_b_id ELSE d.channel_a_id END
            WHERE (d.channel_a_id=$1 OR d.channel_b_id=$1) AND d.status IN ('pending','approved') AND p.deleted_at IS NULL''',cid)

    async def cancel_deal(self,user,did):
        """The requester may withdraw an unanswered request; either side may cancel an accepted deal until its
        first post has gone out. -> the deal as it was before."""
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            d=await c.fetchrow('SELECT * FROM vp_deals WHERE id=$1 FOR UPDATE',did)
            if not d or d['status'] not in ('pending','approved'):
                raise DomainError('ВП уже завершён или отменён.')
            mine={r['id'] for r in await c.fetch('SELECT id FROM channels WHERE id IN ($2,$3) AND owner_id=$1',user,d['channel_a_id'],d['channel_b_id'])}
            if not mine:
                raise DomainError('Это не ваш ВП.')
            if d['status']=='pending' and d['channel_a_id'] not in mine:
                raise DomainError('Входящую заявку можно принять или отклонить.')
            if await c.fetchval("SELECT EXISTS(SELECT 1 FROM post_queue WHERE deal_id=$1 AND status IN ('publishing','published'))",did):
                raise DomainError('Публикация уже началась — отменить нельзя.')
            await c.execute("UPDATE post_queue SET status='failed',error='Cancelled by owner' WHERE deal_id=$1 AND status='waiting_publish'",did)
            await c.execute("UPDATE vp_deals SET status='cancelled',completed_at=now() WHERE id=$1",did)
            if d['channel_a_id'] in mine:   # own change of mind = a skip: the pair stays reachable through "skipped earlier"
                await c.execute("""UPDATE swipes SET action='dislike',created_at=now() WHERE from_channel_id=$1 AND to_channel_id=$2
                    AND action='like'""",d['channel_a_id'],d['channel_b_id'])
            return d

    # ---------- AI moderation ----------
    async def verdicts(self,keys):
        if not keys: return {}
        return {r['key']:r['allowed'] for r in await self.pool.fetch('SELECT key,allowed FROM ai_verdicts WHERE key=ANY($1)',keys)}

    async def save_verdict(self,key,allowed,reason,model,post_channel,dni_channel):
        await self.pool.execute('''INSERT INTO ai_verdicts(key,allowed,reason,model,post_channel_id,dni_channel_id)
            VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(key) DO NOTHING''',key,allowed,reason,model,post_channel,dni_channel)

    async def verdicts_journal(self):
        return await self.pool.fetch('''SELECT v.key,v.allowed,v.reason,v.model,v.created_at,p.title AS post_title,
              d.title AS dni_title,d.dni_words,p.promo_text
            FROM ai_verdicts v JOIN channels p ON p.id=v.post_channel_id JOIN channels d ON d.id=v.dni_channel_id
            WHERE p.deleted_at IS NULL AND d.deleted_at IS NULL ORDER BY v.created_at DESC LIMIT 60''')

    async def set_verdict(self,key,allowed):
        await self.pool.execute("UPDATE ai_verdicts SET allowed=$2,model='admin' WHERE key=$1",key,allowed)

    async def clear_verdicts(self):
        await self.pool.execute('DELETE FROM ai_verdicts')

    async def add_ai_log(self,model,seconds,ok,note,reasoning,answer):
        await self.pool.execute('INSERT INTO ai_log(model,seconds,ok,note,reasoning,answer) VALUES($1,$2,$3,$4,$5,$6)',
                                model,seconds,ok,note,(reasoning or '')[:12000],(answer or '')[:6000])
        await self.pool.execute('DELETE FROM ai_log WHERE id NOT IN (SELECT id FROM ai_log ORDER BY id DESC LIMIT 60)')

    async def ai_log(self):
        return await self.pool.fetch('SELECT * FROM ai_log ORDER BY id DESC LIMIT 30')

    async def ai_recent(self):
        """Survives a restart, unlike what the process remembers. -> (latest attempts, latest success, attempts today)"""
        rows=await self.pool.fetch('SELECT ok,note,model,seconds,created_at FROM ai_log ORDER BY id DESC LIMIT 4')
        good=await self.pool.fetchrow('SELECT model,seconds,created_at FROM ai_log WHERE ok ORDER BY id DESC LIMIT 1')
        today=await self.pool.fetchval("SELECT count(*) FROM ai_log WHERE created_at>=date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'")
        return rows,good,today

    async def ai_models(self):
        """The latest result of every model in the last three days."""
        return await self.pool.fetch('''SELECT DISTINCT ON (model) model,ok,seconds,created_at FROM ai_log
            WHERE model IS NOT NULL AND created_at>now()-interval '3 days' ORDER BY model,created_at DESC''')

    async def ai_notes(self):
        return await self.pool.fetch('SELECT id,text FROM ai_notes ORDER BY id')

    async def add_note(self,text):
        if await self.pool.fetchval('SELECT count(*) FROM ai_notes')>=40:
            raise DomainError('В памятке уже 40 правил — удалите лишние.')
        await self.pool.execute('INSERT INTO ai_notes(text) VALUES($1)',text)
        await self.recheck_rejected()

    async def delete_note(self,note_id):
        await self.pool.execute('DELETE FROM ai_notes WHERE id=$1',note_id)

    async def recheck_rejected(self):
        """A new rule may clear what was rejected before: those get a second look, approvals are kept."""
        await self.pool.execute("DELETE FROM ai_verdicts WHERE NOT allowed")

    # ---------- admin: forget who refused whom ----------
    async def forget(self,cid=None,bans=False):
        """Clear skips, refusals and cooldowns (for one channel or all). Bans stay unless asked."""
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            await c.execute("""DELETE FROM swipes WHERE ($1::bigint IS NULL OR from_channel_id=$1 OR to_channel_id=$1)
                AND ($2 OR action<>'ban')""",cid,bans)
            await c.execute("""UPDATE vp_deals SET status='cancelled',decided_at=now() WHERE status='pending'
                AND ($1::bigint IS NULL OR channel_a_id=$1 OR channel_b_id=$1)""",cid)
            await c.execute("""UPDATE vp_deals SET forgotten=true WHERE status IN ('completed','cancelled')
                AND ($1::bigint IS NULL OR channel_a_id=$1 OR channel_b_id=$1)""",cid)

    async def set_banner(self,user,cid,data,mime):
        import hashlib
        await self.owned(user,cid)
        async with self.pool.acquire() as c,c.transaction():
            if data is None:
                await c.execute('DELETE FROM channel_banners WHERE channel_id=$1',cid)
            else:
                await c.execute('''INSERT INTO channel_banners(channel_id,data,mime) VALUES($1,$2,$3)
                    ON CONFLICT(channel_id) DO UPDATE SET data=EXCLUDED.data,mime=EXCLUDED.mime''',cid,data,mime)
            await c.execute('UPDATE channels SET banner_hash=$2 WHERE id=$1',cid,hashlib.md5(data).hexdigest()[:10] if data else None)

    async def banner(self,cid):
        return await self.pool.fetchrow('SELECT data,mime FROM channel_banners WHERE channel_id=$1',cid)
