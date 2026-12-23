"""Autopilot: finds partners on its own, sends requests, and publishes everything accepted at the owner's slot."""
import asyncio
import logging
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from database import DomainError
from telegram_service import send_request,tell,send_release

log=logging.getLogger(__name__)
DAYS=('пн','вт','ср','чт','пт','сб','вс')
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
            rows=await self.db.pool.fetch('''SELECT a.*,c.owner_id,c.title,c.is_active FROM autopilot a
                JOIN channels c ON c.id=a.channel_id WHERE a.enabled AND ($1::bigint IS NULL OR a.channel_id=$1)''',channel_id)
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
            await db.pool.execute('UPDATE autopilot SET next_run=$2 WHERE channel_id=$1',cid,slot)
        if not ap['is_active']:
            return
        silent=await db.pool.fetch('''UPDATE vp_deals d SET status='cancelled',decided_at=now() FROM channels b WHERE d.auto
            AND d.channel_a_id=$1 AND d.status='pending' AND d.created_at<now()-$2::interval AND b.id=d.channel_b_id
            RETURNING b.title''',cid,PENDING_TTL)
        if silent:
            names=', '.join(f"«{x['title']}»" for x in silent[:10])+(' и другие' if len(silent)>10 else '')
            await tell(self.bot,db,ap['owner_id'],'decisions',f"Автопилот «{ap['title']}»: за 3 дня не ответили {names}. Заявки сняты, ищу других.")
        need=ap['quota']-len(await db.auto_deals(cid))
        if need<=0:
            return
        owner=ap['owner_id']
        admin=owner in self.admin_ids and await db.admin_mode(owner)
        note=f"Заявка автопилота: если примете, посты выйдут по расписанию — {slot_text(slot,ap['tz'])} ({ap['tz']})." if slot else None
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
            await send_request(self.bot,db,result,self.app_url,note)

    async def release(self,ap,slot):
        released=await self.db.release_auto(ap['channel_id'],slot,ap['gap_minutes'])
        for d,a,b,times in released:
            await send_release(self.bot,self.db,d,a,b,times)
        n,q=len(released),ap['quota']
        if not n:
            text=f"Автопилот «{ap['title']}»: к слоту ни один партнёр не подтвердил ВП. Продолжаю поиск к следующему слоту."
        elif n<q:
            text=(f"Автопилот «{ap['title']}»: норма {q}, набралось {n}. Публикую найденное с шагом {ap['gap_minutes']} мин "
                  f"и продолжаю поиск к следующему слоту.")
        else:
            text=f"Автопилот «{ap['title']}»: норма выполнена ({n} из {q}). Публикую партнёров с шагом {ap['gap_minutes']} мин."
        await tell(self.bot,self.db,ap['owner_id'],'autopilot',text)
