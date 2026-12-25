"""Autopilot: finds partners on its own, sends requests, and publishes everything accepted at the owner's slot,
or, without a schedule, as soon as a partner agrees."""
import asyncio
import logging
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from database import DomainError
from telegram_service import send_request,tell_text,send_release,chan,chan_list

log=logging.getLogger(__name__)
DAYS=('пн','вт','ср','чт','пт','сб','вс')
BURST=10                         # requests per round without a schedule: the next round is 90 seconds later
PENDING_TTL=timedelta(days=3)   # unanswered autopilot requests free their place after this

def next_slot(weekdays,at,tz,after):
    """First moment after `after` that falls on one of `weekdays` (0=Mon) at local time `at` in `tz`."""
    zone=ZoneInfo(tz)
    local=after.astimezone(zone)
    for d in range(8):
        day=local.date()+timedelta(days=d)
        if day.weekday() in weekdays:
            slot=datetime.combine(day,at,tzinfo=zone)
            if slot>after:
                return slot
    raise ValueError('weekdays must not be empty')

def slot_text(slot,tz):
    l=slot.astimezone(ZoneInfo(tz))
    return f"{DAYS[l.weekday()]}, {l:%d.%m} в {l:%H:%M}"

class Autopilot:
    def __init__(self,db,bot,app_url=None,admin_ids=frozenset(),moderator=None):
        self.db,self.bot,self.app_url,self.admin_ids,self.moderator=db,bot,app_url,admin_ids,moderator
        self.lock=asyncio.Lock()

    async def tick(self,channel_id=None):
        async with self.lock:
            rows=await self.db.pool.fetch('''SELECT a.*,c.owner_id,c.title,c.username,c.is_active FROM autopilot a
                JOIN channels c ON c.id=a.channel_id WHERE a.enabled AND ($1::bigint IS NULL OR a.channel_id=$1)''',channel_id)
            if channel_id is None:       # accepted, but there is no slot any more: nobody else would publish them
                for r in await self.db.pool.fetch('''SELECT DISTINCT d.channel_a_id AS id,now() AS now FROM vp_deals d LEFT JOIN autopilot p
                      ON p.channel_id=d.channel_a_id WHERE d.auto AND d.status='approved' AND d.queued_at IS NULL AND NOT coalesce(p.enabled AND p.mode='slots',false)'''):
                    for d,a,b,times in await self.db.release_auto(r['id'],r['now'],30):
                        await send_release(self.bot,self.db,d,a,b,times)
            for ap in rows:
                try:
                    await self.step(ap)
                except Exception:
                    log.exception('Autopilot failed for channel %s',ap['channel_id'])

    async def step(self,ap):
        db,cid=self.db,ap['channel_id']
        now=await db.pool.fetchval('SELECT now()')
        slot=ap['next_run']
        if slot and slot<=now:
            await self.release(ap,slot)
            slot=next_slot(ap['weekdays'],ap['at_time'],ap['tz'],now)
            await db.pool.execute('UPDATE autopilot SET next_run=$2 WHERE channel_id=$1 AND mode=$3',cid,slot,'slots')
        if not ap['is_active']:
            return
        silent=await db.pool.fetch('''UPDATE vp_deals d SET status='cancelled',decided_at=now() FROM channels b WHERE d.auto
            AND d.channel_a_id=$1 AND d.status='pending' AND d.created_at<now()-$2::interval AND b.id=d.channel_b_id
            RETURNING b.title,b.username''',cid,PENDING_TTL)
        if silent:
            await tell_text(self.bot,db,ap['owner_id'],'decisions','b_pilot.silent',channel=chan(ap),names=chan_list(silent))
        if ap['mode']=='now':
            taken,waiting=await db.auto_progress(ap)
            if not ap['no_limit'] and taken>=ap['quota']: return await self.finish(ap,taken)
            need=BURST if ap['no_limit'] else min(BURST,ap['quota']-taken-waiting)
        else:
            need=ap['quota']-len(await db.auto_deals(cid))
        if need<=0:
            return
        owner=ap['owner_id']
        admin=owner in self.admin_ids and await db.admin_mode(owner)
        planned=(slot_text(slot,ap['tz']),ap['tz']) if slot else None
        try:
            found=await db.candidates(owner,cid,admin)
        except DomainError:
            return
        if self.moderator and found:                # only candidates the AI has already cleared
            found,_=await self.moderator.filter(await db.owned(owner,cid),found,enough=need,urgent=False)
        for b in found[:need]:
            try:
                result=await db.swipe(owner,cid,b['id'],'like',admin,auto=True)
            except DomainError:
                continue
            await send_request(self.bot,db,result,self.app_url,planned)

    async def finish(self,ap,taken):
        """The target of the mode without a schedule is reached: stop, unless the owner has just changed the settings."""
        if await self.db.pool.fetchval('''UPDATE autopilot SET enabled=false WHERE channel_id=$1 AND enabled AND mode='now'
                AND NOT no_limit AND quota=$2 RETURNING true''',ap['channel_id'],ap['quota']):
            await tell_text(self.bot,self.db,ap['owner_id'],'autopilot','b_pilot.done',channel=chan(ap),n=taken,quota=ap['quota'])

    async def release(self,ap,slot):
        released=await self.db.release_auto(ap['channel_id'],slot,ap['gap_minutes'])
        for d,a,b,times in released:
            await send_release(self.bot,self.db,d,a,b,times)
        n,q=len(released),ap['quota']
        key='b_pilot.none' if not n else 'b_pilot.part' if n<q else 'b_pilot.full'
        await tell_text(self.bot,self.db,ap['owner_id'],'autopilot',key,channel=chan(ap),quota=q,n=n,gap=ap['gap_minutes'])
