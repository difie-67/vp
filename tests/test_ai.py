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

    async def test_model_down_withholds(self):
        a=await self.add(1,'A','x',['ставки']);await self.add(2,'B','y')
        self.model.fail=AIError('down')
        me=await self.db.owned(1,a);rows=await self.db.candidates(1,a)
        await self.ai.filter(me,rows);await self.ai.task
        self.assertEqual((await self.ai.filter(me,rows))[0],[])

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
        self.assertEqual((await self.ai.filter(me,rows))[0],[])            # it passed the casino control
        self.assertIn('lazy',self.model.penalized)

if __name__=='__main__': unittest.main()
