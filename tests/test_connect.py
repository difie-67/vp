"""Connecting a channel in the chat and in the app, linked names, "is the AI alive", moving the database."""
import asyncio,os,sys,time,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from aiogram.types import Message,Update
from ai import Moderator,RateLimited
from database import Database
from telegram_service import chan,chan_list,pick_channel_button
from test_ai import FakeModel
from test_events import TABLES
from test_web import Api as WebCase,fake_bot
from texts import Rich,fill,join,linked
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'tools'))

DB=os.getenv('TEST_DATABASE_URL')
part=lambda s,e:s.encode('utf-16-le')[e['offset']*2:(e['offset']+e['length'])*2].decode('utf-16-le')

class Names(unittest.TestCase):
    def test_links_sit_on_the_names(self):
        a,b={'title':'Коты 🐈','username':'cats'},{'title':'Тайный','username':None}
        out=fill(Rich('🔥 «{x}» и {all}!'),x=chan(a),all=chan_list([a,b]))
        self.assertEqual(out,'🔥 «Коты 🐈» и «Коты 🐈», «Тайный»!')
        self.assertEqual([(part(out,e),e['url']) for e in out.entities],[('Коты 🐈','https://t.me/cats')]*2)
        self.assertTrue(chan_list([a]*11).endswith(' и другие'));self.assertEqual(join([]),'')
    def test_button_rights(self):
        r=pick_channel_button().request_chat;on=lambda x:{k for k,v in x.model_dump().items() if v}
        self.assertEqual(on(r.bot_administrator_rights),{'can_post_messages','can_delete_messages'})
        self.assertLess(on(r.bot_administrator_rights),on(r.user_administrator_rights));self.assertTrue(r.chat_is_channel)

@unittest.skipUnless(DB,'set TEST_DATABASE_URL to a disposable database')
class Connect(WebCase):
    async def asyncSetUp(self):
        from main import build
        import handlers.bot as hb
        await super().asyncSetUp();await self.db.pool.execute('TRUNCATE ui_texts')
        hb.RECENT.clear();self.sent=[];self.fake=fake_bot()
        cfg=self.client.app['config'];real=build(cfg.__class__('123:token','x','https://x.example','s'*20,'forward',1))
        self.dp,self.tg=real['dp'],real['bot']
        self.addCleanup(lambda:(self.dp.sub_routers.clear(),setattr(hb.router,'_parent_router',None)))
        async def call(bot,method,timeout=None):
            name=type(method).__name__
            if name=='GetMe': return NS(username='vpbot',id=1)
            if name=='GetChat': return await self.fake.get_chat(method.chat_id)
            if name=='GetChatMember': return await self.fake.get_chat_member()
            if name=='GetChatMemberCount': return 500
            if name=='SavePreparedKeyboardButton': return NS(id='prep1')
            if name=='ForwardMessage': return await self.fake.forward_message(method.chat_id,method.from_chat_id,method.message_id)
            self.sent.append(method)
            return Message.model_validate({'message_id':1,'date':0,'chat':{'id':7,'type':'private'},'text':'-'})
        self.tg.session=AsyncMock(side_effect=call);self.client.app._state.update(dp=self.dp,bot=self.tg)
    async def feed(self,**u):
        await self.dp.feed_update(self.tg,Update.model_validate({'update_id':1,**u}),config=self.client.app['config'],db=self.db,moderator=None)
    def msg(self,uid=7,**k):
        return {'message_id':2,'date':1,'from':{'id':uid,'is_bot':False,'first_name':'A'},'chat':{'id':uid,'type':'private'},**k}
    def fwd(self,cid,name,mid=5): return {'forward_origin':{'type':'channel','date':1,'chat':{'id':cid,'type':'channel','title':name},'message_id':mid}}
    async def press(self,data,uid=7):
        await self.feed(callback_query={'id':'1','chat_instance':'1','from':{'id':uid,'is_bot':False,'first_name':'A'},'data':data,
            'message':{'message_id':3,'date':1,'chat':{'id':uid,'type':'private'},'text':'x'}})
    def last(self): return [x for x in self.sent if getattr(x,'text',None)][-1]
    async def channel(self,name='Alpha'): return await self.db.pool.fetchrow('SELECT * FROM channels WHERE title=$1',name)

    async def test_pick_post_done(self):
        await self.feed(message=self.msg(text='/start'))
        keys=[b for row in self.last().reply_markup.keyboard for b in row]
        self.assertTrue(keys[0].request_chat);self.assertFalse(any(b.web_app or 'Открыть' in b.text for b in keys))
        await self.feed(message=self.msg(chat_shared={'request_id':1,'chat_id':-1001}))
        self.assertIn('«Alpha» подключён',self.last().text);self.assertEqual(self.last().entities[0].url,'https://t.me/alpha')
        await self.feed(message=self.msg(text='ну и что'));self.assertIn('Жду РТ-пост',self.last().text)
        await self.feed(message=self.msg(**self.fwd(-1001,'Alpha'),photo=[{'file_id':'p','file_unique_id':'u','width':1,'height':1}],caption='Мой канал'))
        self.assertIn('НЕ рекламируете',self.last().text)
        await self.press('dni:none');ch=await self.channel()
        self.assertEqual((ch['owner_id'],ch['promo_post_message_id'],ch['promo_text'],ch['min_subs'],ch['vp_duration_hours'],ch['dni_words']),(7,5,'Мой канал',0,24,[]))
        self.assertIn('Готово',self.last().text);self.assertIn(f"?edit={ch['id']}",str(self.last().reply_markup))
        await self.feed(message=self.msg(text='/start'));self.assertIn('С возвращением',self.last().text)
    async def test_forward_out_of_the_blue_and_link(self):
        await self.feed(message=self.msg(text='привет'));self.assertEqual(self.sent,[])
        await self.feed(message=self.msg(**self.fwd(-1001,'Alpha'),text='Пост'));await self.feed(message=self.msg(text='Казино, ставки'))
        self.assertEqual((await self.channel())['dni_words'],['казино','ставки'])
        await self.feed(message=self.msg(text='/add'));await self.feed(message=self.msg(text='https://t.me/beta/6'));await self.feed(message=self.msg(text='нет'))
        self.assertEqual(((await self.channel('Beta'))['promo_post_message_id'],(await self.channel('Beta'))['dni_words']),(6,[]))
        await self.feed(message=self.msg(text='🔍 Искать ВП'));self.assertIn('Для какого канала',self.last().text)
        await self.feed(message=self.msg(text='Мои каналы'));self.assertIn('Beta',self.last().text)
    async def test_replace_post_keeps_conditions(self):
        await self.db.register(7,-1001,'Alpha','alpha',500,[],['казино'],300,12,1,promo={'text':'a'});cid=(await self.channel())['id']
        await self.feed(message=self.msg(**self.fwd(-1001,'Alpha',9),text='Новый'));self.assertIn('новым РТ-постом',self.last().text)
        await self.press(f'repromo:{cid}:9',uid=8);self.assertEqual((await self.channel())['promo_post_message_id'],1)      # not the owner
        await self.press(f'repromo:{cid}:9');ch=await self.channel()
        self.assertEqual((ch['promo_post_message_id'],ch['min_subs'],ch['vp_duration_hours'],ch['dni_words']),(9,300,12,['казино']))
    async def test_no_rights_foreign_channel_and_menu_in_the_middle(self):
        self.fake.get_chat_member=AsyncMock(return_value=NS(status='left',can_post_messages=False,can_delete_messages=False))
        with patch('handlers.bot.asyncio.sleep',new=AsyncMock()): await self.feed(message=self.msg(chat_shared={'request_id':1,'chat_id':-1001}))
        self.assertIn('права публикации',self.last().text);self.assertIn('startchannel&admin=post_messages+delete_messages',str(self.last().reply_markup))
        self.fake.get_chat_member=fake_bot().get_chat_member
        await self.db.register(8,-1002,'Beta','beta',500,[],[],0,24,1)
        with patch('handlers.bot.asyncio.sleep',new=AsyncMock()): await self.feed(message=self.msg(chat_shared={'request_id':1,'chat_id':-1002}))
        self.assertIn('другим администратором',self.last().text)
        await self.feed(message=self.msg(text='/add'));await self.feed(message=self.msg(text='Заявки'));self.assertIn('Открытых заявок нет',self.last().text)
        await self.feed(message=self.msg(text='просто слова'));self.assertIn('Открытых заявок нет',self.last().text)       # the dialogue is over
    async def test_added_by_hand_speaks_once(self):
        user={'id':7,'is_bot':False,'first_name':'A'};me={'id':1,'is_bot':True,'first_name':'b'}
        full=dict.fromkeys(('can_be_edited','is_anonymous','can_manage_chat','can_manage_video_chats','can_restrict_members','can_promote_members','can_change_info',
            'can_invite_users','can_post_stories','can_edit_stories','can_delete_stories','can_send_welcome_messages'),False)
        up={'chat':{'id':-1001,'type':'channel','title':'Alpha'},'from':user,'date':1,'old_chat_member':{'status':'left','user':me},
            'new_chat_member':{'status':'administrator','user':me,**full,'can_post_messages':True,'can_delete_messages':True}}
        real=asyncio.sleep
        with patch('handlers.bot.asyncio.sleep',new=lambda s:real(.05)):
            await asyncio.gather(self.feed(my_chat_member=up),self.feed(message=self.msg(chat_shared={'request_id':1,'chat_id':-1001})))
            self.assertEqual(sum('подключён' in (x.text or '') for x in self.sent if hasattr(x,'text')),1)
            import handlers.bot as hb
            hb.RECENT.clear();self.sent.clear();await self.feed(my_chat_member=up);self.assertIn('подключён',self.last().text)
        self.assertIn('my_chat_member',self.dp.resolve_used_update_types())
    async def test_in_the_app(self):
        st,res=await self.call(7,'POST','/connect',{});self.assertEqual((st,res),(200,{'button':'prep1','link':'https://t.me/vpbot?startchannel&admin=post_messages+delete_messages'}))
        self.assertIsNone((await self.call(7,'GET','/connect'))[1]['channel'])
        await self.feed(message=self.msg(chat_shared={'request_id':1,'chat_id':-1001}))
        self.assertEqual((await self.call(7,'GET','/connect'))[1]['channel'],{'title':'Alpha','username':'alpha','id':None})
        self.assertIsNone((await self.call(8,'GET','/connect'))[1]['channel'])
        self.assertEqual((await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'}))[0],200)
        self.assertIsNone((await self.call(7,'GET','/connect'))[1]['channel'])
        n=len(self.sent);await self.feed(message=self.msg(text='спасибо'));self.assertEqual(len(self.sent),n)

@unittest.skipUnless(DB,'set TEST_DATABASE_URL to a disposable database')
class Health(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(DB);await self.db.pool.execute(f'TRUNCATE {TABLES} RESTART IDENTITY CASCADE')
        self.model=FakeModel();self.m=Moderator(self.db,self.model)
    async def asyncTearDown(self): await self.db.pool.close()
    async def state(self): return (await self.m.health())['state']
    async def test_states(self):
        self.assertEqual(await self.state(),'idle')
        self.m.probe();self.assertEqual(await self.state(),'busy');await self.m.probing
        h=await self.m.health();self.assertEqual((h['state'],h['today'],h['error']),('ok',1,None));self.assertTrue(h['last_ok'])
        self.assertEqual(await self.db.pool.fetchval('SELECT count(*) FROM ai_verdicts'),0)
        self.m=Moderator(self.db,self.model);self.assertEqual(await self.state(),'ok')                       # after a restart
        for _ in range(4): await self.db.add_ai_log('m',1,False,'сбой',None,None)
        h=await self.m.health();self.assertEqual((h['state'],h['error']),('down','сбой'))
        await self.db.pool.execute("UPDATE ai_log SET created_at=created_at-interval '2 hours'");self.assertEqual(await self.state(),'idle')
        self.model.paused,self.model.paused_until=True,time.time()+60
        try: self.assertEqual(await self.state(),'limit')
        finally: self.model.paused=False
    async def test_probe_stops_at_the_limit(self):
        self.model.chat=AsyncMock(side_effect=RateLimited('x'));self.m.probe();await self.m.probing;self.assertEqual(self.model.chat.await_count,1)
    async def test_chat_card_says_it_was_not_checked(self):
        from unittest.mock import AsyncMock as A
        from handlers.bot import show_candidate
        a=await self.db.register(1,-1,'А','a',10,[],['казино'],0,24,1,promo={'text':'x','entities':[]});await self.db.register(2,-2,'Б','b',10,[],[],0,24,2,promo={'text':'y','entities':[]})
        self.model.paused,self.model.paused_until=True,time.time()+60;m=NS(answer=A(),answer_photo=A())
        await show_candidate(m,1,a,self.db,ai=self.m);text=m.answer.await_args.args[0]
        self.assertIn('не проверен',text);self.assertIn('Б',text)
        e=m.answer.await_args.kwargs['entities'][0];self.assertEqual(part(text,e.model_dump()),'Б')       # the link has moved with the name
    async def test_why_nobody_was_asked(self):
        a=await self.db.register(1,-1,'А','a',10,[],[],0,24,1);await self.db.register(2,-2,'Б','b',10,[],[],0,24,1)
        await self.m.select(await self.db.owned(1,a),await self.db.candidates(1,a))
        s=(await self.m.health())['search'];self.assertEqual((s['found'],s['free'],s['unknown']),(1,1,0))

@unittest.skipUnless(DB,'set TEST_DATABASE_URL to a disposable database')
class Move(unittest.IsolatedAsyncioTestCase):
    async def test_copy(self):
        import asyncpg
        from move_db import move,TABLES as ALL
        db=await Database.connect(DB);await db.pool.execute(f'TRUNCATE {TABLES} RESTART IDENTITY CASCADE')
        a=await db.register(1,-1,'А','a',10,[],['x'],0,24,1,promo={'text':'т','entities':[{'type':'bold','offset':0,'length':1}]})
        b=await db.register(2,-2,'Б',None,10,[],[],0,24,2);await db.set_banner(1,a,b'\x89PNG','image/png')
        d,_,_=await db.swipe(1,a,b,'like');await db.decide(2,d['id'],True);await db.set_ui_text(1,'k','v',[{'type':'bold'}]);await db.touch_user(1,'n')
        self.assertEqual(set(ALL),{r[0] for r in await db.pool.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")})
        self.assertTrue(all(r[0] for r in await db.pool.fetch("SELECT relrowsecurity FROM pg_class WHERE relkind='r' AND relnamespace='public'::regnamespace")))
        await db.pool.execute('DROP DATABASE IF EXISTS vp_moved');await db.pool.execute('CREATE DATABASE vp_moved')
        target=DB.rsplit('/',1)[0]+'/vp_moved';quiet=lambda *_:None
        got=await move(DB,target,quiet);self.assertEqual((got['channels'],got['vp_deals'],got['post_queue'],got['channel_banners']),(2,1,2,1))
        new=await Database.connect(target)
        for t in ALL: self.assertEqual(sorted(map(str,await db.pool.fetch(f'SELECT * FROM {t}'))),sorted(map(str,await new.pool.fetch(f'SELECT * FROM {t}'))),t)
        self.assertGreater(await new.register(3,-3,'В','c',10,[],[],0,24,1),b);await new.pool.close()
        with self.assertRaises(RuntimeError): await move(DB,target,quiet)
        self.assertEqual(await db.pool.fetchval('SELECT count(*) FROM channels'),2);await db.pool.close()

@unittest.skipUnless(DB,'set TEST_DATABASE_URL to a disposable database')
class Backup(unittest.IsolatedAsyncioTestCase):
    async def test_save_and_restore(self):
        import shutil,tempfile
        from backup import TABLES as ALL,filled,load,restore,save
        db=await Database.connect(DB);run=db.pool.execute;await run(f'TRUNCATE {TABLES} RESTART IDENTITY CASCADE')
        tmp=tempfile.mkdtemp();self.addCleanup(shutil.rmtree,tmp,True)
        a=await db.register(1,-1,'А\n\t\\N "кот" 🐈','a',10,['т,1'],['x'],0,24,1,promo={'text':'т\\n\r\n','entities':[{'type':'bold','offset':0,'length':1}]})
        b=await db.register(2,-2,'Б',None,10,[],[],0,24,2);await db.set_banner(1,a,b'\x89PNG\n\x00','image/png')
        d,_,_=await db.swipe(1,a,b,'like');await db.decide(2,d['id'],True);await db.set_ui_text(1,'k','v',[{'type':'bold'}]);await db.touch_user(1,'n')
        async def dump(): return {t:sorted(map(str,await db.pool.fetch(f'SELECT * FROM {t}'))) for t in ALL}
        was=await dump();path,rows=await save(DB,tmp)
        self.assertEqual((rows['channels'],rows['post_queue'],await dump()),(2,2,was));self.assertEqual([x.name for x in Path(tmp).iterdir()],[path.name])
        c=await db.register(3,-3,'В','c',10,[],[],0,24,1);await run("UPDATE channels SET title='испорчено'");spoiled=await dump()
        with self.assertRaises(RuntimeError): await restore(DB,path)
        self.assertEqual(await dump(),spoiled)
        # a row the database refuses: nothing changes
        import json,zipfile
        m,data=load(path);bad=Path(tmp)/'bad.zip'
        with zipfile.ZipFile(bad,'w') as z:
            z.writestr('manifest.json',json.dumps(m))
            for t,x in data.items(): z.writestr(t+'.copy',x.replace(b'approved',b'nonsense') if t=='vp_deals' else x)
        import asyncpg
        with self.assertRaises(asyncpg.PostgresError): await restore(DB,bad,True)
        self.assertEqual(await dump(),spoiled)
        cut=Path(tmp)/'cut.zip';cut.write_bytes(path.read_bytes()[:-40])
        with self.assertRaises(RuntimeError): await restore(DB,cut,True)
        await restore(DB,path,True);self.assertEqual(await dump(),was);self.assertEqual((await filled(DB))['channels'],2)
        self.assertGreater(await db.register(3,-3,'В','c',10,[],[],0,24,1),c)
        await run('DROP DATABASE IF EXISTS vp_restored');await run('CREATE DATABASE vp_restored')
        target=DB.rsplit('/',1)[0]+'/vp_restored';await restore(target,path);self.assertEqual((await filled(target))['vp_deals'],1);await db.pool.close()

for name in [n for n in dir(WebCase) if n.startswith('test_')]: setattr(Connect,name,None)
del WebCase
