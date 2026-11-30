#!/usr/bin/env python3
import argparse,base64,concurrent.futures,fcntl,importlib.util,json,os,ssl,time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from pywebpush import webpush,WebPushException
ROOT=Path('/var/lib/docker/volumes/ocdi_home_site/_data/releases/notification1')
spec=importlib.util.spec_from_file_location('push_service',ROOT/'push_service.py');p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
def initialize():
 key=p.DATA/'vapid-private.pem';public=p.DATA/'public-key.json'
 if not key.exists():
  private=ec.generate_private_key(ec.SECP256R1());data=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption());fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'wb') as out:out.write(data)
 else:private=serialization.load_pem_private_key(key.read_bytes(),password=None)
 raw=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint);temporary=public.with_suffix('.tmp');temporary.write_text(json.dumps({'publicKey':base64.urlsafe_b64encode(raw).rstrip(b'=').decode()}));os.chmod(temporary,0o644);os.replace(temporary,public)
 return key
def deliver(row,key):
 data={k:row[k] for k in ['id','event_key','kind','title','body','url','image']}
 sub={'endpoint':row['endpoint'],'keys':{'p256dh':row['p256dh'],'auth':row['auth']}}
 try:
  response=webpush(subscription_info=sub,data=json.dumps(data,ensure_ascii=False),vapid_private_key=str(key),vapid_claims={'sub':p.ORIGIN},ttl=86400,headers={'Urgency':'normal','Topic':('ocdi-'+str(row['id']))},timeout=12)
  return row,'sent',getattr(response,'status_code',201)
 except WebPushException as error:
  code=getattr(error.response,'status_code',0) if error.response is not None else 0
  return row,'gone' if code in [404,410] else 'retry',code
 except Exception:return row,'retry',0

def main(baseline=False):
 key=initialize()
 with (p.DATA/'worker.lock').open('w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  cat=ROOT/'catalog.json';age=time.time()-cat.stat().st_mtime
  if age<4:time.sleep(4-age)
  added=p.scan(json.loads(cat.read_text()),baseline=baseline)
  stamp=time.time()
  with p.connect() as c:
   c.execute("UPDATE deliveries SET status='expired' WHERE status='pending' AND event_id IN (SELECT id FROM events WHERE created<?)",(stamp-86400,))
   c.execute("UPDATE deliveries SET status='cancelled' WHERE status='pending' AND subscription_id IN (SELECT id FROM subscriptions WHERE active=0)")
   rows=c.execute("SELECT e.*,s.id AS sub_id,s.endpoint,s.p256dh,s.auth,d.attempts FROM deliveries d JOIN events e ON e.id=d.event_id JOIN subscriptions s ON s.id=d.subscription_id WHERE d.status='pending' AND d.next_attempt<=? AND s.active=1 ORDER BY e.id LIMIT 500",(stamp,)).fetchall()
  sent=gone=retried=0
  with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
   for row,status,code in pool.map(lambda r:deliver(r,key),rows):
    with p.connect() as c:
     if status=='sent':c.execute("UPDATE deliveries SET status='sent',attempts=attempts+1 WHERE event_id=? AND subscription_id=?",(row['id'],row['sub_id']));sent+=1
     elif status=='gone':c.execute('UPDATE subscriptions SET active=0 WHERE id=?',(row['sub_id'],));c.execute("UPDATE deliveries SET status='expired',attempts=attempts+1 WHERE event_id=? AND subscription_id=?",(row['id'],row['sub_id']));gone+=1
     else:c.execute('UPDATE deliveries SET attempts=attempts+1,next_attempt=? WHERE event_id=? AND subscription_id=?',(time.time()+min(3600,60*(2**min(row['attempts'],6))),row['id'],row['sub_id']));retried+=1
  report={'checkedAt':time.time(),'newEvents':len(added),'sent':sent,'expiredDevices':gone,'retrying':retried}
  (p.DATA/'worker-status.json').write_text(json.dumps(report));print(json.dumps(report),flush=True)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--baseline',action='store_true');args=parser.parse_args();main(args.baseline)

