"""Save all data of the bot into one file on this computer, or put it back.

    python tools/backup.py                          -> backups/vp-2026-12-25_10-06-11.zip
    python tools/backup.py restore backups/vp-….zip

The connection string is taken from DATABASE_URL (also from .env) or asked for without showing it. Saving only reads
the database, the bot may keep running. Before a restore stop the bot. The file holds people's data: keep it private."""
import asyncio
import getpass
import io
import json
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
import asyncpg
from move_db import ROOT,TABLES,columns

FORMAT=1
quoted=lambda cols:','.join(f'"{x}"' for x in cols)

async def save(dsn,folder):
    """-> (file, {table: rows}). All tables are read as of one moment; a half-written file never gets the final name."""
    c=await asyncpg.connect(dsn,timeout=30)
    try:
        tables,data={},{}
        async with c.transaction(isolation='repeatable_read',readonly=True):
            for t in TABLES:
                cols=await columns(c,t)
                if not cols: continue
                buf=io.BytesIO();await c.copy_from_query(f'SELECT {quoted(cols)} FROM {t}',output=buf)
                data[t]=buf.getvalue();tables[t]={'columns':cols,'rows':await c.fetchval(f'SELECT count(*) FROM {t}')}
    finally: await c.close()
    if not tables: raise RuntimeError('В этой базе нет таблиц бота. Проверьте строку подключения.')
    now=datetime.now();folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'vp-{now:%Y-%m-%d_%H-%M-%S}.zip';part=path.with_suffix('.part')
    try:
        with zipfile.ZipFile(part,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json',json.dumps({'format':FORMAT,'created':now.isoformat(timespec='seconds'),'tables':tables}))
            for t,x in data.items(): z.writestr(t+'.copy',x)
        load(part);os.replace(part,path)
    finally: part.unlink(missing_ok=True)
    return path,{t:x['rows'] for t,x in tables.items()}

def load(path):
    """-> (manifest, {table: data}), checked: the file is whole and has as many rows as were counted."""
    try:
        with zipfile.ZipFile(path) as z:         # reading checks the checksum of every part
            m=json.loads(z.read('manifest.json'))
            if m['format']!=FORMAT or set(m['tables'])-set(TABLES): raise ValueError('незнакомый формат')
            data={t:z.read(t+'.copy') for t in m['tables']}
        for t,x in m['tables'].items():          # one line per row, line breaks inside values are escaped
            if data[t].count(b'\n')!=x['rows']: raise ValueError(f'{t}: не то число строк')
        return m,data
    except (zipfile.BadZipFile,KeyError,TypeError,ValueError) as e: raise RuntimeError(f'Файл копии повреждён: {e}') from e

async def filled(dsn):
    """-> {table: rows} of the bot's tables that are not empty."""
    c=await asyncpg.connect(dsn,timeout=30)
    try:
        out={}
        for t in TABLES:
            if await columns(c,t) and (n:=await c.fetchval(f'SELECT count(*) FROM {t}')): out[t]=n
        return out
    finally: await c.close()

async def restore(dsn,path,replace=False):
    """-> {table: rows}. Everything or nothing: after an error the database keeps the data it had."""
    m,data=load(path)
    c=await asyncpg.connect(dsn,timeout=30)
    try:
        await c.execute("SET lock_timeout='15s'")
        await c.execute((ROOT/'schema.sql').read_text('utf-8'))
        async with c.transaction():
            await c.execute(f"LOCK TABLE {','.join(TABLES)} IN ACCESS EXCLUSIVE MODE")
            for t in TABLES:
                if not replace and await c.fetchval(f'SELECT EXISTS(SELECT 1 FROM {t})'):
                    raise RuntimeError(f'В базе уже есть данные (таблица {t}). Ничего не изменено.')
            await c.execute(f"TRUNCATE {','.join(TABLES)}")
            for t in TABLES:
                if t not in data: continue
                cols=m['tables'][t]['columns'];have=await columns(c,t);lost=set(cols)-set(have)
                if lost: raise RuntimeError(f'{t}: в базе нет колонок {sorted(lost)}')
                await c.copy_to_table(t,source=io.BytesIO(data[t]),columns=cols)
                if await c.fetchval(f'SELECT count(*) FROM {t}')!=m['tables'][t]['rows']: raise RuntimeError(f'{t}: не то число строк')
                if 'id' in have:                 # numbers only grow: old ones may still sit in the buttons of sent messages
                    seq=await c.fetchval(f"SELECT pg_get_serial_sequence('{t}','id')")
                    await c.execute(f"SELECT setval('{seq}',greatest((SELECT coalesce(max(id),0) FROM {t}),(SELECT last_value FROM {seq}))+1,false)")
        return {t:x['rows'] for t,x in m['tables'].items()}
    finally: await c.close()

def connection():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT/'.env')
    except ImportError: pass
    dsn=os.getenv('DATABASE_URL','').strip() or getpass.getpass('DATABASE_URL бота (ввод не виден): ').strip()
    u=urlsplit(dsn)
    if u.port==6543: sys.exit('Это Transaction pooler (порт 6543). Нужен Session pooler, порт 5432.')
    print(f'База: {u.username} на {u.hostname}')
    return dsn

def report(rows):
    for t,n in rows.items(): print(f'  {t}: {n}')

def main(args):
    if args and (args[0]!='restore' or len(args)!=2): sys.exit(__doc__)
    if not args:
        path,rows=asyncio.run(save(connection(),ROOT/'backups'));report(rows)
        print(f'Готово: {path} ({path.stat().st_size/1024:.0f} КБ)');return
    m,_=load(args[1]);print(f"Копия от {m['created'].replace('T',' ')}:");report({t:x['rows'] for t,x in m['tables'].items()})
    dsn=connection();now=asyncio.run(filled(dsn))
    if now:
        print('Сейчас в базе есть данные, они будут ЗАМЕНЕНЫ копией:');report(now)
        print('Бот должен быть остановлен. Посты, которые в копии ещё ждали выхода, бот после запуска опубликует, даже если они уже выходили.')
        if input('Напишите ЗАМЕНИТЬ, чтобы продолжить: ').strip()!='ЗАМЕНИТЬ': sys.exit('Отменено, ничего не изменено.')
        print(f"То, что было в базе, сохранено: {asyncio.run(save(dsn,ROOT/'backups'))[0]}")
    asyncio.run(restore(dsn,args[1],bool(now)));print('Готово, данные восстановлены. Можно запускать бота.')

if __name__=='__main__':
    try: main(sys.argv[1:])
    except (OSError,asyncio.TimeoutError,ValueError,RuntimeError,asyncpg.PostgresError,asyncpg.InterfaceError) as e:
        sys.exit(f'Не получилось: {type(e).__name__}: {e}')
