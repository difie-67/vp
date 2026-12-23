import unittest
import hashlib,hmac,json
from urllib.parse import urlencode
from matching import compatible,parse_words
from auth import validate_init_data
from telegram_service import parse_post_link,post_url,extract_promo
from linkpreview import allowed
from database import DomainError
from types import SimpleNamespace

def payload(token,uid=123,timestamp=1000):
    d={'auth_date':str(timestamp),'user':json.dumps({'id':uid}), 'query_id':'x'}
    key=hmac.new(b'WebAppData',token.encode(),hashlib.sha256).digest()
    d['hash']=hmac.new(key,'\n'.join(f'{k}={v}' for k,v in sorted(d.items())).encode(),hashlib.sha256).hexdigest()
    return urlencode(d)

class Auth(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(validate_init_data(payload('token'),'token',1000),123)
    def test_forgery(self):
        with self.assertRaises(ValueError): validate_init_data(payload('token').replace('123','999'),'token',1000)
    def test_expired(self):
        with self.assertRaises(ValueError): validate_init_data(payload('token'),'token',100000)
    def test_duplicate(self):
        with self.assertRaises(ValueError): validate_init_data(payload('token')+'&auth_date=1000','token',1000)

class Match(unittest.TestCase):
    def setUp(self):
        self.a=dict(id=1,owner_id=1,is_active=True,subs_count=100,min_subs=50,title='Genshin conf',tags=['геншин'],dni_words=[])
        self.b=dict(id=2,owner_id=2,is_active=True,subs_count=60,min_subs=100,title='Арт конфа',tags=['арты'],dni_words=[])
    def test_match(self): self.assertTrue(compatible(self.a,self.b))
    def test_mutual_threshold(self):
        self.b['min_subs']=101
        self.assertFalse(compatible(self.a,self.b))
    def test_dni(self):
        self.b['dni_words']=['genshin']   # plain DNI words are matched against the title; meaning is the AI's job
        self.assertFalse(compatible(self.a,self.b))
    def test_title_dni(self):
        self.a['dni_words']=['арт']
        self.assertFalse(compatible(self.a,self.b))
    def test_owner(self):
        self.b['owner_id']=1
        self.assertFalse(compatible(self.a,self.b))
    def test_parse(self):
        self.assertEqual(parse_words('#Арты, арты, ГЕНШИН'),['арты','геншин'])

    def test_admin_same_owner(self):
        self.b['owner_id']=1
        self.assertTrue(compatible(self.a,self.b,True))
        self.assertFalse(compatible(self.a,dict(self.a),True))  # the very same channel never matches

class Links(unittest.TestCase):
    def test_public(self):
        self.assertEqual(parse_post_link('https://t.me/my_channel/42'),('@my_channel',42))
        self.assertEqual(parse_post_link('t.me/my_channel/42?single'),('@my_channel',42))
    def test_private(self):
        self.assertEqual(parse_post_link('https://t.me/c/1234567890/7'),(-1001234567890,7))
    def test_bad(self):
        for bad in ('https://t.me/my_channel','https://example.com/a/1','hello','https://t.me/s/12345'):
            with self.assertRaises(DomainError): parse_post_link(bad)
    def test_url(self):
        self.assertEqual(post_url(dict(username='abc',tg_channel_id=-1001,promo_post_message_id=5)),'https://t.me/abc/5')
        self.assertEqual(post_url(dict(username=None,tg_channel_id=-1001234567890,promo_post_message_id=5)),'https://t.me/c/1234567890/5')

class Promo(unittest.TestCase):
    def msg(self,**kw):
        base=dict(media_group_id=None,content_type='photo',photo=[SimpleNamespace(file_id='s'),SimpleNamespace(file_id='big')],
                  video=None,animation=None,document=None,text=None,caption='hello',caption_entities=None,entities=None,link_preview_options=None)
        return SimpleNamespace(**{**base,**kw})
    def test_photo(self):
        self.assertEqual(extract_promo(self.msg()),{'text':'hello','media':'photo','photo_id':'big','photo_uid':None,'entities':[],'link':None})
    def test_video_thumbnail(self):
        m=self.msg(content_type='video',photo=None,video=SimpleNamespace(thumbnail=SimpleNamespace(file_id='t')))
        self.assertEqual(extract_promo(m)['photo_id'],'t')
    def test_album(self):
        with self.assertRaises(DomainError): extract_promo(self.msg(media_group_id='1'))

    def test_entities_and_hidden_link(self):
        ent=lambda **k:SimpleNamespace(model_dump=lambda **_:k)
        m=self.msg(photo=None,content_type='text',text='\u200bHi 😀 premium',caption=None,
                   entities=[ent(type='text_link',offset=0,length=1,url='https://telegra.ph/x'),ent(type='custom_emoji',offset=4,length=2,custom_emoji_id='55')])
        r=extract_promo(m)
        self.assertEqual(r['link'],'https://telegra.ph/x');self.assertEqual(r['entities'][1]['custom_emoji_id'],'55')
        m.link_preview_options=SimpleNamespace(is_disabled=True,url=None)
        self.assertIsNone(extract_promo(m)['link'])

class Ssrf(unittest.TestCase):
    def test_allowed(self):
        self.assertTrue(allowed('https://telegra.ph/file/a.jpg'))
        for bad in ('http://127.0.0.1/a','http://10.0.0.5/','http://169.254.169.254/latest','file:///etc/passwd','https://example.com:8080/','http://[::1]/'):
            self.assertFalse(allowed(bad),bad)

class Slots(unittest.TestCase):
    def test_next_thursday(self):
        from datetime import datetime,time,timezone
        from autopilot import next_slot
        friday=datetime(2026,12,18,10,0,tzinfo=timezone.utc)          # Fri
        slot=next_slot([3],time(17,0),'Europe/Moscow',friday)
        self.assertEqual((slot.weekday(),slot.hour),(3,17));self.assertEqual(slot.astimezone(timezone.utc).hour,14)
        self.assertEqual(slot.date().isoformat(),'2026-12-24')
        same_day_before=datetime(2026,12,24,13,0,tzinfo=timezone.utc)
        self.assertEqual(next_slot([3],time(17,0),'Europe/Moscow',same_day_before).date().isoformat(),'2026-12-24')
        self.assertEqual(next_slot([3],time(17,0),'Europe/Moscow',slot).date().isoformat(),'2026-12-31')

class Window(unittest.TestCase):
    def pol(self,**k):
        from datetime import time
        return {'mode':'window','days':(3,),'from':time(12,0),'to':time(20,0),'tz':'Europe/Moscow',**k}
    def test_asap_untouched(self):
        from datetime import datetime,timezone
        from schedule import next_allowed
        t=datetime(2026,12,20,2,0,tzinfo=timezone.utc)
        self.assertEqual(next_allowed(self.pol(mode='asap'),t),t)
    def test_before_inside_after(self):
        from datetime import datetime,timezone
        from schedule import next_allowed
        utc=timezone.utc
        sun=datetime(2026,12,20,9,0,tzinfo=utc)                       # Sunday -> Thursday 24th, 12:00 MSK = 09:00 UTC
        self.assertEqual(next_allowed(self.pol(),sun),datetime(2026,12,24,9,0,tzinfo=utc))
        inside=datetime(2026,12,24,12,0,tzinfo=utc)                   # 15:00 MSK Thursday
        self.assertEqual(next_allowed(self.pol(),inside),inside)
        early=datetime(2026,12,24,5,0,tzinfo=utc)                     # 08:00 MSK Thursday -> same day 12:00
        self.assertEqual(next_allowed(self.pol(),early),datetime(2026,12,24,9,0,tzinfo=utc))
        late=datetime(2026,12,24,18,0,tzinfo=utc)                     # 21:00 MSK -> next Thursday
        self.assertEqual(next_allowed(self.pol(),late),datetime(2026,12,31,9,0,tzinfo=utc))

class KeepAwake(unittest.IsolatedAsyncioTestCase):
    async def test_ping(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from main import keep_awake
        hits=[]
        async def health(r): hits.append(r.path);return web.Response(status=200 if len(hits)==1 else 503)
        app=web.Application();app.router.add_get('/health',health)
        server=TestServer(app);await server.start_server();url=str(server.make_url('')).rstrip('/')
        self.assertEqual(await keep_awake(url),200)
        with self.assertLogs('main','WARNING'): self.assertEqual(await keep_awake(url),503)
        await server.close()
        with self.assertLogs('main','WARNING'): self.assertIsNone(await keep_awake(url))   # a dead address must not raise
        self.assertEqual(hits,['/health']*2)
    def test_switch(self):
        import os
        from unittest.mock import patch
        from config import Config
        env=dict(BOT_TOKEN='t',DATABASE_URL='d',PUBLIC_URL='https://x',WEBHOOK_SECRET='s'*20)
        for value,on in ((None,True),('1',True),('0',False),('off',False)):
            with patch('config.load_dotenv'),patch.dict(os.environ,{**env,**({} if value is None else {'KEEP_AWAKE':value})},clear=True):
                self.assertEqual(Config.load().keep_awake,on)
