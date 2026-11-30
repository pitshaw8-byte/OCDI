"""OCDI accounts, latest-news feed and article comments; private SQLite storage."""
import hashlib,hmac,http.cookies,json,os,re,secrets,sqlite3,threading,time
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit,parse_qs

ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get('OCDI_SOCIAL_DATA','/app/social-data'));DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
DB=DATA/'social.sqlite3';ORIGIN=os.environ.get('OCDI_SOCIAL_ORIGIN','https://ocdi.digitalnetmyanmar.tech')
COOKIE='ocdi_social';AGE=7*86400;RATES={};LOCK=threading.Lock();HASH_SLOTS=threading.BoundedSemaphore(2)
@contextmanager
def connect():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
 try:
  with c:yield c
 finally:c.close()
with connect() as c:
 c.executescript('''PRAGMA journal_mode=WAL;
 CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE,name TEXT NOT NULL,password TEXT NOT NULL,created REAL NOT NULL,active INTEGER NOT NULL DEFAULT 1);
 CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),csrf TEXT NOT NULL,created REAL NOT NULL,expires REAL NOT NULL);
 CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY AUTOINCREMENT,article TEXT NOT NULL,user_id TEXT NOT NULL REFERENCES users(id),body TEXT NOT NULL,created REAL NOT NULL,status TEXT NOT NULL DEFAULT 'visible',request_id TEXT NOT NULL,UNIQUE(user_id,request_id));
 CREATE INDEX IF NOT EXISTS comments_article ON comments(article,status,id);
 CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);''')
os.chmod(DB,0o600)
class SocialError(Exception):
 def __init__(self,status,message):self.status,self.message=status,message
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def password_hash(password,salt=None):
 salt=salt or secrets.token_hex(16)
 if not HASH_SLOTS.acquire(timeout=3):raise SocialError(503,'ခဏစောင့်ပြီး ပြန်ဝင်ပါ။')
 try:return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
 finally:HASH_SLOTS.release()
def password_valid(password,stored):
 try:return hmac.compare_digest(password_hash(password,stored.split(':')[0]),stored)
 except (TypeError,ValueError):return False
def limit(key,maximum,seconds):
 now=time.monotonic()
 with LOCK:
  if len(RATES)>10000:
   for old in list(RATES):
    if RATES[old][0]<now:del RATES[old]
  expiry,count=RATES.get(key,(now+seconds,0))
  if expiry<now:expiry,count=now+seconds,0
  if count>=maximum:raise SocialError(429,'ခဏစောင့်ပြီး ပြန်စမ်းပါ။')
  RATES[key]=(expiry,count+1)
def ip(h):return (h.headers.get('X-Forwarded-For','').split(',')[-1].strip() or h.client_address[0])[:128]
def token(h):
 try:
  jar=http.cookies.SimpleCookie();jar.load(h.headers.get('Cookie',''));value=jar[COOKIE].value if COOKIE in jar else ''
  return value if re.fullmatch(r'[A-Za-z0-9_-]{40,100}',value) else ''
 except http.cookies.CookieError:return ''
def cookie(value,age=AGE):return f'{COOKIE}={value}; Path=/api/social/; HttpOnly; SameSite=Strict; Max-Age={age}'+('; Secure' if ORIGIN.startswith('https:') else '')
def response(h,data,status=200,head=False,cookies=()):
 body=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode();h.send_response(status);h.common_headers('application/json; charset=utf-8',len(body),'no-store')
 for value in cookies:h.send_header('Set-Cookie',value)
 h.end_headers()
 if not head:h.wfile.write(body)
def body(h):
 if h.headers.get('Origin')!=ORIGIN:raise SocialError(403,'စွမ်းအားရှင် website မှသာ ပေးပို့ပါ။')
 if h.headers.get('Content-Type','').split(';')[0]!='application/json':raise SocialError(415,'မမှန်သော request ဖြစ်ပါသည်။')
 try:size=int(h.headers.get('Content-Length','0'))
 except ValueError:raise SocialError(400,'မမှန်သော request ဖြစ်ပါသည်။')
 if not 0<size<=(1500000 if urlsplit(h.path).path=='/api/social/avatar' else 12000):raise SocialError(413,'စာရှည်လွန်းနေပါသည်။')
 h.connection.settimeout(15)
 try:
  value=json.loads(h.rfile.read(size))
  if not isinstance(value,dict):raise ValueError()
  return value
 except (ValueError,UnicodeDecodeError):raise SocialError(400,'မမှန်သော request ဖြစ်ပါသည်။')
def current(c,h,required=False):
 raw=token(h);row=c.execute('SELECT sessions.*,users.email,users.name FROM sessions JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires>? AND users.active=1',(digest(raw),time.time())).fetchone() if raw else None
 if not row and required:raise SocialError(401,'Comment ရေးရန် Login ဝင်ပါ။')
 return row
def avatar_url(user_id):
 import avatar_service
 return avatar_service.url(user_id)

def public_user(row):return {'id':row['user_id'] if 'user_id' in row.keys() else row['id'],'name':row['name'],'email':row['email'],'avatar':avatar_url(row['user_id'] if 'user_id' in row.keys() else row['id'])}
def csrf(h,row):
 if not hmac.compare_digest(h.headers.get('X-CSRF-Token',''),row['csrf']):raise SocialError(403,'စာမျက်နှာကို ပြန်ဖွင့်ပြီး ပေးပို့ပါ။')
def session(c,user):
 now=time.time();raw=secrets.token_urlsafe(32);secret=secrets.token_urlsafe(32)
 c.execute('DELETE FROM sessions WHERE expires<?',(now,));c.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',(digest(raw),user['id'],secret,now,now+AGE))
 return raw,secret
def email(value):
 value=value.strip().casefold() if isinstance(value,str) else ''
 if len(value)>254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}",value):raise SocialError(400,'အီးမေးလ်လိပ်စာ မှန်ကန်စွာ ဖြည့်ပါ။')
 return value
def number(q,key,default=0,maximum=2147483647):
 try:
  value=int(q.get(key,[str(default)])[0]);assert 0<=value<=maximum;return value
 except (ValueError,TypeError,AssertionError):raise SocialError(400,'စာမျက်နှာ နံပါတ် မမှန်ပါ။')
def article(server,ident):
 if not isinstance(ident,str):raise SocialError(400,'သတင်းကို ပြန်ရွေးပါ။')
 post=server.BY_ID.get(server.ALIASES.get(ident,ident))
 if not post:raise SocialError(404,'သတင်းကို မတွေ့ပါ။')
 return post
def discussion_summary(ident,viewer):
 import discussion_service
 return discussion_service.summary(ident,viewer)

def comment_data(row,viewer):return {**discussion_summary(row['id'],viewer),'id':row['id'],'article':row['article'],'name':row['name'],'avatar':avatar_url(row['user_id']),'body':row['body'],'created':row['created'],'mine':bool(viewer and viewer['user_id']==row['user_id'])}
def api(h,method,path,q,head,server):
 import avatar_service,discussion_service,notification_service
 data=body(h) if method=='POST' else {};limit(('requests',ip(h)),600,60)
 with connect() as c:
  viewer=current(c,h)
  def send(value,status=200,cookies=()):c.commit();return response(h,value,status,head,cookies)
  if path=='/api/social/comment-target' or path.startswith('/api/social/notifications'):return notification_service.route(h,method,path,q,data,c,viewer,server,send)
  if re.fullmatch(r'/api/social/(?:comments/[0-9]{1,18}/(?:like|replies)|replies/[0-9]{1,18}/(?:like|delete))',path):return discussion_service.route(h,method,path,q,data,c,viewer,server,send)
  if path=='/api/social/avatar' and method=='POST':return avatar_service.update(h,data,c,send)
  if path=='/api/social/profile':
   from profile_service import profile
   return profile(h,method,q,data,c,server,send)
  if path=='/api/social/session' and method=='GET':return send({'user':public_user(viewer) if viewer else None,'csrf':viewer['csrf'] if viewer else None})
  if path in ('/api/social/signup','/api/social/login') and method=='POST':
   address=email(data.get('email'));password=data.get('password','')
   if not isinstance(password,str) or len(password)>128:raise SocialError(400,'Password ကို ပြန်ဖြည့်ပါ။')
   limit(('auth',ip(h),digest(address)),10,900);limit(('auth-ip',ip(h)),60,900)
   if path.endswith('/signup'):
    limit(('signup',ip(h)),20,3600);name=data.get('name','')
    if not isinstance(name,str) or not 2<=len(name.strip())<=60 or any(ord(ch)<32 for ch in name):raise SocialError(400,'အမည်ကို စာလုံး ၂ လုံးမှ ၆၀ လုံးအတွင်း ဖြည့်ပါ။')
    if len(password)<4:raise SocialError(400,'Password အနည်းဆုံး ၄ လုံး သုံးပါ။')
    if c.execute('SELECT 1 FROM users WHERE email=?',(address,)).fetchone():raise SocialError(409,'ဤအီးမေးလ်ဖြင့် အကောင့်ရှိပြီးဖြစ်သည်။ Login ဝင်ပါ။')
    stored=password_hash(password);ident=secrets.token_hex(12)
    try:c.execute('INSERT INTO users(id,email,name,password,created) VALUES(?,?,?,?,?)',(ident,address,name.strip(),stored,time.time()))
    except sqlite3.IntegrityError:raise SocialError(409,'ဤအီးမေးလ်ဖြင့် အကောင့်ရှိပြီးဖြစ်သည်။ Login ဝင်ပါ။')
    user=c.execute('SELECT * FROM users WHERE id=?',(ident,)).fetchone()
   else:
    user=c.execute('SELECT * FROM users WHERE email=? AND active=1',(address,)).fetchone()
    stored=user['password'] if user else '0'*32+':'+'0'*64
    if not password_valid(password,stored) or not user:raise SocialError(401,'အီးမေးလ် သို့မဟုတ် Password မမှန်ပါ။')
   if viewer:c.execute('DELETE FROM sessions WHERE token_hash=?',(viewer['token_hash'],))
   raw,secret=session(c,user);return send({'user':public_user(user),'csrf':secret},201 if path.endswith('/signup') else 200,[cookie(raw)])
  if path=='/api/social/logout' and method=='POST':
   viewer=current(c,h,True);csrf(h,viewer);c.execute('DELETE FROM sessions WHERE token_hash=?',(viewer['token_hash'],));return send({'ok':True},cookies=[cookie('',0)])
  if path=='/api/social/feed' and method=='GET':
   current(c,h,True);page=max(1,number(q,'page',1));per=max(1,min(12,number(q,'per_page',12,100)));posts=server.POSTS;pages=max(1,(len(posts)+per-1)//per);page=min(page,pages);items=posts[(page-1)*per:page*per]
   keys=[p['id'] for p in items];counts={r['article']:r['count'] for r in c.execute('SELECT article,count(*) AS count FROM comments WHERE status=\'visible\' AND article IN ('+','.join('?' for _ in keys)+') GROUP BY article',keys)} if keys else {}
   return send({'posts':[{**server.public_post(p),'commentCount':counts.get(p['id'],0)} for p in items],'page':page,'pages':pages,'total':len(posts),'latestKey':posts[0]['id']+':'+posts[0]['dateISO'] if posts else ''})
  if path=='/api/social/comments' and method=='GET':
   post=article(server,q.get('article',[''])[0]);before=number(q,'before',9223372036854775807,9223372036854775807)
   rows=c.execute("SELECT comments.*,users.name FROM comments JOIN users ON users.id=comments.user_id WHERE article=? AND status='visible' AND comments.id<? ORDER BY comments.id DESC LIMIT 21",(post['id'],before)).fetchall();more=len(rows)>20;rows=rows[:20]
   total=c.execute("SELECT count(*) FROM comments WHERE article=? AND status='visible'",(post['id'],)).fetchone()[0]
   return send({'comments':[comment_data(r,viewer) for r in rows],'total':total,'more':more,'nextBefore':rows[-1]['id'] if rows else None})
  if path=='/api/social/comments' and method=='POST':
   viewer=current(c,h,True);csrf(h,viewer);post=article(server,data.get('article'));text=data.get('body');request=data.get('requestId','')
   if not isinstance(text,str) or not 1<=len(text.strip())<=1500 or any(ord(ch)<32 and ch not in '\n\t' for ch in text):raise SocialError(400,'Comment ကို စာလုံး ၁ လုံးမှ ၁၅၀၀ လုံးအတွင်း ရေးပါ။')
   if not isinstance(request,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,100}',request):raise SocialError(400,'စာပို့ request မမှန်ပါ။')
   existing=c.execute('SELECT * FROM comments WHERE user_id=? AND request_id=?',(viewer['user_id'],request)).fetchone()
   if existing:
    if existing['article']!=post['id'] or existing['body']!=text.strip():raise SocialError(409,'Comment ကို ပြန်စစ်ပါ။')
   else:
    limit(('comment',viewer['user_id']),5,60);limit(('comment-day',viewer['user_id']),100,86400)
    c.execute('INSERT INTO comments(article,user_id,body,created,request_id) VALUES(?,?,?,?,?)',(post['id'],viewer['user_id'],text.strip(),time.time(),request))
   row=c.execute('SELECT comments.*,users.name FROM comments JOIN users ON users.id=comments.user_id WHERE comments.user_id=? AND request_id=?',(viewer['user_id'],request)).fetchone()
   return send({'comment':comment_data(row,viewer)},201)
  match=re.fullmatch(r'/api/social/comments/([0-9]{1,18})/delete',path)
  if match and method=='POST':
   viewer=current(c,h,True);csrf(h,viewer);row=c.execute('SELECT user_id FROM comments WHERE id=?',(int(match[1]),)).fetchone()
   if not row or row['user_id']!=viewer['user_id']:raise SocialError(404,'Comment ကို မတွေ့ပါ။')
   c.execute("UPDATE comments SET status='deleted' WHERE id=?",(int(match[1]),));return send({'ok':True})
  raise SocialError(404,'မတွေ့ပါ။')
def moderation(h,method,path,q,head,server):
 import chat_service
 try:
  with chat_service.connect() as chat:chat_service.admin(chat,h)
 except chat_service.ChatError:raise SocialError(401,'Chat Admin အဖြစ် Login ဝင်ပါ။')
 data=body(h) if method=='POST' else {}
 with connect() as c:
  if path.endswith('/session') and method=='GET':return response(h,{'ok':True},head=head)
  if path.endswith('/comments') and method=='GET':
   rows=c.execute("SELECT comments.*,users.name FROM comments JOIN users ON users.id=comments.user_id WHERE status!='deleted' ORDER BY id DESC LIMIT 100").fetchall()
   return response(h,{'comments':[{**comment_data(r,None),'status':r['status'],'title':server.BY_ID.get(r['article'],{}).get('title',''),'path':server.BY_ID.get(r['article'],{}).get('path','/')} for r in rows]},head=head)
  if path.endswith('/visibility') and method=='POST':
   ident=data.get('id');hidden=data.get('hidden')
   if not isinstance(ident,int) or not isinstance(hidden,bool):raise SocialError(400,'Comment ကို ပြန်ရွေးပါ။')
   c.execute("UPDATE comments SET status=? WHERE id=? AND status!='deleted'",('hidden' if hidden else 'visible',ident));c.commit();return response(h,{'ok':True})
  raise SocialError(404,'မတွေ့ပါ။')
def handle(h,method,head=False):
 parsed=urlsplit(h.path);path=parsed.path
 if path.startswith('/api/social/avatars/') and method=='GET':
  import avatar_service
  if avatar_service.serve(h,head):return True
 if path in ('/social/','/social','/social/moderation/','/social/moderation','/social/profile','/social/profile/') and method=='GET':h.file(ROOT/'index.html',head,'no-store');return True
 if path in ('/social.js','/social.css','/profile.css','/avatar.css','/discussion.css','/notification.css') and method=='GET':h.file(ROOT/path[1:],head,'no-cache');return True
 if path in ('/api/chat/admin/social/replies','/api/chat/admin/social/reply-visibility'):
  try:
   import discussion_service,server
   discussion_service.moderation(h,method,path,parse_qs(parsed.query),head,server)
  except SocialError as error:response(h,{'message':error.message},error.status,head)
  except (sqlite3.Error,OSError,ValueError,TypeError):response(h,{'message':'ခဏစောင့်ပြီး ပြန်စမ်းပါ။'},503,head)
  return True
 if not path.startswith(('/api/social/','/api/chat/admin/social/')):return False
 try:
  import server
  if path.startswith('/api/chat/admin/social/'):moderation(h,method,path,parse_qs(parsed.query),head,server)
  else:api(h,method,path,parse_qs(parsed.query),head,server)
 except SocialError as error:response(h,{'message':error.message},error.status,head)
 except (sqlite3.Error,OSError,TimeoutError,ValueError,TypeError):response(h,{'message':'ခဏစောင့်ပြီး ပြန်စမ်းပါ။'},503,head)
 return True
