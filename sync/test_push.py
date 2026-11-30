import importlib.util,tempfile,json,base64,time,io,os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from unittest.mock import patch
from types import SimpleNamespace
root=Path('/var/lib/docker/volumes/ocdi_home_site/_data/releases/notification1')
spec=importlib.util.spec_from_file_location('push',root/'push_service.py');p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
def enc(b):return base64.urlsafe_b64encode(b).rstrip(b'=').decode()
with tempfile.TemporaryDirectory(prefix='ocdi-push-test-') as tmp:
 p.DATA=Path(tmp);p.DB=p.DATA/'test.sqlite3'
 cat={'posts':[{'id':'old','title':'Old','path':'/news/old/'}],'newspapers':[]}
 assert p.scan(cat)==[]
 with p.connect() as c:assert c.execute('SELECT count(*) FROM events').fetchone()[0]==0
 private=ec.generate_private_key(ec.SECP256R1());public=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
 sub={'endpoint':'https://fcm.googleapis.com/fcm/send/ocdi-fixture-only','keys':{'p256dh':enc(public),'auth':enc(os.urandom(16))}};valid=p.validate_subscription(sub)
 with p.connect() as c:c.execute('INSERT INTO subscriptions VALUES(?,?,?,?,?,?,1)',(valid['id'],valid['endpoint'],valid['p256dh'],valid['auth'],0,time.time()))
 cat['posts'].append({'id':'new','title':'မြန်မာ သတင်းအသစ်','path':'/news/new/'});assert len(p.scan(cat))==1;assert p.scan(cat)==[]
 cat['newspapers'].append({'id':'km-2026-11-30','title':'ကြေးမုံ','path':'/newspapers/read/km-2026-11-30/'});assert len(p.scan(cat))==1
 with p.connect() as c:assert c.execute('SELECT count(*) FROM deliveries').fetchone()[0]==2
 for endpoint in ['https://127.0.0.1/secret','http://fcm.googleapis.com/x','https://fcm.googleapis.com.evil.example/x','https://fcm.googleapis.com:444/x']:
  try:p.validate_subscription({**sub,'endpoint':endpoint});raise AssertionError('Bad endpoint accepted')
  except ValueError:pass
 # Exercise real Web Push encryption and VAPID signing; network is intercepted.
 from pywebpush import webpush
 key=ec.generate_private_key(ec.SECP256R1());pem=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption());keyfile=Path(tmp)/'vapid.pem';keyfile.write_bytes(pem)
 with patch('requests.Session.request',return_value=SimpleNamespace(status_code=201,headers={},text='')) as network:
  webpush(subscription_info=sub,data=json.dumps({'title':'OCDI test','url':'/news/new/'}),vapid_private_key=str(keyfile),vapid_claims={'sub':p.ORIGIN},ttl=60,timeout=3)
  assert network.called;call=network.call_args;assert 'Authorization' in str(call.kwargs.get('headers',{})) or 'authorization' in str(call.kwargs.get('headers',{})).lower()
 print('PASS baseline silence, new news + newspaper events, delivery deduplication, endpoint safety, real encryption + VAPID signing; no real devices contacted')

 p.DATA.joinpath('public-key.json').write_text(json.dumps({'publicKey':'fixture'}))
 class Handler:
  def __init__(self,path,data=None,origin=p.ORIGIN):
   self.path=path;raw=json.dumps(data or {}).encode();self.rfile=io.BytesIO(raw);self.headers={'Origin':origin,'Content-Type':'application/json','Content-Length':str(len(raw))};self.result=None
  def json(self,data,status=200,head=False):self.result=(status,data)
 h=Handler('/api/push/subscribe',{'subscription':sub});assert p.handle(h,'POST') and h.result[0]==200
 h=Handler('/api/push/feed');assert p.handle(h,'GET') and h.result[1]['cursor']==2 and h.result[1]['events']==[]
 h=Handler('/api/push/feed?since=1');assert p.handle(h,'GET') and len(h.result[1]['events'])==1
 h=Handler('/api/push/subscribe',{'subscription':sub},origin='https://untrusted.invalid');p.handle(h,'POST');assert h.result[0]==403
 h=Handler('/api/push/unsubscribe',{'subscription':sub});p.handle(h,'POST');assert h.result[0]==200
 with p.connect() as c:assert c.execute('SELECT active FROM subscriptions WHERE id=?',(valid['id'],)).fetchone()[0]==0
 print('PASS subscription API, opt-out, feed cursor, pagination, cross-origin rejection')
