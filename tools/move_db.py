"""Copy all data of the bot into another PostgreSQL (for example, from Render to Supabase).

    python tools/move_db.py

Asks for both connection strings without showing them. The old database is only read. The new one must have no data
of the bot yet. Stop the bot first: otherwise what happens during the copy stays in the old database only."""
import asyncio
import getpass
import os
import sys
from pathlib import Path
import asyncpg

ROOT=Path(__file__).resolve().parent.parent
# parents before children: later tables refer to earlier ones
TABLES=('channels','users','user_prefs','banned_users','swipes','vp_deals','post_queue','autopilot','reports',
        'channel_banners','ai_verdicts','ai_notes','ai_log','ui_texts')

async def columns(c,table):
    return [r['column_name'] for r in await c.fetch("""SELECT column_name FROM information_schema.columns
        WHERE table_schema=current_schema() AND table_name=$1 ORDER BY ordinal_position""",table)]

async def move(source,target,say=print):
    """-> {table: rows}. Everything or nothing: an error leaves the new database without data."""
    old=await asyncpg.connect(source,timeout=30)
    try:
        new=await asyncpg.connect(target,timeout=30)
        try:
            await new.execute((ROOT/'schema.sql').read_text('utf-8'))
            for t in TABLES:
                if await new.fetchval(f'SELECT EXISTS(SELECT 1 FROM {t})'):
                    raise RuntimeError(f'В новой базе уже есть данные (таблица {t}). Ничего не скопировано.')
            done={}
            async with old.transaction(isolation='repeatable_read',readonly=True),new.transaction():
                for t in TABLES:
                    have=await columns(old,t)
                    if not have: say(f'{t}: в старой базе нет, пропускаю');continue
                    cols=[x for x in await columns(new,t) if x in have]
                    lost=set(have)-set(cols)
                    if lost: raise RuntimeError(f'{t}: в новой схеме нет колонок {sorted(lost)}')
                    rows=await old.fetch(f"SELECT {','.join(cols)} FROM {t}")
                    if rows: await new.copy_records_to_table(t,records=rows,columns=cols)
                    done[t]=await new.fetchval(f'SELECT count(*) FROM {t}')
                    if done[t]!=len(rows): raise RuntimeError(f'{t}: было {len(rows)}, стало {done[t]}')
                    if 'id' in cols:      # new rows must get numbers after the copied ones
                        await new.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'),coalesce((SELECT max(id) FROM {t}),0)+1,false)")
                    say(f'{t}: {done[t]}')
            return done
        finally: await new.close()
    finally: await old.close()

if __name__=='__main__':
    source=os.getenv('OLD_DATABASE_URL') or getpass.getpass('Старая база, External Database URL из Render (ввод не виден): ').strip()
    target=os.getenv('NEW_DATABASE_URL') or getpass.getpass('Новая база, Session pooler из Supabase (ввод не виден): ').strip()
    if ':6543' in target: sys.exit('Это Transaction pooler (порт 6543), бот с ним не работает. Нужен Session pooler, порт 5432.')
    if source==target: sys.exit('Это одна и та же база.')
    try: asyncio.run(move(source,target))
    except (OSError,asyncio.TimeoutError,ValueError,RuntimeError,asyncpg.PostgresError) as e:
        sys.exit(f'Не получилось: {type(e).__name__}: {e}')
    print('Готово. Теперь замените DATABASE_URL в Render на новую строку.')
