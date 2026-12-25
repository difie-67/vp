"""API tests against a disposable PostgreSQL (TEST_DATABASE_URL) with a fake Telegram bot."""
import io,os,unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from config import Config
from database import Database
from web import api_auth,routes
from test_core import payload

TOKEN='123:token'

def fake_bot(photo=True):
    def msg(mid):
        return NS(message_id=900+mid,media_group_id=None,content_type='photo' if photo else 'text',
                  photo=[NS(file_id='small'),NS(file_id=f'big{mid}')] if photo else None,video=None,animation=None,document=None,
                  text=None if photo else 'plain post',caption='Привет, это РТ-пост' if photo else None,entities=None,caption_entities=None,link_preview_options=None)
    chat=lambda cid,name:NS(id=cid,type='channel',title=name,username=name.lower(),has_protected_content=False)
    chats={'@alpha':chat(-1001,'Alpha'),'@beta':chat(-1002,'Beta')}
    chats.update({c.id:c for c in list(chats.values())})
    member=lambda **k:NS(status='administrator',can_post_messages=True,can_delete_messages=True,**k)
    return NS(id=1,get_chat=AsyncMock(side_effect=lambda ref:chats[ref]),get_chat_member=AsyncMock(side_effect=lambda *a:member()),
              get_chat_member_count=AsyncMock(return_value=500),forward_message=AsyncMock(side_effect=lambda chat_id,from_chat_id,message_id:msg(message_id)),
              delete_message=AsyncMock(),send_message=AsyncMock(),get_file=AsyncMock(return_value=NS(file_path='photos/f.jpg')),
              download_file=AsyncMock(return_value=io.BytesIO(b'\xff\xd8\xffJPEGDATA')))

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Api(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=await Database.connect(os.environ['TEST_DATABASE_URL'])
        await self.db.pool.execute('TRUNCATE post_queue,vp_deals,swipes,channels,user_prefs,users,banned_users,reports,ai_verdicts,ai_notes,ai_log,channel_banners RESTART IDENTITY CASCADE')
        self.bot=fake_bot()
        app=web.Application(middlewares=[api_auth])
        app.update(bg=set(),autopilot=NS(tick=AsyncMock()),config=Config(TOKEN,'x','https://x.example','s'*20,'forward',1,frozenset({42})),db=self.db,bot=self.bot,bot_username='vpbot')
        routes(app)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close();await self.db.pool.close()
    def h(self,uid):
        import time
        return {'X-Telegram-Init-Data':payload(TOKEN,uid,int(time.time()))}
    async def call(self,uid,method,path,body=None):
        r=await self.client.request(method,'/api'+path,json=body,headers=self.h(uid))
        return r.status,(await r.json() if r.content_type=='application/json' else await r.read())
    rules=dict(tags='арты',dni='',min_subs=0,duration=12)

    async def test_add_channel_and_admin_flow(self):
        st,res=await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        self.assertEqual(st,200,res)
        st,res=await self.call(42,'POST','/channels',{**self.rules,'post_link':'t.me/beta/6'})
        self.assertEqual(st,200,res)
        self.bot.delete_message.assert_awaited()          # the probe forward is removed from the chat
        st,chs=await self.call(42,'GET','/channels')
        self.assertEqual([c['rt_url'] for c in chs],['https://t.me/alpha/5','https://t.me/beta/6'])
        self.assertEqual(chs[0]['rt_text'],'Привет, это РТ-пост');self.assertTrue(chs[0]['photo'])
        a,b=chs[0]['id'],chs[1]['id']
        # normal mode: both channels belong to one owner -> no candidates, swipe refused
        self.assertEqual((await self.call(42,'GET',f'/channels/{a}/candidates'))[1]['items'],[])
        self.assertEqual((await self.call(42,'POST',f'/channels/{a}/swipe',{'target':b,'action':'like'}))[0],409)
        # admin mode on
        st,me=await self.call(42,'GET','/me');self.assertEqual((me['admin_available'],me['own_channels'],me['bot']),(True,False,'vpbot'))
        self.assertEqual((await self.call(42,'POST','/own_channels',{'enabled':True}))[0],200)
        st,cands=await self.call(42,'GET',f'/channels/{a}/candidates')
        cands=cands['items'];self.assertEqual([c['id'] for c in cands],[b]);self.assertTrue(cands[0]['own'])
        self.assertEqual((await self.call(42,'POST',f'/channels/{a}/swipe',{'target':b,'action':'like'}))[0],200)
        # notification carries the RT link as a button and text
        args,kw=self.bot.send_message.await_args
        self.assertIn('https://t.me/alpha/5',[e.url for e in kw['entities']]);self.assertIn('t.me/alpha/5',str(kw['reply_markup']))
        st,deals=await self.call(42,'GET','/deals')
        self.assertEqual((deals[0]['incoming'],deals[0]['partner']['id']),(True,a))
        self.assertEqual((await self.call(42,'POST',f"/deals/{deals[0]['id']}/decision",{'accept':True}))[0],200)
        self.assertEqual((await self.call(42,'GET','/deals'))[1][0]['status'],'approved')
        st,pic=await self.call(42,'GET',f'/channels/{a}/photo');self.assertEqual(pic,b'\xff\xd8\xffJPEGDATA')

    async def test_anybody_may_test_on_own_channels(self):
        a,b=[(await self.call(7,'POST','/channels',{**self.rules,'post_link':f'https://t.me/{x}/5'}))[1]['id'] for x in ('alpha','beta')]
        found=lambda:self.call(7,'GET',f'/channels/{a}/candidates')
        self.assertEqual((await found())[1]['items'],[])
        self.assertEqual((await self.call(7,'POST','/own_channels',{'enabled':True}))[0],200)
        me=(await self.call(7,'GET','/me'))[1];self.assertEqual((me['own_channels'],me['admin_available'],me['ai']),(True,False,None))
        self.assertEqual((await self.call(7,'GET','/admin/overview'))[0],409)                       # nothing of an admin comes with it
        self.assertEqual([x['id'] for x in (await found())[1]['items']],[b])
        self.assertEqual((await self.call(7,'POST',f'/channels/{a}/swipe',{'target':b,'action':'like'}))[0],200)
        did=(await self.call(7,'GET','/deals'))[1][0]['id'];self.assertEqual((await self.call(7,'POST',f'/deals/{did}/decision',{'accept':True}))[0],200)
        await self.db.pool.execute("UPDATE post_queue SET status='deleted'");self.assertEqual(await self.db.ratings([a,b]),{})
        await self.db.pool.execute('UPDATE channels SET owner_id=8 WHERE id=$1',b);self.assertEqual(len(await self.db.ratings([a,b])),2)

    async def test_bad_link_and_foreign_owner(self):
        self.assertEqual((await self.call(42,'POST','/channels',{**self.rules,'post_link':'nope'}))[0],409)
        await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        st,res=await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        self.assertEqual(st,409)
    async def test_replace_promo(self):
        st,res=await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        cid=res['id']
        body={**self.rules,'interval':15,'active':True,'post_link':'https://t.me/alpha/9'}
        self.assertEqual((await self.call(42,'PUT',f'/channels/{cid}',body))[0],200)
        self.assertEqual((await self.call(42,'GET','/channels'))[1][0]['rt_url'],'https://t.me/alpha/9')
        body['post_link']='https://t.me/beta/9'
        self.assertEqual((await self.call(42,'PUT',f'/channels/{cid}',body))[0],409)

    async def test_autopilot_api(self):
        st,res=await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        cid=res['id']
        st,ap=await self.call(42,'GET',f'/channels/{cid}/autopilot')
        self.assertEqual((st,ap['enabled'],ap['ready']),(200,False,[]))
        body={'enabled':True,'weekdays':[3],'time':'17:00','tz':'Europe/Moscow','quota':10,'gap':15}
        st,ap=await self.call(42,'PUT',f'/channels/{cid}/autopilot',body)
        self.assertEqual((st,ap['enabled'],ap['quota']),(200,True,10));self.assertIsNotNone(ap['next_run'])
        self.assertTrue((await self.call(42,'GET','/channels'))[1][0]['auto'])
        self.assertEqual((await self.call(42,'PUT',f'/channels/{cid}/autopilot',{**body,'tz':'Mars/Base'}))[0],400)
        self.assertEqual((await self.call(42,'PUT',f'/channels/{cid}/autopilot',{**body,'weekdays':[]}))[0],400)
        self.assertEqual((await self.call(7,'GET',f'/channels/{cid}/autopilot'))[0],409)
        st,ap=await self.call(42,'PUT',f'/channels/{cid}/autopilot',{**body,'mode':'now','no_limit':True})
        self.assertEqual((st,ap['mode'],ap['no_limit'],ap['next_run'],ap['taken']),(200,'now',True,None,0))
        for bad in ({'mode':'x'},{'no_limit':1}): self.assertEqual((await self.call(42,'PUT',f'/channels/{cid}/autopilot',{**body,**bad}))[0],400)

    async def test_postpone_and_policy_api(self):
        from datetime import datetime,timedelta,timezone
        await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        await self.call(42,'POST','/channels',{**self.rules,'post_link':'t.me/beta/6','policy':
            {'mode':'asap','days':[0,1,2,3,4,5,6],'from':'00:00','to':'23:59','tz':'UTC'}})
        st,chs=await self.call(42,'GET','/channels');a,b=chs[0]['id'],chs[1]['id']
        self.assertEqual((chs[0]['policy']['set'],chs[1]['policy']['set'],chs[1]['policy']['mode']),(False,True,'asap'))
        bad=await self.call(42,'PUT',f'/channels/{a}/policy',{'mode':'window','days':[],'from':'10:00','to':'12:00','tz':'UTC'})
        self.assertEqual(bad[0],400)
        st,ch=await self.call(42,'PUT',f'/channels/{a}/policy',{'mode':'asap','days':[1],'from':'10:00','to':'12:00','tz':'Europe/Moscow'})
        self.assertEqual((st,ch['policy']['set'],ch['tz'] if 'tz' in ch else 'Europe/Moscow'),(200,True,'Europe/Moscow'))
        await self.call(42,'POST','/own_channels',{'enabled':True})
        await self.call(42,'POST',f'/channels/{a}/swipe',{'target':b,'action':'like'})
        did=(await self.call(42,'GET','/deals'))[1][0]['id']
        self.assertEqual((await self.call(42,'POST',f'/deals/{did}/decision',{'accept':True,'at':'2020-01-01T00:00:00Z'}))[0],409)   # past
        self.assertEqual((await self.call(42,'POST',f'/deals/{did}/decision',{'accept':True,'at':'2026-12-31T10:00:00'}))[0],400)   # no zone
        at=(datetime.now(timezone.utc)+timedelta(days=2)).replace(microsecond=0)
        st,res=await self.call(42,'POST',f'/deals/{did}/decision',{'accept':True,'at':at.isoformat()})
        self.assertEqual(st,200);self.assertTrue(res['when'])
        text=self.bot.send_message.await_args.args[1]
        self.assertIn('отложили',text)

    async def test_delete_ban_overview(self):
        st,res=await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        cid=res['id']
        self.assertEqual((await self.call(7,'GET','/admin/overview'))[0],409)                 # not an admin
        st,ov=await self.call(42,'GET','/admin/overview')
        self.assertEqual((st,ov['stats']['channels'],ov['channels'][0]['owner']['id']),(200,1,7))
        # owner decides to show their profile on the card
        body={**self.rules,'interval':15,'active':True,'show_owner':True}
        await self.call(7,'PUT',f'/channels/{cid}',body)
        # admin bans the user: API closes for them, their card disappears
        self.assertEqual((await self.call(42,'POST','/admin/ban',{'user_id':42,'banned':True}))[0],409)   # admins cannot be banned
        self.assertEqual((await self.call(42,'POST','/admin/ban',{'user_id':7,'banned':True}))[0],200)
        self.assertEqual((await self.call(7,'GET','/channels'))[0],403)
        self.assertEqual((await self.call(42,'GET','/admin/overview'))[1]['channels'],[])
        self.assertEqual((await self.call(42,'POST','/admin/ban',{'user_id':7,'banned':False}))[0],200)
        self.assertEqual((await self.call(7,'GET','/channels'))[1],[])
    async def test_owner_delete_and_admin_delete(self):
        a=(await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'}))[1]['id']
        st,res=await self.call(7,'DELETE',f'/channels/{a}');self.assertEqual((st,res['ok']),(200,True))
        self.assertEqual((await self.call(7,'GET','/channels'))[1],[])
        b=(await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/beta/6'}))[1]['id']
        self.assertEqual((await self.call(7,'DELETE',f'/admin/channels/{b}'))[0],409)
        self.assertEqual((await self.call(42,'DELETE',f'/admin/channels/{b}'))[0],200)
        self.assertIn('Администратор удалил',self.bot.send_message.await_args.args[1])
    async def test_owner_profile_visibility(self):
        await self.call(42,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'})
        await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/beta/6'})
        a=(await self.call(42,'GET','/channels'))[1][0]['id'];b=(await self.call(7,'GET','/channels'))[1][0]['id']
        await self.call(42,'POST','/own_channels',{'enabled':False})
        st,c=await self.call(42,'GET',f'/channels/{a}/candidates');c=c['items'];self.assertEqual([x['id'] for x in c],[b])
        self.assertIsNone(c[0]['admin'])                                    # hidden by default
        await self.call(7,'PUT',f'/channels/{b}',{**self.rules,'interval':15,'active':True,'show_owner':True})
        st,c=await self.call(42,'GET',f'/channels/{a}/candidates')
        self.assertTrue(c['items'][0]['show_owner'])

    async def test_report_reaches_admin(self):
        cid=(await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'}))[1]['id']
        self.assertEqual((await self.call(7,'POST',f'/channels/{cid}/report'))[0],409)      # own channel
        self.bot.send_message.reset_mock()
        st,res=await self.call(8,'POST',f'/channels/{cid}/report');self.assertEqual((st,res['duplicate']),(200,False))
        args,kw=self.bot.send_message.await_args
        self.assertEqual(args[0],42)                                                       # the admin
        self.assertIn('Пожаловался: id 8',args[1]);self.assertIn('Владелец: ',args[1]);self.assertIn('adm:ban:8',str(kw['reply_markup']))
        self.bot.send_message.reset_mock()
        self.assertTrue((await self.call(8,'POST',f'/channels/{cid}/report'))[1]['duplicate'])
        self.bot.send_message.assert_not_awaited()                                          # no spam to admins
    async def test_prefs(self):
        self.assertTrue(all((await self.call(7,'GET','/me'))[1]['notify'].values()))
        for kind in ('edits','decisions'):
            self.assertEqual((await self.call(7,'POST','/prefs',{'kind':kind,'on':False}))[0],200)
        got=(await self.call(7,'GET','/me'))[1]['notify']
        self.assertEqual({k for k,v in got.items() if not v},{'edits','decisions'})
        await self.call(7,'POST','/prefs',{'kind':'decisions','on':True})
        self.assertTrue((await self.call(7,'GET','/me'))[1]['notify']['decisions'])
        self.assertEqual((await self.call(7,'POST','/prefs',{'kind':'nope','on':True}))[0],400)

    async def test_ai_admin_window(self):
        self.assertEqual((await self.call(7,'GET','/admin/ai'))[0],409)
        st,res=await self.call(42,'GET','/admin/ai');self.assertEqual((st,res['enabled']),(200,False))
        self.assertEqual((await self.call(42,'POST','/admin/ai/chat',{'messages':[{'role':'user','content':'привет'}]}))[0],409)
        self.assertEqual((await self.call(42,'POST','/admin/ai/notes',{'text':'  правило  '}))[0],200)
        st,res=await self.call(42,'GET','/admin/ai');self.assertEqual([n['text'] for n in res['notes']],['правило'])
        await self.call(42,'DELETE',f"/admin/ai/notes/{res['notes'][0]['id']}")
        self.assertEqual((await self.call(42,'GET','/admin/ai'))[1]['notes'],[])
    async def test_banner_and_broken_picture(self):
        cid=(await self.call(7,'POST','/channels',{**self.rules,'post_link':'https://t.me/alpha/5'}))[1]['id']
        url=f'/api/channels/{cid}/banner'
        r=await self.client.put(url,data=b'<html>no</html>',headers=self.h(7));self.assertEqual(r.status,409)
        r=await self.client.put(url,data=b'\x89PNG\r\n\x1a\n123',headers=self.h(8));self.assertEqual(r.status,409)   # not the owner
        before=(await self.call(7,'GET','/channels'))[1][0]['photo']
        r=await self.client.put(url,data=b'\x89PNG\r\n\x1a\n123',headers=self.h(7));body=await r.json()
        self.assertEqual((r.status,body['banner']),(200,True));self.assertNotEqual(body['photo'],before)
        self.assertEqual((await self.call(7,'GET',f'/channels/{cid}/photo'))[1],b'\x89PNG\r\n\x1a\n123')
        st,body=await self.call(7,'DELETE',f'/channels/{cid}/banner');self.assertEqual((body['banner'],body['photo']),(False,before))
        from web import PHOTOS
        PHOTOS.clear();self.bot.download_file.return_value=io.BytesIO(b'not a picture')
        self.assertEqual((await self.client.get(f'/api/channels/{cid}/photo',headers=self.h(7))).status,404)
    async def test_admin_reset(self):
        self.assertEqual((await self.call(7,'POST','/admin/forget',{}))[0],409)
        self.assertEqual((await self.call(42,'POST','/admin/forget',{'bans':True}))[0],200)

