"""Banner of a post's link preview (e.g. a hidden telegra.ph picture), fetched with SSRF protection."""
import asyncio
import ipaddress
import re
import socket
from urllib.parse import urljoin,urlsplit
import aiohttp
from aiohttp.abc import AbstractResolver

MAX_IMAGE=6*1024*1024
UA='TelegramBot (like TwitterBot)'
OG=re.compile(rb'<meta[^>]+?(?:property|name)=["\'](?:og:image(?::url)?|twitter:image)["\'][^>]*?>',re.I)
CONTENT=re.compile(rb'content=["\']([^"\']+)["\']',re.I)

class PublicOnlyResolver(AbstractResolver):
    """Refuses to connect to private, loopback or otherwise non-public addresses (checked at connect time)."""
    async def resolve(self,host,port=0,family=socket.AF_INET):
        infos=await asyncio.get_running_loop().getaddrinfo(host,port,type=socket.SOCK_STREAM)
        out=[]
        for fam,_,_,_,addr in infos:
            if not ipaddress.ip_address(addr[0]).is_global:
                raise OSError('non-public address')
            out.append({'hostname':host,'host':addr[0],'port':port,'family':fam,'proto':0,'flags':socket.AI_NUMERIC_HOST})
        return out
    async def close(self):
        pass

def allowed(url):
    p=urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.port not in (None,80,443):
        return False
    try:
        return ipaddress.ip_address(p.hostname).is_global   # literal IPs bypass the resolver
    except ValueError:
        return True

async def read_limited(resp,limit):
    data=bytearray()
    async for chunk in resp.content.iter_chunked(65536):
        data+=chunk
        if len(data)>limit:
            return None
    return bytes(data)

async def get(session,url,limit):
    for _ in range(4):
        if not allowed(url):
            return None
        async with session.get(url,allow_redirects=False,headers={'User-Agent':UA,'Accept':'text/html,image/*'}) as r:
            if r.status in (301,302,303,307,308) and r.headers.get('Location'):
                url=urljoin(url,r.headers['Location']);continue
            if r.status!=200:
                return None
            body=await read_limited(r,limit)
            return None if body is None else (url,r.content_type,body)
    return None

async def fetch_image(url):
    """-> (bytes, content_type) of the picture the link preview would show, or None."""
    try:
        timeout=aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout,connector=aiohttp.TCPConnector(resolver=PublicOnlyResolver())) as s:
            got=await get(s,url,MAX_IMAGE)
            if not got:
                return None
            final,kind,body=got
            if kind.startswith('image/'):
                return body,kind
            if kind!='text/html':
                return None
            tag=OG.search(body[:400_000])
            m=tag and CONTENT.search(tag.group(0))
            if not m:
                return None
            img=await get(s,urljoin(final,m.group(1).decode('utf-8','ignore').replace('&amp;','&')),MAX_IMAGE)
            return (img[2],img[1]) if img and img[1].startswith('image/') else None
    except (aiohttp.ClientError,asyncio.TimeoutError,OSError,ValueError):
        return None
