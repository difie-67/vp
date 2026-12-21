"""Moderation with a fake model; database part needs TEST_DATABASE_URL (disposable)."""
import json,os,unittest
from ai import Moderator,OpenRouter,RateLimited,AIError,parse_json,digest,post_text
from database import Database,DomainError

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
        if '"checks"' not in messages[-1]['content'] and '"posts"' not in messages[-1]['content']:
            return 'Понял.\nПАМЯТКА: «коктейль» — это фандом, не алкоголь','fake'
        data=json.loads(messages[-1]['content'].split('\n\n',1)[1])
        if 'checks' in data:
            res=[{'n':c['n'],'hit':'slot' in data['posts'][c['post']] and 'ставки' in data['dni'][c['dni']],'reason':'азарт'} for c in data['checks']]
        else:
            res=[{'n':p['n'],'block':'slot' in p['text'],'reason':'казино'} for p in data['posts']]
        return json.dumps({'results':res}),'fake'

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(os.environ['TEST_DATABASE_URL'])
        await self.db.pool.execute('TRUNCATE post_queue,vp_deals,swipes,channels,user_prefs,users,banned_users,reports,ai_verdicts,ai_notes RESTART IDENTITY CASCADE')
        self.db.moderation=True
        self.model=FakeModel();self.blocked=[]
        async def on_block(ch,reason): self.blocked.append(ch['id'])
        self.ai=Moderator(self.db,self.model,on_block)
    async def asyncTearDown(self):
        await self.db.pool.close()
    async def add(self,owner,name,text,dni=()):
        return await self.db.register(owner,-100000-owner,name,None,100,[],list(dni),0,12,1,promo={'text':text,'entities':[]})
    async def status(self,cid):
        return await self.db.pool.fetchval('SELECT mod_status FROM channels WHERE id=$1',cid)

    async def test_registration_check(self):
        a=await self.add(1,'A','арты каждый день');bad=await self.add(2,'B','лучшие slot-автоматы')
        self.assertEqual(await self.status(a),'pending')
        self.assertEqual(await self.db.candidates(1,a),[])                 # unchecked posts are not offered
        await self.ai.sweep()
        self.assertEqual((await self.status(a),await self.status(bad)),('ok','block'))
        self.assertEqual(self.blocked,[bad]);self.assertEqual(len(self.model.calls),1)   # one request for both
        with self.assertRaises(DomainError): await self.db.candidates(2,bad)
        with self.assertRaises(DomainError): await self.db.swipe(1,a,bad,'like')
        await self.ai.sweep();self.assertEqual(len(self.model.calls),1)    # nothing changed: no new request
        await self.db.approve_post(bad)
        self.assertEqual([x['id'] for x in await self.db.candidates(1,a)],[bad])

    async def test_dni_both_directions_cached_and_withheld(self):
        a=await self.add(1,'A','мой slot клуб',['ставки'])
        b=await self.add(2,'B','уютные арты');c=await self.add(3,'C','slot и бонусы');d=await self.add(4,'D','книги',['ставки'])
        await self.db.pool.execute("UPDATE channels SET mod_status='ok'")
        me=await self.db.owned(1,a)
        rows=await self.db.candidates(1,a)
        ready,waiting=await self.ai.filter(me,rows)
        self.assertEqual((ready,waiting),([],3))                           # nothing shown before the verdicts
        await self.ai.task
        ready,waiting=await self.ai.filter(me,rows)
        self.assertEqual(([x['id'] for x in ready],waiting),([b],0))       # C breaks A's DNI, A's post breaks D's
        self.assertEqual(len(self.model.calls),1)                          # all pairs in one request
        await self.ai.filter(me,rows);self.assertEqual(len(self.model.calls),1)
        blocked,dni=await self.db.rejections()
        self.assertEqual(len(dni),2)
        await self.db.allow_verdict(dni[0]['key'])
        self.assertEqual(len((await self.ai.filter(me,rows))[0]),2)

    async def test_model_down_withholds(self):
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','y')
        await self.db.pool.execute("UPDATE channels SET mod_status='ok'")
        self.model.fail=AIError('down')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual((await self.ai.filter(me,rows))[0],[])

    async def test_quota_releases_registration_only(self):
        a=await self.add(1,'A','x')
        self.model.fail=RateLimited('quota');self.model.paused=False
        async def chat(*args,**kw):
            self.model.paused=True;raise RateLimited('quota')
        self.model.chat=chat
        await self.ai.sweep()
        self.assertIsNone(await self.status(a))                            # registration check gives way

    async def test_memo_rechecks_rejected_and_edit_resets(self):
        bad=await self.add(2,'B','slot');await self.ai.sweep()
        res=await self.ai.talk([{'role':'user','content':'коктейль это фандом'}])
        self.assertEqual(res['note'],'«коктейль» — это фандом, не алкоголь');self.assertEqual(res['reply'],'Понял.')
        await self.db.add_note(res['note'])
        self.assertEqual(await self.status(bad),'pending')
        await self.ai.sweep()
        self.assertIn('коктейль',self.model.calls[-1][0]['content'])      # the memo reaches the model
        await self.db.set_promo(2,bad,2,{'text':'теперь только арты','entities':[]})
        self.assertEqual(await self.status(bad),'pending')
        await self.ai.sweep();self.assertEqual(await self.status(bad),'ok')


    async def test_careless_model_is_not_believed(self):
        a=await self.add(1,'A','slot')
        async def chat(messages,max_tokens=0): return json.dumps({'results':[{'n':n,'block':False} for n in range(5)]}),'lazy'
        self.model.chat=chat
        await self.ai.sweep()
        self.assertEqual(await self.status(a),'pending')      # it passed the casino control: answer thrown away
        self.assertIn('lazy',self.model.penalized)

if __name__=='__main__': unittest.main()
