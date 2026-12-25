"""Notifications, cancelling, early removal, reliability, editable wording. Needs a disposable TEST_DATABASE_URL."""
import json,os,re,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from aiogram.exceptions import TelegramBadRequest,TelegramForbiddenError
from database import Database,DomainError
from scheduler import Worker
from telegram_service import post_alive,cancel_and_tell,drop_channel,send_decision
from test_web import Api as WebCase

ROOT=Path(__file__).resolve().parent.parent
TABLES='post_queue,vp_deals,swipes,channels,user_prefs,users,banned_users,reports,ai_verdicts,ai_notes,ai_log,channel_banners,ui_texts'
bad=lambda text:TelegramBadRequest(method=None,message='Bad Request: '+text)
GONE,ALIVE=bad('message to edit not found'),bad("message can't be edited")

class Wording(unittest.TestCase):
    def test_every_text_used_exists(self):
        cat=json.loads((ROOT/'static/texts.json').read_text('utf-8'))
        js=(ROOT/'static/app.js').read_text('utf-8')+(ROOT/'static/index.html').read_text('utf-8')
        used=set(re.findall(r"""(?:tx\(|data-tx=|\?|:)['"]([a-z]+\.[a-z_0-9]+)['"]""",js))
        self.assertGreater(len(used),150)
        self.assertEqual({k for k in used if k.split('.')[0] in cat['groups'] and not k.endswith('_') and k not in cat['texts']},set())
        self.assertEqual({k.split('.')[0] for k in cat['texts']}-set(cat['groups']),set())

class Alive(unittest.IsolatedAsyncioTestCase):
    async def test_answers(self):
        for err,want in ((None,True),(ALIVE,True),(bad('message is not modified'),True),(GONE,False),(bad('chat not found'),None),
                         (TelegramForbiddenError(method=None,message='bot was kicked'),None)):
            self.assertIs(await post_alive(NS(edit_message_reply_markup=AsyncMock(side_effect=err)),1,2),want,err)

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Events(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(os.environ['TEST_DATABASE_URL'])
        await self.db.pool.execute(f'TRUNCATE {TABLES} RESTART IDENTITY CASCADE')
        self.a=await self.db.register(10,-100123,'Альфа','a',100,[],[],0,24,1)
        self.b=await self.db.register(20,-100456,'Бета','b',90,[],[],0,24,2)
        self.bot=NS(send_message=AsyncMock(),delete_message=AsyncMock(),edit_message_reply_markup=AsyncMock(side_effect=ALIVE),
                    forward_message=AsyncMock(side_effect=[NS(message_id=55),NS(message_id=56)]))
        self.w=Worker(self.db,self.bot,'forward')
    async def asyncTearDown(self): await self.db.pool.close()
    def sent(self,user): return [c.args[1] for c in self.bot.send_message.await_args_list if c.args[0]==user]
    async def deal(self,accept=True):
        d,_,_=await self.db.swipe(10,self.a,self.b,'like')
        if accept: await self.db.decide(20,d['id'],True)
        return d['id']
    async def live(self):
        did=await self.deal()
        with patch('scheduler.inspect_channel',new=AsyncMock()): await self.w.tick()
        self.bot.send_message.reset_mock()
        return did
    async def later(self): await self.db.pool.execute("UPDATE post_queue SET checked_at=now()-interval '20 minutes'")
    async def job(self,target): return await self.db.pool.fetchrow('SELECT * FROM post_queue WHERE target_channel_id=$1',target)

    async def test_cancel_names_the_right_channel(self):
        did=await self.deal()
        self.assertEqual(await cancel_and_tell(self.bot,self.db,20,did),'approved')
        self.assertEqual(self.sent(20),[]);self.assertEqual(len(self.sent(10)),1)
        self.assertIn('«Бета» отменил ВП с вашим каналом «Альфа»',self.sent(10)[0])
    async def test_withdraw_request(self):
        did=await self.deal(accept=False)
        with self.assertRaises(DomainError): await self.db.cancel_deal(20,did)          # the receiver declines instead
        self.assertEqual(await cancel_and_tell(self.bot,self.db,10,did),'pending')
        self.assertIn('«Альфа» отозвал заявку',self.sent(20)[0])
        self.assertEqual([x['id'] for x in await self.db.history(10,self.a)],[self.b])  # may be proposed again
        self.assertEqual([x['id'] for x in await self.db.candidates(20,self.b)],[self.a])
    async def test_cancellable_flag_and_no_cancel_after_publication(self):
        did=await self.deal(accept=False)
        self.assertEqual([(await self.db.deals(u))[0]['cancellable'] for u in (10,20)],[True,False])
        await self.db.decide(20,did,True)
        self.assertEqual([(await self.db.deals(u))[0]['cancellable'] for u in (10,20)],[True,True])
        with patch('scheduler.inspect_channel',new=AsyncMock()): await self.w.tick()
        self.assertFalse((await self.db.deals(10))[0]['cancellable'])
        with self.assertRaises(DomainError): await self.db.cancel_deal(10,did)
    async def test_refusal_and_mute(self):
        did=await self.deal(accept=False);a,b,ok,auto,times=await self.db.decide(20,did,False)
        await send_decision(self.bot,self.db,did,a,b,ok,auto,times)
        self.assertIn('«Бета» отклонил заявку',self.sent(10)[0])
        await self.db.set_notify(10,'decisions',False);await self.db.set_notify(10,'decisions',False)
        await send_decision(self.bot,self.db,did,a,b,ok,auto,times);self.assertEqual(len(self.sent(10)),1)
        await self.db.set_notify(10,'decisions',True)
        await send_decision(self.bot,self.db,did,a,b,ok,auto,times);self.assertEqual(len(self.sent(10)),2)
    async def test_removed_channel_tells_partner(self):
        await self.deal();await drop_channel(self.bot,self.db,self.b)
        self.assertIn('Канал «Бета» больше не участвует',self.sent(10)[0]);self.assertEqual(self.sent(20),[])
    async def test_completed_is_reported_and_rated(self):
        await self.live();await self.db.pool.execute("UPDATE post_queue SET scheduled_delete_at=now()-interval '1 second'")
        await self.w.tick()
        self.assertEqual(sum('завершён' in x for x in self.sent(10)),1)
        self.assertEqual(await self.db.rating(self.b),{'ok':1,'broken':0,'score':100})
    async def test_one_miss_is_not_a_violation(self):
        await self.live()
        self.bot.edit_message_reply_markup.side_effect=GONE;await self.w.watch()
        self.bot.edit_message_reply_markup.side_effect=ALIVE;await self.later();await self.w.watch()
        self.assertIsNone((await self.job(self.b))['missing_since'])
        self.bot.edit_message_reply_markup.side_effect=bad('chat not found')
        with patch('scheduler.inspect_channel',new=AsyncMock()):                        # Telegram hiccup: the bot is still an admin there
            for _ in range(2): await self.later();await self.w.watch()
        self.assertEqual((await self.job(self.b))['status'],'published');self.assertEqual(self.bot.send_message.await_count,0)
    async def test_early_removal(self):
        did=await self.live()
        def answer(chat_id,**_): raise GONE if chat_id==-100456 else ALIVE              # B dropped A's post
        self.bot.edit_message_reply_markup.side_effect=answer
        await self.w.watch();await self.later();await self.w.watch()
        self.assertIn('раньше срока',self.sent(20)[0]);self.assertIn('«Бета» снял ваш пост раньше срока',self.sent(10)[0])
        self.assertEqual((await self.db.rating(self.b))['score'],0);self.assertIsNone(await self.db.rating(self.a))
        mine,theirs=(await self.job(self.a))['id'],(await self.job(self.b))['id']
        with self.assertRaises(DomainError): await self.db.release_post(20,mine)        # not their channel
        with self.assertRaises(DomainError): await self.db.release_post(20,theirs)      # the violator gets no such right
        await self.db.release_post(10,mine);await self.w.tick()
        self.assertEqual((await self.job(self.a))['status'],'deleted')
        self.assertEqual((await self.db.rating(self.a))['score'],100)                   # no penalty for the wronged side
        self.assertEqual(await self.db.pool.fetchval('SELECT status FROM vp_deals WHERE id=$1',did),'cancelled')
        c=await self.db.register(30,-100789,'Гамма','c',300,[],[],0,12,3)
        d=await self.db.register(40,-100790,'Дельта','d',90,[],[],0,12,4)
        self.assertEqual([x['id'] for x in await self.db.candidates(30,c)],[self.a,d,self.b])   # unreliable goes last
        await self.db.excuse(self.b);self.assertIsNone(await self.db.rating(self.b))
    async def test_early_removal_stops_unpublished_counterpart(self):
        await self.live();await self.db.pool.execute("UPDATE post_queue SET status='waiting_publish' WHERE target_channel_id=$1",self.a)
        self.bot.edit_message_reply_markup.side_effect=GONE
        await self.w.watch();await self.later();await self.w.watch()
        self.assertEqual((await self.job(self.a))['status'],'failed');self.assertIn('не выйдет',self.sent(10)[0])
    async def test_missing_at_the_very_end_is_fine(self):
        await self.live();await self.w.watch()
        await self.db.pool.execute("UPDATE post_queue SET scheduled_delete_at=now()-interval '1 second'")
        self.bot.delete_message.side_effect=bad('message to delete not found');await self.w.tick()
        self.assertEqual((await self.db.rating(self.b))['score'],100)
    async def test_autopilot_reports_silence(self):
        from autopilot import Autopilot
        from datetime import time
        await self.db.save_autopilot(10,self.a,True,[3],time(17,0),'UTC',1,10,None)
        ap=Autopilot(self.db,self.bot);await ap.tick()
        await self.db.pool.execute("UPDATE vp_deals SET created_at=now()-interval '4 days'");await ap.tick()
        self.assertTrue(any('не ответили «Бета»' in x for x in self.sent(10)))

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class EditedTexts(WebCase):
    async def asyncSetUp(self):
        await super().asyncSetUp();await self.db.pool.execute('TRUNCATE ui_texts')
    async def test_edit_texts(self):
        put=lambda uid,key,value:self.call(uid,'PUT','/admin/texts',{'key':key,'value':value})
        page=lambda:self.client.get('/')
        self.assertEqual((await self.call(7,'GET','/admin/texts'))[0],409);self.assertEqual((await put(7,'search.find','x'))[0],409)
        st,res=await put(42,'search.find','Поехали </script><b>');self.assertEqual((st,res['changed']),(200,True))
        html=await (await page()).text()
        self.assertIn('Поехали \\u003c/script>',html);self.assertNotIn('/*TEXTS*/',html);self.assertRegex(html,r'app\.js\?v=\w+')
        self.assertEqual((await put(42,'search.checking','без вставки'))[0],409);self.assertEqual((await put(42,'search.find','{x}'))[0],409)
        self.assertEqual((await put(42,'search.checking','Ждём {n}'))[0],200);self.assertEqual((await put(42,'no.such','x'))[0],409)
        self.assertFalse((await put(42,'search.find',None))[1]['changed'])
        self.assertEqual((await self.call(42,'GET','/admin/texts'))[1]['changed'],{'search.checking':'Ждём {n}'})
    async def test_cancel_and_rating_api(self):
        await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        await self.call(8,'POST','/channels',{**self.rules,'post_link':'https://t.me/beta/6'})
        a=(await self.call(7,'GET','/channels'))[1][0]['id'];b=(await self.call(8,'GET','/channels'))[1][0]['id']
        await self.call(7,'POST',f'/channels/{a}/swipe',{'target':b,'action':'like'})
        d=(await self.call(7,'GET','/deals'))[1][0];self.assertTrue(d['cancellable']);self.assertIsNone(d['partner']['rating'])
        self.assertEqual((await self.call(9,'POST',f"/deals/{d['id']}/cancel",{}))[0],409)
        self.assertEqual((await self.call(7,'POST',f"/deals/{d['id']}/cancel",{}))[1]['was'],'pending')
        self.assertEqual((await self.call(7,'POST','/admin/excuse',{'channel':b}))[0],409)

for name in [n for n in dir(WebCase) if n.startswith('test_')]: setattr(EditedTexts,name,None)   # only the helpers are reused
del WebCase
