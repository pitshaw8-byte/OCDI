"""Public-news notifications. Subscription secrets stay outside public assets."""
import base64,hashlib,json,re,sqlite3,time,urllib.parse as up
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA=ROOT.parents[1]/'push-data';DATA.mkdir(parents=True,exist_ok=True)
DB=DATA/'notifications.sqlite3'
ORIGIN='https://ocdi.digitalnetmyanmar.tech'
def connect():
 c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA journal_mode=WAL');c.executescript('''
 CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS seen(event_key TEXT PRIMARY KEY);
 CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,event_key TEXT UNIQUE NOT NULL,kind TEXT NOT NULL,title TEXT NOT NULL,body TEXT NOT NULL,url TEXT NOT NULL,image TEXT NOT NULL DEFAULT '',created REAL NOT NULL);
 CREATE TABLE IF NOT EXISTS subscriptions(id TEXT PRIMARY KEY,endpoint TEXT NOT NULL,p256dh TEXT NOT NULL,auth TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,active INTEGER NOT NULL DEFAULT 1);
 CREATE TABLE IF NOT EXISTS deliveries(event_id INTEGER NOT NULL,subscription_id TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',attempts INTEGER NOT NULL DEFAULT 0,next_attempt REAL NOT NULL DEFAULT 0,PRIMARY KEY(event_id,subscription_id));
 CREATE INDEX IF NOT EXISTS delivery_queue ON deliveries(status,next_attempt);
 ''');return c
def b64(value):
 if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}',value):raise ValueError('Invalid subscription key')
 return base64.urlsafe_b64decode(value+'='*((-len(value))%4))
def validate_subscription(data):
 s=data.get('subscription',data);endpoint=s.get('endpoint','');p=up.urlsplit(endpoint)
 allowed=p.hostname in ['fcm.googleapis.com','updates.push.services.mozilla.com','web.push.apple.com'] or bool(p.hostname and p.hostname.endswith('.notify.windows.com'))
 if not allowed or p.scheme!='https' or p.username or p.password or p.port not in (None,443) or not p.path or len(endpoint)>2048:raise ValueError('Unsupported push service')
 keys=s.get('keys',{});public=keys.get('p256dh','');auth=keys.get('auth','')
 if len(b64(public))!=65 or b64(public)[0]!=4 or len(b64(auth))!=16:raise ValueError('Invalid subscription keys')
 return {'id':hashlib.sha256(endpoint.encode()).hexdigest(),'endpoint':endpoint,'p256dh':public,'auth':auth}
def config():
 path=DATA/'public-key.json';return {'enabled':path.exists(),'publicKey':json.loads(path.read_text()).get('publicKey','') if path.exists() else ''}
def handle(h,method,head=False):
 p=up.urlsplit(h.path)
 if not p.path.startswith('/api/push/'):return False
 try:
  if method=='GET':
   if p.path=='/api/push/config':h.json(config(),head=head);return True
   if p.path=='/api/push/feed':
    q=up.parse_qs(p.query);since=q.get('since',[None])[0]
    with connect() as c:
     latest=c.execute('SELECT coalesce(max(id),0) FROM events').fetchone()[0]
     if since is None:events=[];cursor=latest
     else:
      since=max(0,int(since));rows=c.execute('SELECT * FROM events WHERE id>? AND created>? ORDER BY id LIMIT 50',(since,time.time()-86400)).fetchall();events=[dict(r) for r in rows];cursor=events[-1]['id'] if events else latest
    h.json({'events':events,'cursor':cursor,'latest':latest},head=head);return True
   h.json({'message':'Not found'},404,head=head);return True
  if method!='POST':h.json({'message':'Method not allowed'},405);return True
  if h.headers.get('Origin')!=ORIGIN:h.json({'message':'Same-origin request required'},403);return True
  length=int(h.headers.get('Content-Length','0'))
  if length<=0 or length>8192:h.json({'message':'Invalid request size'},400);return True
  if 'application/json' not in h.headers.get('Content-Type',''):h.json({'message':'JSON required'},415);return True
  data=json.loads(h.rfile.read(length));s=validate_subscription(data);stamp=time.time()
  with connect() as c:
   if p.path=='/api/push/subscribe':
    if not config()['enabled']:h.json({'message':'Push is not ready yet'},503);return True
    old=c.execute('SELECT id,active FROM subscriptions WHERE id=?',(s['id'],)).fetchone()
    if not old and c.execute('SELECT count(*) FROM subscriptions').fetchone()[0]>=100000:raise ValueError('Subscription capacity reached')
    c.execute('INSERT INTO subscriptions(id,endpoint,p256dh,auth,created,updated,active) VALUES(?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET p256dh=excluded.p256dh,auth=excluded.auth,updated=excluded.updated,active=1,created=CASE WHEN subscriptions.active=0 THEN excluded.created ELSE subscriptions.created END',(s['id'],s['endpoint'],s['p256dh'],s['auth'],stamp,stamp));h.json({'ok':True});return True
   if p.path=='/api/push/unsubscribe':
    cur=c.execute('UPDATE subscriptions SET active=0,updated=? WHERE id=? AND p256dh=? AND auth=?',(stamp,s['id'],s['p256dh'],s['auth']))
    if cur.rowcount:c.execute("UPDATE deliveries SET status='cancelled' WHERE subscription_id=? AND status='pending'",(s['id'],))
    h.json({'ok':True});return True
   h.json({'message':'Not found'},404);return True
 except (ValueError,TypeError,KeyError,json.JSONDecodeError):h.json({'message':'Invalid notification request'},400);return True
 except Exception:h.json({'message':'Notifications are temporarily unavailable'},503);return True
def catalog_items(catalog):
 for p in catalog.get('posts',[]):
  yield 'news:'+str(p['id']),'news',p.get('title',''),p.get('path',''),p.get('image','')
 for p in catalog.get('newspapers',[]):
  yield 'paper:'+str(p['id']),'newspaper',p.get('title',''),p.get('path',''),p.get('image','')
def scan(catalog,baseline=False):
 stamp=time.time();added=[]
 with connect() as c:
  first=not c.execute("SELECT 1 FROM meta WHERE key='baseline'").fetchone()
  for key,kind,body,url,image in catalog_items(catalog):
   if not (url.startswith('/news/') or url.startswith('/newspapers/read/')) or up.urlsplit(url).netloc:continue
   cur=c.execute('INSERT OR IGNORE INTO seen(event_key) VALUES(?)',(key,))
   if not cur.rowcount or first or baseline:continue
   title='စွမ်းအားရှင် · '+('သတင်းစာအသစ်' if kind=='newspaper' else 'သတင်းအသစ်')
   cur=c.execute('INSERT OR IGNORE INTO events(event_key,kind,title,body,url,image,created) VALUES(?,?,?,?,?,?,?)',(key,kind,title,body[:350],url,image if image.startswith('/assets/') else '',stamp))
   if cur.rowcount:added.append(cur.lastrowid)
  c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('baseline','1')")
  c.execute('INSERT OR IGNORE INTO deliveries(event_id,subscription_id) SELECT e.id,s.id FROM events e CROSS JOIN subscriptions s WHERE s.active=1 AND e.created>=s.created AND e.created>?',(stamp-86400,))
 return added

