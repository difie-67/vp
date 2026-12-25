"""Moderation with a fake model; database part needs TEST_DATABASE_URL (disposable)."""
import json,os,unittest
from ai import Moderator,OpenRouter,AIError,parse_json
from database import Database

class Parse(unittest.TestCase):
    def test_wrapped(self):
        self.assertEqual(parse_json('<think>{no}</think> Вот:\n```json\n{"a":1}\n```'),{'a':1})
    def test_garbage(self):
        for bad in ('','нет','{oops}'):
            with self.assertRaises(AIError): parse_json(bad)

class Picking(unittest.IsolatedAsyncioTestCase):
    async def test_fast_proven_first_and_failed_skipped(self):
        import time
        c=OpenRouter('k');c.models={'a:free':False,'b:free':False};c.listed=time.time()
        c.speed={'a:free':30,'b:free':5}
        self.assertEqual(await c.pick(),'b:free')
        c.penalize('b:free');self.assertEqual(await c.pick(),'a:free')
        c.penalize('a:free');self.assertEqual(await c.pick(),'openrouter/free')
    def test_list_filter(self):
        from ai import usable
        m=lambda i,ctx=100000:dict(id=i,context_length=ctx,architecture={'output_modalities':['text']})
        self.assertTrue(usable(m('x/big-30b:free')))
        for bad in ('x/lfm-3-1.7b:free','s/toolcall:free','~x/latest:free','x/paid'):
            self.assertFalse(usable(m(bad)),bad)

class FakeModel:
    """Rejects any post containing «казик»/«slot» — by meaning, as far as the test is concerned."""
    last_model='fake';last_error=None;paused=False
    penalized=[]
    def penalize(self,model,seconds=0): self.penalized=self.penalized+[model]
    def __init__(self):
        self.calls=[];self.fail=None
    async def chat(self,messages,max_tokens=0):
        self.calls.append(messages)
        if self.fail: raise self.fail
        if '"checks"' not in messages[-1]['content']:
            return 'Понял.\nПАМЯТКА: «коктейль» — это фандом, не алкоголь','fake'
        data=json.loads(messages[-1]['content'].split('\n\n',1)[1])
        res=[{'n':c['n'],'hit':'slot' in data['posts'][c['post']] and 'ставки' in data['dni'][c['dni']],'reason':'азарт'} for c in data['checks']]
        return json.dumps({'results':res}),'fake'

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(os.environ['TEST_DATABASE_URL'])
        await self.db.pool.execute('TRUNCATE post_queue,vp_deals,swipes,channels,user_prefs,users,banned_users,reports,ai_verdicts,ai_notes,ai_log,channel_banners RESTART IDENTITY CASCADE')
        self.model=FakeModel()
        self.ai=Moderator(self.db,self.model)
    async def asyncTearDown(self):
        if self.ai.task: await self.ai.task
        await self.db.pool.close()
    async def add(self,owner,name,text,dni=()):
        return await self.db.register(owner,-100000-owner,name,None,100,[],list(dni),0,12,1,promo={'text':text,'entities':[]})

    async def test_dni_both_directions_cached_and_withheld(self):
        a=await self.add(1,'A','мой slot клуб',['ставки'])
        b=await self.add(2,'B','уютные арты');c=await self.add(3,'C','slot и бонусы');d=await self.add(4,'D','книги',['ставки'])
        me=await self.db.owned(1,a)
        rows=await self.db.candidates(1,a)
        ready,waiting=await self.ai.filter(me,rows)
        self.assertEqual((ready,waiting),([],3))                           # nothing shown before the verdicts
        await self.ai.task
        ready,waiting=await self.ai.filter(me,rows)
        self.assertEqual(([x['id'] for x in ready],waiting),([b],0))       # C breaks A's DNI, A's post breaks D's
        self.assertEqual(len(self.model.calls),1)                          # all pairs in one request
        await self.ai.filter(me,rows);self.assertEqual(len(self.model.calls),1)
        journal=await self.db.verdicts_journal()
        dni=[x for x in journal if not x['allowed']]
        self.assertEqual((len(journal),len(dni)),(4,2))                    # allowed pairs are logged too
        self.assertEqual([(x['ok'],x['model']) for x in await self.db.ai_log()],[(True,'fake')])
        await self.db.set_verdict(dni[0]['key'],True)
        self.assertEqual(len((await self.ai.filter(me,rows))[0]),2)

    async def test_model_down_shows_people_everything_marked(self):
        from database import DomainError
        a=await self.add(1,'A','x',['ставки']);b=await self.add(2,'B','y');bad=await self.add(3,'C','slot')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,[r for r in rows if r['id']==bad]);await self.ai.task                # C is refused while all is well
        self.model.fail=AIError('down')
        self.assertEqual((await self.ai.select(me,rows))['ready'],[])                                # the model has a chance first
        with self.assertRaises(DomainError): await self.ai.guard(me,b)
        await self.ai.task
        got=await self.ai.select(me,rows)
        self.assertEqual(([x['id'] for x in got['ready']],got['unchecked'],got['checking']),([b],{b},0))
        self.assertEqual((await self.ai.filter(me,rows,urgent=False))[0],[])                         # the autopilot waits
        self.model.fail=None;self.ai.failed_at=None;self.ai.streak=0
        await self.ai.guard(me,b)                                                                    # came back meanwhile: the shown card still works
        with self.assertRaises(DomainError): await self.ai.guard(me,bad)
        await self.db.pool.execute("UPDATE channels SET promo_text='новый' WHERE id=$1",b)
        with self.assertRaises(DomainError): await self.ai.guard(me,b)                               # but not with another post
    async def test_limit_or_silence_does_not_keep_people_waiting(self):
        import asyncio,time
        a=await self.add(1,'A','x',['ставки']);b=await self.add(2,'B','y')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a);gate=asyncio.Event();answer=self.model.chat
        async def slow(messages,max_tokens=0): await gate.wait();return await answer(messages)
        self.model.chat=slow
        self.assertEqual((await self.ai.select(me,rows))['checking'],1);await asyncio.sleep(0.05)
        self.assertEqual((await self.ai.select(me,rows))['ready'],[])
        self.ai.asking_since=time.monotonic()-61
        self.assertEqual((await self.ai.select(me,rows))['unchecked'],{b})
        gate.set();await self.ai.task
        got=await self.ai.select(me,rows);self.assertEqual((len(got['ready']),got['unchecked']),(1,set()))
        await self.db.clear_verdicts();self.model.paused=True;self.model.chat=answer
        self.assertEqual((await self.ai.select(me,rows))['unchecked'],{b})

    async def test_memo_rechecks_rejected(self):
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','slot')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual(await self.ai.filter(me,rows),([],0))
        res=await self.ai.talk([{'role':'user','content':'коктейль это фандом'}])
        self.assertEqual(res['note'],'«коктейль» — это фандом, не алкоголь');self.assertEqual(res['reply'],'Понял.')
        await self.db.add_note(res['note'])
        self.assertEqual((await self.ai.filter(me,rows))[1],1)             # the rejected pair gets a second look
        await self.ai.task
        self.assertIn('коктейль',self.model.calls[-1][0]['content'])      # the memo reaches the model

    async def test_no_dni_no_requests(self):
        a=await self.add(1,'A','x');b=await self.add(2,'B','slot')
        ready,waiting=await self.ai.filter(await self.db.owned(1,a),await self.db.candidates(1,a))
        self.assertEqual(([x['id'] for x in ready],waiting,self.model.calls),([b],0,[]))

    async def test_careless_model_is_not_believed(self):
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','y')
        async def chat(messages,max_tokens=0): return json.dumps({'results':[{'n':n,'hit':False} for n in range(5)]}),'lazy'
        self.model.chat=chat
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual(len((await self.ai.select(me,rows))['unchecked']),1)   # it passed the casino control
        self.assertEqual(await self.db.verdicts_journal(),[])
        self.assertIn('lazy',self.model.penalized)

    async def crowd(self,n,owner=100):
        return [await self.add(owner+i,f'N{owner+i}',f'пост {owner+i}',[f'ставки {i}']) for i in range(n)]

    async def test_asks_one_request_and_tops_up_when_low(self):
        a=await self.add(1,'A','мой пост',['ставки']);await self.crowd(40)
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        self.assertEqual(len(rows),40)
        first=await self.ai.select(me,rows)
        self.assertEqual((first['ready'],first['checking'],first['more']),([],15,True))   # 15 pairs = 30 checks = one request
        await self.ai.task
        got=await self.ai.select(me,rows)
        self.assertEqual((len(got['ready']),got['checking'],got['more'],len(self.model.calls)),(15,0,True,1))
        low=[r for r in rows if r['id'] not in {x['id'] for x in got['ready'][:10]}]       # ten cards swiped
        self.assertEqual((await self.ai.select(me,low))['checking'],15)
        await self.ai.task;self.assertEqual(len(self.model.calls),2)

    async def test_equal_dni_share_a_check(self):
        a=await self.add(1,'A','мой пост',['ставки'])
        for i in range(40): await self.add(100+i,f'N{i}',f'пост {i}',['ставки'])
        self.assertEqual((await self.ai.select(await self.db.owned(1,a),await self.db.candidates(1,a)))['checking'],29)
        await self.ai.task;self.assertEqual(len(self.model.calls),1)

    async def test_rejected_neighbours_do_not_hide_the_rest(self):
        a=await self.add(1,'A','мой пост',['ставки'])
        for i in range(35): await self.add(200+i,f'R{i}',f'slot {i}')
        good=await self.add(300,'G','арты')
        await self.db.pool.execute('UPDATE channels SET subs_count=200 WHERE id=$1',good)   # the farthest by audience
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        for _ in range(3):
            ready,_=await self.ai.filter(me,rows)
            if ready: break
            await self.ai.task
        self.assertEqual([x['id'] for x in (await self.ai.filter(me,rows))[0]],[good])
        self.assertEqual(len(self.model.calls),2)

    async def test_people_go_before_the_autopilot(self):
        a=await self.add(1,'A','первый',['ставки']);b=await self.add(2,'B','второй',['ставки']);await self.crowd(20)
        self.ai.kick=lambda urgent=True:None
        await self.ai.select(await self.db.owned(1,a),await self.db.candidates(1,a),urgent=False)
        await self.ai.select(await self.db.owned(2,b),await self.db.candidates(2,b))
        del self.ai.kick
        self.ai.kick();await self.ai.task
        asked=[json.loads(c[-1]['content'].split('\n\n',1)[1])['posts'].values() for c in self.model.calls]
        self.assertTrue(any('второй' in p for p in asked[0]));self.assertGreaterEqual(len(asked),2)

    async def test_autopilot_stops_when_it_has_enough(self):
        a=await self.add(1,'A','x',['ставки']);await self.crowd(20)
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows,enough=3,urgent=False);await self.ai.task
        self.assertEqual((await self.ai.filter(me,rows,enough=3,urgent=False))[1],0)
        self.assertEqual(len(self.model.calls),1)

    async def test_progress_and_waiting(self):
        import asyncio
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','y',['ставки']);await self.add(3,'C','z')
        gate=asyncio.Event();answer=self.model.chat
        async def slow(messages,max_tokens=0): await gate.wait();return await answer(messages)
        self.model.chat=slow
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        self.assertEqual((await self.ai.select(me,rows))['stage'],'queue')
        await self.ai.changed(0,5)                                         # wakes up when the request starts
        now=await self.ai.select(me,rows)
        self.assertEqual((now['stage'],now['steps']),('asking',[{'channel':'B','theirs':True,'mine':True},{'channel':'C','theirs':True,'mine':False}]))
        waiter=asyncio.create_task(self.ai.changed(self.ai.version,5));await asyncio.sleep(0);gate.set()
        await waiter
        await self.ai.task;self.assertEqual(len((await self.ai.select(me,rows))['ready']),2)

    async def test_rest_after_failures(self):
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','y')
        self.model.fail=AIError('down')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual(len(self.model.calls),4)
        found=await self.ai.select(me,rows);await self.ai.task
        self.assertEqual((len(found['unchecked']),len(self.model.calls)),(1,4))   # no new attempts right away
        self.model.fail=None;self.ai.failed_at-=61
        await self.ai.filter(me,rows,urgent=False);await self.ai.task
        self.assertEqual(len(self.model.calls),4)                              # the autopilot rests longer
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual(len((await self.ai.filter(me,rows))[0]),1)

    async def test_models_remembered_after_restart(self):
        await self.db.add_ai_log('good:free',7.5,True,'','','');await self.db.add_ai_log('bad:free',3,True,'','','')
        await self.db.add_ai_log('bad:free',9,False,'','','')
        self.ai.client=OpenRouter('k');await self.ai.warm()
        self.assertEqual(self.ai.client.speed,{'good:free':7.5});self.assertEqual(list(self.ai.client.cooldown),['bad:free'])

if __name__=='__main__': unittest.main()
