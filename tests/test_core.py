import unittest
import hashlib,hmac,json
from urllib.parse import urlencode
from matching import compatible,parse_words
from auth import validate_init_data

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
        self.b['dni_words']=['Геншин']
        self.assertFalse(compatible(self.a,self.b))
    def test_title_dni(self):
        self.a['dni_words']=['арт']
        self.assertFalse(compatible(self.a,self.b))
    def test_owner(self):
        self.b['owner_id']=1
        self.assertFalse(compatible(self.a,self.b))
    def test_parse(self):
        self.assertEqual(parse_words('#Арты, арты, ГЕНШИН'),['арты','геншин'])
