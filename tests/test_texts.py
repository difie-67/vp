"""Editable messages of the bot: formatting maths, and the whole path from the admin panel to a sent message."""
import json,os,re,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message
from texts import BOT,Rich,SLOT,check,cut,fill,realign,render,send,u16
from database import DomainError
from test_web import Api as WebCase,TOKEN

ROOT=Path(__file__).resolve().parent.parent
E=lambda t,o,n,**k:{'type':t,'offset':o,'length':n,**k}
part=lambda s,e:s.encode('utf-16-le')[e['offset']*2:(e['offset']+e['length'])*2].decode('utf-16-le')

class Formatting(unittest.TestCase):
    def test_fill_moves_formatting(self):
        t=Rich('🔥 «{a}» и {b} 😀',[E('custom_emoji',0,2,custom_emoji_id='1'),E('bold',4,3),E('custom_emoji',15,2,custom_emoji_id='2')])
        out=fill(t,a='Коты 🐈',b=Rich('x🎉',[E('custom_emoji',1,2,custom_emoji_id='3')]))
        self.assertEqual(out,'🔥 «Коты 🐈» и x🎉 😀')
        self.assertEqual([part(out,e) for e in out.entities],['🔥','Коты 🐈','😀','🎉'])
    def test_half_formatted_slot_and_untouched_braces(self):
        out=fill(Rich('a {name} b',[E('bold',0,5)]),name='Имя {other}')
        self.assertEqual((out,part(out,out.entities[0])),('a Имя {other} b','a Имя {other}'))
        self.assertEqual(fill(Rich('{x}'),y=1),'{x}')
    def test_cut(self):
        t=cut(Rich('ab😀cd',[E('custom_emoji',2,2,custom_emoji_id='1'),E('bold',0,6)]),3)
        self.assertEqual((t,t.entities),('ab',[E('bold',0,2)]))
    def test_realign_keeps_what_is_still_there(self):
        old=Rich('🔥 Привет, мир 😀',[E('custom_emoji',0,2,custom_emoji_id='1'),E('bold',3,6),E('custom_emoji',15,2,custom_emoji_id='2')])
        new=realign(old,'🔥 Привет, большой мир! 😀')
        self.assertEqual([part(new,e) for e in new.entities],['🔥','Привет','😀'])
        self.assertEqual([part(x,e) for x in [realign(old,'Привет, мир')] for e in x.entities],['Привет'])
    def test_check(self):
        self.assertIsNone(check('a {x}','a {x}'));self.assertIsNone(check('a',''))
        self.assertIsNotNone(check('a',Rich('a',[E('bold',0,1)])))
        for bad in ('без вставки','{x} {y}','{x}'+'я'*1000):
            with self.assertRaises(DomainError): check('a {x}',bad)
    def test_code_and_catalogue_agree(self):
        code=''.join((ROOT/f).read_text('utf-8') for f in ('handlers/bot.py','telegram_service.py','scheduler.py','autopilot.py','web.py'))
        used=set(re.findall(r"'(b_[a-z]+\.[a-z_]+)'",code))-{'b_card.st_'}
        used|={'b_card.st_'+s for s in ('pending','approved','completed','cancelled')}
        self.assertEqual(used,set(BOT['texts']));self.assertEqual({k.split('.')[0] for k in used},set(BOT['groups']))

class Sending(unittest.IsolatedAsyncioTestCase):
    async def test_refused_formatting_still_arrives(self):
        for error,calls in (('ENTITY_TEXT_INVALID',2),('chat not found',1)):
            m=AsyncMock(side_effect=[TelegramBadRequest(method=None,message=error),'ok'])
            if calls==2: self.assertEqual(await send(m,5,text=Rich('a',[E('bold',0,1)])),'ok')
            else:
                with self.assertRaises(TelegramBadRequest): await send(m,5,text=Rich('a',[E('bold',0,1)]))
            self.assertEqual(m.await_count,calls)

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'),'set TEST_DATABASE_URL to a disposable database')
class Editing(WebCase):
    async def asyncSetUp(self):
        from main import build
        await super().asyncSetUp();await self.db.pool.execute('TRUNCATE ui_texts')
        real=build(self.client.app['config'].__class__('123:token','x','https://x.example','s'*20,'forward',1,frozenset({42})))
        self.addAsyncCleanup(self.close_real,real);self.dp=real['dp'];self.tg=real['bot'];self.sent=[]
        async def call(bot,method,timeout=None):
            self.sent.append(method)
            ents=[e for e in getattr(method,'entities',None) or [] if self.premium or e.type!='custom_emoji']
            return Message.model_validate({'message_id':1,'date':0,'chat':{'id':42,'type':'private'},'text':getattr(method,'text','') or '-','entities':ents})
        self.premium=True;self.tg.session=AsyncMock(side_effect=call)
        self.client.app._state.update(dp=self.dp,bot=self.tg)
    async def close_real(self,real):
        self.dp.sub_routers.clear();self.router()._parent_router=None
    def router(self):
        from handlers.bot import router
        return router
    async def write(self,uid,text,entities=()):
        from aiogram.types import Update
        user={'id':uid,'is_bot':False,'first_name':'A'}
        await self.dp.feed_update(self.tg,Update.model_validate({'update_id':1,'message':{'message_id':2,'date':0,'from':user,'chat':{'id':uid,'type':'private'},
            'text':text,'entities':list(entities)}}),config=self.client.app['config'],db=self.db,moderator=None)
    async def test_from_panel_to_message(self):
        key='b_start.hello'
        self.assertEqual((await self.call(7,'POST','/admin/texts/compose',{'key':key}))[0],409)
        self.assertEqual((await self.call(42,'POST','/admin/texts/compose',{'key':'search.find'}))[0],409)
        self.assertEqual((await self.call(42,'POST','/admin/texts/compose',{'key':key}))[0],200)
        self.assertEqual(self.sent[-1].text,BOT['texts'][key])
        await self.write(42,'Мои каналы')                                  # a menu key is not the new text
        self.assertIsNone(await self.db.ui_text(key))
        await self.write(42,'🔥 Привет @someone',[E('custom_emoji',0,2,custom_emoji_id='77'),E('mention',10,8)])
        self.assertFalse(any('заменил' in (x.text or '') for x in self.sent))
        self.sent.clear();await self.write(9,'/start')
        self.assertEqual((self.sent[0].text,[(e.type,e.custom_emoji_id) for e in self.sent[0].entities]),('🔥 Привет @someone',[('custom_emoji','77')]))
        st,res=await self.call(42,'GET','/admin/texts');self.assertEqual(res['entities'],{key:[E('custom_emoji',0,2,custom_emoji_id='77')]})
        st,res=await self.call(42,'PUT','/admin/texts',{'key':key,'value':'🔥 Приветик'})
        self.assertEqual((res['value'],res['entities']),('🔥 Приветик',[E('custom_emoji',0,2,custom_emoji_id='77')]))
        await self.call(42,'PUT','/admin/texts',{'key':key,'value':None});self.assertEqual(await render(self.db,key),BOT['texts'][key])
        self.assertNotIn('b_start.hello',await (await self.client.get('/')).text())
    async def test_wrong_slots_no_premium_and_expiry(self):
        key='b_req.withdrawn';ask=lambda:self.call(42,'POST','/admin/texts/compose',{'key':key})
        await ask();await self.write(42,'без вставок');self.assertIn('{channel}, {partner}',self.sent[-1].text)
        self.premium=False;await self.write(42,'😀 {partner} передумал, {channel}',[E('custom_emoji',0,2,custom_emoji_id='5'),E('bold',3,9)])
        self.assertIn('Telegram Premium есть у владельца',self.sent[-1].text)
        text=await render(self.db,key,partner='Коты',channel='Мой');self.assertEqual((text,part(text,text.entities[1])),('😀 Коты передумал, Мой','Коты'))
        await ask();await self.write(42,'/cancel');await self.write(42,'{partner} {channel}')
        self.assertEqual((await self.db.ui_text(key))['value'][0],'😀')
        await ask();ctx=self.dp.fsm.get_context(bot=self.tg,chat_id=42,user_id=42);await ctx.update_data(at=0)
        await self.write(42,'{partner} {channel}');self.assertIn('получаса',self.sent[-1].text)
    async def test_every_original_is_rendered(self):
        for key,text in BOT['texts'].items():
            out=await render(self.db,key,**{s:'ок' for s in SLOT.findall(text)});self.assertNotRegex(out,r'\{\w+\}')

for name in [n for n in dir(WebCase) if n.startswith('test_')]: setattr(Editing,name,None)
del WebCase
