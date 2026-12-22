"""Banned users get no answer at all; everyone else is remembered for the admin overview."""
from aiogram import BaseMiddleware

class Guard(BaseMiddleware):
    async def __call__(self,handler,event,data):
        user=getattr(event,'from_user',None)
        db,config=data['db'],data['config']
        if user:
            if user.id in db.banned and user.id not in config.admin_ids:
                return None
            await db.touch_user(user.id,user.username,user.first_name,user.last_name)
        return await handler(event,data)
