import json
from pathlib import Path
from datetime import timedelta
import asyncpg
from matching import compatible
from schedule import next_allowed,policy_of

class DomainError(Exception):
    pass

class Database:
    def __init__(self, pool):
        self.pool = pool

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
        return cls(pool)

    async def owned(self, user, channel_id, conn=None):
        row = await (conn or self.pool).fetchrow('SELECT * FROM channels WHERE id=$1 AND owner_id=$2',channel_id,user)
        if not row:
            raise DomainError('Канал не найден или не принадлежит вам.')
        return row

    async def channels(self,user):
        return await self.pool.fetch('''SELECT c.*,coalesce(a.enabled,false) AS auto_enabled FROM channels c
            LEFT JOIN autopilot a ON a.channel_id=c.id WHERE c.owner_id=$1 ORDER BY c.id''',user)

    async def admin_mode(self,user):
        return bool(await self.pool.fetchval('SELECT admin_mode FROM user_prefs WHERE user_id=$1',user))

    async def set_admin_mode(self,user,enabled):
        await self.pool.execute('''INSERT INTO user_prefs(user_id,admin_mode) VALUES($1,$2)
            ON CONFLICT(user_id) DO UPDATE SET admin_mode=EXCLUDED.admin_mode''',user,enabled)

    async def register(self,user,chat_id,title,username,subs,tags,dni,min_subs,duration,promo_id,promo=None):
        promo=promo or {}
        row = await self.pool.fetchrow('''
            INSERT INTO channels(owner_id,tg_channel_id,title,username,subs_count,tags,dni_words,min_subs,
               vp_duration_hours,promo_post_chat_id,promo_post_message_id,promo_text,promo_media,promo_photo_id,
               promo_entities,promo_link)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$2,$10,$11,$12,$13,$14::jsonb,$15)
            ON CONFLICT(tg_channel_id) DO UPDATE SET title=EXCLUDED.title,username=EXCLUDED.username,
               subs_count=EXCLUDED.subs_count,tags=EXCLUDED.tags,dni_words=EXCLUDED.dni_words,
               min_subs=EXCLUDED.min_subs,vp_duration_hours=EXCLUDED.vp_duration_hours,
               promo_post_message_id=EXCLUDED.promo_post_message_id,promo_text=EXCLUDED.promo_text,
               promo_media=EXCLUDED.promo_media,promo_photo_id=EXCLUDED.promo_photo_id,
               promo_entities=EXCLUDED.promo_entities,promo_link=EXCLUDED.promo_link,is_active=true
            WHERE channels.owner_id=EXCLUDED.owner_id RETURNING id
            ''',user,chat_id,title,username,subs,tags,dni,min_subs,duration,promo_id,
            promo.get('text'),promo.get('media'),promo.get('photo_id'),
            json.dumps(promo.get('entities') or []),promo.get('link'))
        if not row:
            raise DomainError('Этот канал уже зарегистрирован другим администратором.')
        return row['id']

    async def set_promo(self,user,cid,message_id,promo):
        await self.owned(user,cid)
        await self.store_promo(cid,message_id,promo)

    async def store_promo(self,cid,message_id,promo):
        await self.pool.execute('''UPDATE channels SET promo_post_message_id=$2,promo_text=$3,promo_media=$4,
            promo_photo_id=$5,promo_entities=$6::jsonb,promo_link=$7 WHERE id=$1''',cid,message_id,promo.get('text'),
            promo.get('media'),promo.get('photo_id'),json.dumps(promo.get('entities') or []),promo.get('link'))

    async def update_settings(self,user,cid,tags,dni,min_subs,duration,interval,active):
        async with self.pool.acquire() as c,c.transaction():
            await c.execute('SELECT pg_advisory_xact_lock(81002)')
            await self.owned(user,cid,c)
            await c.execute('''UPDATE channels SET tags=$2,dni_words=$3,min_subs=$4,
                vp_duration_hours=$5,post_interval_minutes=$6,is_active=$7 WHERE id=$1''',
                cid,tags,dni,min_subs,duration,interval,active)

    async def eligible(self,c,a,b, ignore_swipe=False, admin=False):
        if not compatible(a,b,admin):
            return False
        swipes=await c.fetch("""SELECT * FROM swipes WHERE
            (from_channel_id=$1 AND to_channel_id=$2) OR
            (from_channel_id=$2 AND to_channel_id=$1)""",a['id'],b['id'])
        if any(s['action']=='ban' for s in swipes):
            return False
        previous=next((s for s in swipes if s['from_channel_id']==a['id']),None)
        deals=await c.fetch("""SELECT *, completed_at > now()-interval '7 days' AS cooling
          FROM vp_deals WHERE
          (channel_a_id=$1 AND channel_b_id=$2) OR (channel_a_id=$2 AND channel_b_id=$1)
          """,a['id'],b['id'])
        if any(d['status'] in ('pending','approved') or
               (d['status']=='completed' and d['cooling']) for d in deals):
            return False
        if previous and not ignore_swipe:
            return previous['action']=='like' and any(
                d['status']=='completed' and d['completed_at'] >= previous['created_at']
                for d in deals)
        return True

    async def candidates(self,user,cid,admin=False):
        async with self.pool.acquire() as c:
            a=await self.owned(user,cid,c)
            rows=await c.fetch('''SELECT * FROM channels WHERE is_active AND id<>$4 AND ($5 OR owner_id<>$1)
                AND subs_count >= $2 AND min_subs <= $3 ORDER BY id''',user,a['min_subs'],a['subs_count'],cid,admin)
            rows=sorted(rows,key=lambda b:(-len(set(a['tags']) & set(b['tags'])),b['id']))
            result=[]
            for b in rows:
                if await self.eligible(c,a,b,admin=admin):
                    result.append(b)
                    if len(result)==30: break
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
            b.vp_duration_hours AS b_duration,a.username AS a_username,a.tg_channel_id AS a_tg,
            a.promo_post_message_id AS a_promo_mid
            FROM vp_deals d JOIN channels a ON a.id=d.channel_a_id JOIN channels b ON b.id=d.channel_b_id
            WHERE a.owner_id=$1 OR b.owner_id=$1 ORDER BY d.created_at DESC LIMIT 100''',user)

    async def queue_pair(self,c,did,a,b,base,pins=None,a_spacing=None):
        """Schedule both posts of a deal (A's post goes to B, B's post goes to A).
        A swap should happen together: unless a person pinned an exact time (postpone, autopilot slot) both posts
        go out at the first moment that suits BOTH channels' windows and queues, never before `base`.
        A pinned time is kept as chosen (only pushed back by the channel's own post spacing).
        Returns {channel_id: publish time}."""
        pins=pins or {}
        sides=[(a,a_spacing),(b,None)]
        lasts={}
        async def floor(target,t,spacing):
            if target['id'] not in lasts:
                lasts[target['id']]=await c.fetchval('''SELECT max(GREATEST(scheduled_publish_at,published_at))
                    FROM post_queue WHERE target_channel_id=$1 AND status<>'failed' ''',target['id'])
            last=lasts[target['id']]
            return max(t,last+timedelta(minutes=spacing or target['post_interval_minutes'])) if last else t
        free=[(t,sp) for t,sp in sides if t['id'] not in pins]
        t0=max([base,*pins.values()])
        for _ in range(8):
            cand=[next_allowed(policy_of(t),await floor(t,t0,sp)) for t,sp in free]
            new=max([t0,*cand])
            if new==t0: break
            t0=new
        times={}
        for (target,spacing),source in zip(sides,(b,a)):
            when=await floor(target,pins[target['id']],spacing) if target['id'] in pins else t0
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
            await c.execute("UPDATE vp_deals SET status='approved',decided_at=now(),postpone_until=$2 WHERE id=$1",did,at)
            if d['auto']:
                return a,b,True,True,{'slot':await c.fetchval('SELECT next_run FROM autopilot WHERE channel_id=$1',a['id'])}
            times=await self.queue_pair(c,did,a,b,at or now,{b['id']:at} if at else None)
            return a,b,True,False,times

    # ---------- autopilot ----------
    async def autopilot(self,cid):
        return await self.pool.fetchrow('SELECT * FROM autopilot WHERE channel_id=$1',cid)

    async def save_autopilot(self,user,cid,enabled,weekdays,at,tz,quota,gap,next_run):
        await self.owned(user,cid)
        await self.pool.execute('''INSERT INTO autopilot(channel_id,enabled,weekdays,at_time,tz,quota,gap_minutes,next_run)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(channel_id) DO UPDATE SET enabled=EXCLUDED.enabled,
            weekdays=EXCLUDED.weekdays,at_time=EXCLUDED.at_time,tz=EXCLUDED.tz,quota=EXCLUDED.quota,
            gap_minutes=EXCLUDED.gap_minutes,next_run=EXCLUDED.next_run''',cid,enabled,weekdays,at,tz,quota,gap,next_run)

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
