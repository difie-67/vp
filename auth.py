import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

def validate_init_data(raw,token,now=None):
    if not raw or len(raw)>16384:
        raise ValueError('Missing initData')
    pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True)
    data=dict(pairs)
    if len(data)!=len(pairs):
        raise ValueError('Duplicate fields')
    actual=data.pop('hash','')
    message='\n'.join(f'{k}={v}' for k,v in sorted(data.items()))
    key=hmac.new(b'WebAppData',token.encode(),hashlib.sha256).digest()
    expected=hmac.new(key,message.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,actual):
        raise ValueError('Invalid signature')
    timestamp=int(data['auth_date'])
    now=time.time() if now is None else now
    if not -60<=now-timestamp<=86400:
        raise ValueError('Expired initData')
    user=json.loads(data['user'])
    if type(user['id']) is not int or user['id']<=0:
        raise ValueError('Invalid user')
    return user['id']
