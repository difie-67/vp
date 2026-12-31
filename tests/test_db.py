"""Run only against a disposable PostgreSQL database: TEST_DATABASE_URL."""
import os
import unittest
import asyncio
from database import Database,DomainError

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(os.environ['TEST_DATABASE_URL'])
        await self.db.pool.execute('TRUNCATE post_queue,vp_deals,swipes,channels,user_prefs,users,banned_users,reports,ai_verdicts,ai_notes,ai_log,channel_banners RESTART IDENTITY CASCADE')
        self.a=await self.db.register(10,-100123,'A','a',100,['art'],[],50,12,1)
        self.b=await self.db.register(20,-100456,'B','b',90,['art'],[],100,24,2)
    async def asyncTearDown(self):
        await self.db.pool.close()
    async def test_deal_and_cooldown(self):
        self.assertEqual([x['id'] for x in await self.db.candidates(10,self.a)],[self.b])
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        with self.assertRaises(DomainError): await self.db.swipe(20,self.b,self.a,'like')
        with self.assertRaises(DomainError): await self.db.decide(10,d['id'],True)
        await self.db.decide(20,d['id'],True)
        q=await self.db.pool.fetch('SELECT * FROM post_queue ORDER BY target_channel_id')
        self.assertEqual(len(q),2)
        self.assertEqual([x['duration_hours'] for x in q],[12,24])
        self.assertEqual([x['source_message_id'] for x in q],[2,1])
        with self.assertRaises(DomainError): await self.db.decide(20,d['id'],True)
        await self.db.pool.execute("UPDATE post_queue SET status='deleted'")
        await self.db.pool.execute("UPDATE vp_deals SET status='completed',completed_at=now()")
        self.assertEqual(await self.db.candidates(10,self.a),[])
        await self.db.pool.execute("UPDATE swipes SET created_at=now()-interval '9 days'")
        await self.db.pool.execute("UPDATE vp_deals SET completed_at=now()-interval '8 days'")
        self.assertEqual(len(await self.db.candidates(10,self.a)),1)
    async def test_ban(self):
        await self.db.swipe(10,self.a,self.b,'ban')
        self.assertEqual(await self.db.candidates(20,self.b),[])
    async def test_atomic_concurrent(self):
        result=await asyncio.gather(self.db.swipe(10,self.a,self.b,'like'),self.db.swipe(20,self.b,self.a,'like'),return_exceptions=True)
        self.assertEqual(sum(isinstance(x,DomainError) for x in result),1)
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM vp_deals'),1)
    async def test_worker(self):
        from scheduler import Worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock,patch
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.decide(20,d['id'],True)
        bot=SimpleNamespace(forward_message=AsyncMock(side_effect=[SimpleNamespace(message_id=55),SimpleNamespace(message_id=56)]),
                            delete_message=AsyncMock(),send_message=AsyncMock())
        worker=Worker(self.db,bot,'forward')
        with patch('scheduler.inspect_channel',new=AsyncMock()):
            await worker.tick()
            self.assertEqual(bot.forward_message.await_count,2)
            rows=await self.db.pool.fetch("SELECT *,extract(epoch FROM (scheduled_delete_at-published_at))/3600 AS hours FROM post_queue ORDER BY target_channel_id")
            self.assertEqual([r['status'] for r in rows],['published','published'])
            self.assertEqual([int(r['hours']) for r in rows],[12,24])
            await worker.tick()
            self.assertEqual(bot.forward_message.await_count,2)
            await self.db.pool.execute("UPDATE post_queue SET scheduled_delete_at=now()-interval '1 second'")
            await worker.tick()
            self.assertEqual(bot.delete_message.await_count,2)
            self.assertEqual(await self.db.pool.fetchval('SELECT status FROM vp_deals'),'completed')
    async def test_publish_spacing_after_delay(self):
        from scheduler import Worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock,patch
        c=await self.db.register(30,-100789,'C','c',120,['art'],[],0,12,3)
        d1,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.decide(20,d1['id'],True)
        d2,_,_=await self.db.swipe(30,c,self.a,'like')
        await self.db.decide(10,d2['id'],True)
        # Simulate downtime: all scheduled times have passed.
        await self.db.pool.execute("UPDATE post_queue SET scheduled_publish_at=now()-interval '1 hour'")
        bot=SimpleNamespace(forward_message=AsyncMock(return_value=SimpleNamespace(message_id=55)),
                            delete_message=AsyncMock(),send_message=AsyncMock())
        with patch('scheduler.inspect_channel',new=AsyncMock()):
            await Worker(self.db,bot,'forward').tick()
        self.assertEqual(await self.db.pool.fetchval("SELECT count(*) FROM post_queue WHERE target_channel_id=$1 AND status='published'",self.a),1)
        self.assertEqual(await self.db.pool.fetchval("SELECT count(*) FROM post_queue WHERE target_channel_id=$1 AND status='waiting_publish'",self.a),1)
    async def test_ambiguous_restart(self):
        from scheduler import Worker
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.decide(20,d['id'],True)
        await self.db.pool.execute("UPDATE post_queue SET status='publishing' WHERE target_channel_id=$1",self.a)
        bot=SimpleNamespace(forward_message=AsyncMock(),delete_message=AsyncMock(),send_message=AsyncMock())
        await Worker(self.db,bot,'forward').tick()
        self.assertEqual(bot.forward_message.await_count,0)
        self.assertEqual(await self.db.pool.fetchval("SELECT count(*) FROM post_queue WHERE status='failed'"),2)
        self.assertEqual(await self.db.pool.fetchval('SELECT status FROM vp_deals'),'cancelled')

    async def test_admin_mode_same_owner(self):
        c=await self.db.register(10,-100999,'C','c',100,['art'],[],0,12,3)
        self.assertEqual([x['id'] for x in await self.db.candidates(10,self.a)],[self.b])
        self.assertEqual([x['id'] for x in await self.db.candidates(10,self.a,True)],[c,self.b])   # closest audience first
        with self.assertRaises(DomainError): await self.db.swipe(10,self.a,c,'like')
        d,_,_=await self.db.swipe(10,self.a,c,'like',True)
        with self.assertRaises(DomainError): await self.db.decide(10,d['id'],True)
        await self.db.decide(10,d['id'],True,True)
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM post_queue'),2)
    async def test_admin_pref_and_promo(self):
        self.assertFalse(await self.db.own_channels(10))
        await self.db.set_own_channels(10,True)
        self.assertTrue(await self.db.own_channels(10))
        await self.db.set_promo(10,self.a,77,{'text':'hi','media':'photo','photo_id':'f'})
        row=await self.db.pool.fetchrow('SELECT * FROM channels WHERE id=$1',self.a)
        self.assertEqual((row['promo_post_message_id'],row['promo_text'],row['promo_photo_id']),(77,'hi','f'))
        with self.assertRaises(DomainError): await self.db.set_promo(20,self.a,78,{})

    async def test_history_and_revive(self):
        await self.db.swipe(10,self.a,self.b,'dislike')
        self.assertEqual(await self.db.candidates(10,self.a),[])
        self.assertEqual([x['id'] for x in await self.db.history(10,self.a)],[self.b])
        with self.assertRaises(DomainError): await self.db.swipe(10,self.a,self.b,'like')   # not without revive
        d,_,_=await self.db.swipe(10,self.a,self.b,'like',revive=True)
        self.assertIsNotNone(d)
        self.assertEqual(await self.db.history(10,self.a),[])
    async def test_revive_not_for_declined_like_or_ban(self):
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.decide(20,d['id'],False)
        with self.assertRaises(DomainError): await self.db.swipe(10,self.a,self.b,'like',revive=True)
        c=await self.db.register(30,-100999,'C','c',100,['art'],[],0,12,3)
        await self.db.swipe(10,self.a,c,'ban')
        with self.assertRaises(DomainError): await self.db.swipe(10,self.a,c,'like',revive=True)
    async def test_promo_entities_roundtrip(self):
        await self.db.store_promo(self.a,5,{'text':'x','media':'text','photo_id':None,'entities':[{'type':'bold','offset':0,'length':1}],'link':'https://t.example/p'})
        row=await self.db.pool.fetchrow('SELECT promo_entities,promo_link FROM channels WHERE id=$1',self.a)
        import json
        self.assertEqual(json.loads(row['promo_entities'])[0]['type'],'bold');self.assertEqual(row['promo_link'],'https://t.example/p')

    async def test_autopilot_cycle(self):
        from autopilot import Autopilot
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from datetime import time
        c=await self.db.register(30,-100789,'C','c',120,['art'],[],0,12,3)
        d=await self.db.register(40,-100790,'D','d',120,['art'],[],0,12,4)
        await self.db.save_autopilot(10,self.a,True,[3],time(17,0),'Europe/Moscow',2,20,None)
        bot=SimpleNamespace(send_message=AsyncMock())
        ap=Autopilot(self.db,bot,'https://x/?tab=deals')
        await ap.tick()
        deals=await self.db.pool.fetch('SELECT * FROM vp_deals ORDER BY id')
        self.assertEqual([(x['channel_b_id'],x['auto']) for x in deals],[(self.b,True),(c,True)])   # quota 2, best two
        await ap.tick()
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM vp_deals'),2)            # no extra requests
        await self.db.decide(30,deals[1]['id'],True)                                               # C accepts: waits for slot
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM post_queue'),0)
        await self.db.decide(20,deals[0]['id'],False)                                              # B declines -> D gets asked
        await ap.tick()
        self.assertEqual(await self.db.pool.fetchval('SELECT channel_b_id FROM vp_deals WHERE id>2'),d)
        await self.db.decide(40,(await self.db.pool.fetchval('SELECT id FROM vp_deals WHERE channel_b_id=$1',d)),True)
        await self.db.pool.execute("UPDATE autopilot SET next_run=now()-interval '1 minute'")       # slot reached
        await ap.tick()
        q=await self.db.pool.fetch('SELECT * FROM post_queue WHERE target_channel_id=$1 ORDER BY scheduled_publish_at',self.a)
        self.assertEqual(len(q),2)
        self.assertEqual(int((q[1]['scheduled_publish_at']-q[0]['scheduled_publish_at']).total_seconds()),20*60)
        self.assertEqual(q[0]['spacing_minutes'],20)
        self.assertTrue(any('норма выполнена' in str(x.args) for x in bot.send_message.await_args_list))
        self.assertIsNotNone(await self.db.pool.fetchval('SELECT next_run FROM autopilot'))
    async def test_autopilot_short_quota_report(self):
        from autopilot import Autopilot
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from datetime import time
        await self.db.save_autopilot(10,self.a,True,[0,1,2,3,4,5,6],time(9,0),'UTC',5,10,None)
        bot=SimpleNamespace(send_message=AsyncMock())
        ap=Autopilot(self.db,bot)
        await ap.tick()
        await self.db.decide(20,await self.db.pool.fetchval('SELECT id FROM vp_deals'),True)
        await self.db.pool.execute("UPDATE autopilot SET next_run=now()-interval '1 minute'")
        await ap.tick()
        self.assertTrue(any('набралось 1' in str(x.args) for x in bot.send_message.await_args_list))
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM post_queue'),2)

    async def test_policy_window_and_postpone(self):
        from datetime import time,datetime,timedelta,timezone
        from zoneinfo import ZoneInfo
        # B only accepts foreign posts on one weekday 12:00-20:00 (Moscow); never today, or an open window would mean "now"
        day=(datetime.now(ZoneInfo('Europe/Moscow'))+timedelta(days=2)).weekday()
        await self.db.set_policy(20,self.b,'window',[day],time(12,0),time(20,0),'Europe/Moscow')
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        a,b,ok,auto,times=await self.db.decide(20,d['id'],True)
        in_b=times[self.b].astimezone(ZoneInfo('Europe/Moscow'))     # A's post, published in B's channel
        self.assertEqual((in_b.weekday(),in_b.hour),(day,12));self.assertTrue(in_b>datetime.now(timezone.utc))
        self.assertLess(times[self.a],times[self.b])                  # A has no window: its post is not held back by B's window
    async def test_postpone_pins_acceptor_and_delays_requester(self):
        from datetime import datetime,timedelta,timezone
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        at=datetime.now(timezone.utc)+timedelta(days=2)
        with self.assertRaises(DomainError): await self.db.decide(20,d['id'],True,False,datetime.now(timezone.utc)-timedelta(hours=1))
        a,b,ok,auto,times=await self.db.decide(20,d['id'],True,False,at)
        self.assertEqual(times[b['id']],at)                  # B's own job: exactly the chosen time
        self.assertGreaterEqual(times[a['id']],at)           # A's job: not earlier
        self.assertEqual(await self.db.pool.fetchval('SELECT postpone_until FROM vp_deals'),at)
    async def test_auto_release_respects_partner_window(self):
        from autopilot import Autopilot
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from datetime import time,datetime,timedelta,timezone
        await self.db.set_policy(20,self.b,'window',[0,1,2,3,4,5,6],time(0,0),time(0,1),'UTC')   # effectively never "now"
        await self.db.save_autopilot(10,self.a,True,[3],time(17,0),'Europe/Moscow',1,10,None)
        bot=SimpleNamespace(send_message=AsyncMock())
        ap=Autopilot(self.db,bot);await ap.tick()
        deal=await self.db.pool.fetchval('SELECT id FROM vp_deals')
        await self.db.decide(20,deal,True)
        await self.db.pool.execute("UPDATE autopilot SET next_run=now()-interval '1 minute'")
        await ap.tick()
        rows={r['target_channel_id']:r for r in await self.db.pool.fetch('SELECT * FROM post_queue')}
        self.assertEqual(rows[self.b]['scheduled_publish_at'].astimezone(timezone.utc).hour,0)     # partner's window start
        self.assertLess(rows[self.a]['scheduled_publish_at'],datetime.now(timezone.utc)+timedelta(minutes=1))  # initiator: at the slot
        texts=' '.join(str(x.args) for x in bot.send_message.await_args_list)
        self.assertIn('их пост у вас выйдет',texts)

    async def test_weekly_window_each_side_own_time(self):
        from datetime import time,datetime,timezone
        from zoneinfo import ZoneInfo
        today=datetime.now(ZoneInfo('UTC')).weekday()
        other=[x for x in range(7) if x!=today]
        await self.db.set_policy(10,self.a,'window',other,time(0,0),time(23,59),'UTC')      # A: every day but today
        await self.db.set_policy(20,self.b,'window',[today],time(0,0),time(23,59),'UTC')    # B: only today (weekly)
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        a,b,ok,auto,times=await self.db.decide(20,d['id'],True)
        now=datetime.now(timezone.utc)
        self.assertLess((times[self.b]-now).total_seconds(),120)       # A's post goes into B's channel today
        self.assertEqual(times[self.a].astimezone(timezone.utc).weekday(),(today+1)%7)   # B's post waits for A's next allowed day
    async def test_postpone_refused_when_window_set(self):
        from datetime import time,datetime,timedelta,timezone
        await self.db.set_policy(20,self.b,'window',[0,1,2,3,4,5,6],time(0,0),time(23,59),'UTC')
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        with self.assertRaises(DomainError): await self.db.decide(20,d['id'],True,False,datetime.now(timezone.utc)+timedelta(days=1))
    async def test_remove_channel_and_ban(self):
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.decide(20,d['id'],True)
        until=await self.db.remove_channel(self.b)
        self.assertIsNone(until)                                          # nothing published yet
        self.assertEqual(await self.db.pool.fetchval('SELECT status FROM vp_deals'),'cancelled')
        self.assertEqual(await self.db.channels(20),[])
        self.assertEqual(await self.db.candidates(10,self.a),[])
        with self.assertRaises(DomainError): await self.db.owned(20,self.b)
        # the owner can register the channel again
        again=await self.db.register(20,-100456,'B','b',90,['art'],[],100,24,2)
        self.assertEqual(again,self.b);self.assertEqual(len(await self.db.channels(20)),1)
        await self.db.ban(99,20,True)
        self.assertIn(20,self.db.banned);self.assertEqual(await self.db.channels(20),[])
        await self.db.ban(99,20,False)
        self.assertNotIn(20,self.db.banned)
    async def test_users_and_overview(self):
        await self.db.touch_user(10,'ann','Ann','K')
        await self.db.set_promo(10,self.a,5,{})
        await self.db.pool.execute('UPDATE channels SET show_owner=true WHERE id=$1',self.a)
        self.assertEqual((await self.db.owners(await self.db.channels(10)))[10]['username'],'ann')
        channels,stats,banned=await self.db.overview()
        self.assertEqual((stats['channels'],stats['owners'],stats['users']),(2,2,1))
        self.assertEqual(channels[0]['o_username'],'ann')

    async def test_reports(self):
        new,on,by=await self.db.add_report(self.b,10);self.assertEqual((new,on,by),(True,1,1))
        new,on,by=await self.db.add_report(self.b,10);self.assertEqual((new,on),(False,1))      # same person twice: counted once
        new,on,by=await self.db.add_report(self.b,77);self.assertEqual((on,by),(2,1))
    async def test_edit_audience_and_cancel(self):
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        aud=await self.db.edit_audience(self.a)                      # B (acceptor) must hear that A's post changed
        self.assertEqual([(r['owner_id'],r['acceptor'],r['status']) for r in aud],[(20,True,'pending')])
        self.assertEqual([(r['owner_id'],r['acceptor']) for r in await self.db.edit_audience(self.b)],[(10,False)])
        await self.db.decide(20,d['id'],True)
        self.assertTrue((await self.db.edit_audience(self.a))[0]['cancellable'])
        with self.assertRaises(DomainError): await self.db.cancel_deal(99,d['id'])
        await self.db.cancel_deal(20,d['id'])
        self.assertEqual(await self.db.pool.fetchval("SELECT count(*) FROM post_queue WHERE status='waiting_publish'"),0)
        self.assertEqual(await self.db.edit_audience(self.a),[])
        self.assertTrue(await self.db.notify_edits(10))
        await self.db.set_notify_edits(10,False);self.assertFalse(await self.db.notify_edits(10))
    async def test_edit_brings_refused_pair_back_ban_does_not(self):
        ids=lambda rows:[x['id'] for x in rows]
        post=lambda text:{'text':text,'media':'text','entities':[]}
        await self.db.store_promo(self.a,1,post('a1'));await self.db.store_promo(self.b,2,post('b1'))
        await self.db.swipe(10,self.a,self.b,'dislike')
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[])
        await self.db.store_promo(self.b,2,post('b1'))                       # same post re-read: nothing changes
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[])
        await self.db.store_promo(self.b,2,post('b2'))
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[self.b])
        d,_,_=await self.db.swipe(10,self.a,self.b,'like');await self.db.decide(20,d['id'],False)
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[])
        await self.db.store_promo(self.a,1,post('a2'))                       # A rewrote the refused post
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[self.b])
        await self.db.swipe(10,self.a,self.b,'ban')
        await self.db.store_promo(self.a,1,post('a3'));await self.db.store_promo(self.b,2,post('b3'))
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[])
        await self.db.forget()                                               # reset keeps bans...
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[])
        await self.db.forget(self.a,True)                                    # ...unless asked
        self.assertEqual(ids(await self.db.candidates(10,self.a)),[self.b])
    async def test_reset_forgets_cooldown_and_pending(self):
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.forget()
        self.assertEqual(await self.db.pool.fetchval('SELECT status FROM vp_deals'),'cancelled')
        await self.db.pool.execute("UPDATE vp_deals SET status='completed',completed_at=now()")
        await self.db.forget()
        self.assertEqual(len(await self.db.candidates(10,self.a)),1)
    async def test_reconnected_channel_starts_clean(self):
        await self.db.set_banner(20,self.b,b'x','image/png')
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        await self.db.remove_channel(self.b)
        await self.db.register(20,-100456,'B','b',90,['art'],[],100,24,9)
        self.assertIsNone(await self.db.banner(self.b))
        self.assertEqual([x['id'] for x in await self.db.candidates(10,self.a)],[self.b])

