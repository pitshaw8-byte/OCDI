"""Private, same-origin OCDI support chat; Python standard library only."""
import hashlib, hmac, http.cookies, json, os, re, secrets, sqlite3, threading, time
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('OCDI_CHAT_DATA', '/app/chat-data'))
DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
DB = DATA / 'chat.sqlite3'
ORIGIN = os.environ.get('OCDI_CHAT_ORIGIN', 'https://ocdi.digitalnetmyanmar.tech')
COOKIE_SECURE = ORIGIN.startswith('https:')
LOCK = threading.Lock()
RATES = {}

@contextmanager
def connect():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c:
            yield c
    finally:
        c.close()

with connect() as c:
    c.executescript('''
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS conversations(
      id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
      created REAL NOT NULL, updated REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open',
      admin_read INTEGER NOT NULL DEFAULT 0, visitor_read INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS messages(
      id INTEGER PRIMARY KEY AUTOINCREMENT, conversation TEXT NOT NULL REFERENCES conversations(id),
      role TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL, request_id TEXT NOT NULL,
      UNIQUE(conversation,role,request_id));
    CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation,id);
    CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,expires REAL NOT NULL);
    ''')
    secret_file = DATA / 'initial-admin.json'
    if secret_file.exists():
        initial = json.loads(secret_file.read_text())
        c.execute("INSERT OR IGNORE INTO settings VALUES('password',?)", (initial['passwordHash'],))
    c.execute("INSERT OR IGNORE INTO settings VALUES('admin_seen','0')")
os.chmod(DB, 0o600)

class ChatError(Exception):
    def __init__(self, status, message): self.status, self.message = status, message

def digest(token): return hashlib.sha256(token.encode()).hexdigest()

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()

def password_valid(password, stored):
    try: return hmac.compare_digest(password_hash(password, stored.split(':')[0]), stored)
    except (ValueError, TypeError): return False

def cookie(h, key):
    try:
        jar = http.cookies.SimpleCookie(); jar.load(h.headers.get('Cookie', ''))
        token = jar[key].value if key in jar else ''
        return token if re.fullmatch('[A-Za-z0-9_-]{40,100}', token) else ''
    except http.cookies.CookieError: return ''

def cookie_header(key, token, age):
    return f'{key}={token}; Path=/api/chat/; HttpOnly; SameSite=Strict; Max-Age={age}' + ('; Secure' if COOKIE_SECURE else '')

def response(h, data, status=200, cookies=(), head=False):
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
    h.send_response(status)
    h.common_headers('application/json; charset=utf-8', len(raw), 'no-store')
    for value in cookies: h.send_header('Set-Cookie', value)
    h.end_headers()
    if not head: h.wfile.write(raw)

def ip(h):
    forwarded = h.headers.get('X-Forwarded-For', '')
    return (forwarded.split(',')[-1].strip() or h.client_address[0])[:128]

def limit(key, maximum, seconds):
    now = time.monotonic()
    with LOCK:
        if len(RATES) > 10000:
            for old in list(RATES):
                if RATES[old][0] < now: del RATES[old]
        expiry, count = RATES.get(key, (now+seconds, 0))
        if expiry < now: expiry, count = now+seconds, 0
        if count >= maximum: raise ChatError(429, 'ခဏစောင့်ပြီး ပြန်စမ်းပါ။')
        RATES[key] = (expiry, count+1)

def data_body(h):
    if h.headers.get('Origin') != ORIGIN: raise ChatError(403, 'ဤ website မှသာ ပေးပို့နိုင်ပါသည်။')
    if h.headers.get('Content-Type', '').split(';')[0] != 'application/json': raise ChatError(415, 'JSON လိုအပ်ပါသည်။')
    try: size = int(h.headers.get('Content-Length', '0'))
    except ValueError: raise ChatError(400, 'မမှန်သော request ဖြစ်ပါသည်။')
    if size <= 0 or size > 16384: raise ChatError(413, 'စာရှည်လွန်းနေပါသည်။')
    h.connection.settimeout(15)
    try:
        data = json.loads(h.rfile.read(size))
        if not isinstance(data, dict): raise ValueError()
        return data
    except (ValueError, UnicodeDecodeError): raise ChatError(400, 'မမှန်သော request ဖြစ်ပါသည်။')

def visitor(c, h):
    token = cookie(h, 'ocdi_visitor')
    row = c.execute('SELECT * FROM conversations WHERE token_hash=?', (digest(token),)).fetchone() if token else None
    if not row: raise ChatError(401, 'Chat ကို ပြန်ဖွင့်ပါ။')
    return row

def admin(c, h):
    token = cookie(h, 'ocdi_admin')
    row = c.execute('SELECT * FROM sessions WHERE token_hash=? AND expires>?', (digest(token), time.time())).fetchone() if token else None
    if not row: raise ChatError(401, 'Admin အဖြစ် ဝင်ရောက်ရန် လိုအပ်ပါသည်။')

def conversation(c, ident):
    row = c.execute('SELECT * FROM conversations WHERE id=?', (ident,)).fetchone()
    if not row: raise ChatError(404, 'စကားပြောမှတ်တမ်း မတွေ့ပါ။')
    return row

def messages(c, ident, after):
    return [dict(r) for r in c.execute('SELECT id,role,body,created FROM messages WHERE conversation=? AND id>? ORDER BY id LIMIT 100', (ident,after))]

def cursor(q, key='after', default='0'):
    try:
        value=int(q.get(key,[default])[0])
        if value<0 or value>9223372036854775807: raise ValueError()
        return value
    except (ValueError,TypeError): raise ChatError(400,'စာမျက်နှာ နံပါတ် မမှန်ပါ။')

def message(c, ident, role, data):
    text = data.get('body', '')
    key = data.get('requestId', '')
    if not isinstance(text, str) or not text.strip() or len(text) > 3000: raise ChatError(400, 'စာသား ၁ လုံးမှ ၃၀၀၀ လုံးအတွင်း ပေးပို့ပါ။')
    if not isinstance(key, str) or not re.fullmatch('[A-Za-z0-9_-]{16,100}', key): raise ChatError(400, 'မမှန်သော စာပို့ request ဖြစ်ပါသည်။')
    now = time.time()
    c.execute('INSERT OR IGNORE INTO messages(conversation,role,body,created,request_id) VALUES(?,?,?,?,?)', (ident,role,text.strip(),now,key))
    c.execute("UPDATE conversations SET updated=?,status='open' WHERE id=?", (now,ident))
    row = c.execute('SELECT id,role,body,created FROM messages WHERE conversation=? AND role=? AND request_id=?', (ident,role,key)).fetchone()
    return dict(row)

def api(h, method, path, q, head):
    data = data_body(h) if method == 'POST' else {}
    limit(('requests',ip(h)), 3000, 60)
    with connect() as c:
        def send(data, status=200, cookies=(), head=False):
            c.commit()
            return response(h, data, status, cookies, head)
        if path == '/api/chat/session' and method == 'GET':
            try: row = visitor(c,h)
            except ChatError: return send( {'active':False}, head=head)
            unread = c.execute("SELECT count(*) FROM messages WHERE conversation=? AND role='admin' AND id>?",(row['id'],row['visitor_read'])).fetchone()[0]
            seen = float(c.execute("SELECT value FROM settings WHERE key='admin_seen'").fetchone()[0])
            return send( {'active':True,'name':row['name'],'status':row['status'],'unread':unread,'online':seen>time.time()-90}, head=head)
        if path == '/api/chat/session' and method == 'POST':
            try: row = visitor(c,h); return send( {'active':True,'name':row['name']})
            except ChatError: pass
            limit(('new',ip(h)),60,3600)
            name = data.get('name','ဧည့်သည်')
            if not isinstance(name,str) or len(name)>80: raise ChatError(400,'အမည်သည် စာလုံး ၈၀ ထက် မကျော်ရပါ။')
            name = name.strip() or 'ဧည့်သည်'
            token, ident = secrets.token_urlsafe(32), secrets.token_hex(12)
            now=time.time()
            c.execute('INSERT INTO conversations(id,token_hash,name,created,updated) VALUES(?,?,?,?,?)',(ident,digest(token),name,now,now))
            c.commit()
            return send({'active':True,'name':name},cookies=[cookie_header('ocdi_visitor',token,2592000)])
        if path == '/api/chat/messages' and method == 'GET':
            row=visitor(c,h)
            after=cursor(q)
            result=messages(c,row['id'],after)
            if result: c.execute('UPDATE conversations SET visitor_read=max(visitor_read,?) WHERE id=?',(result[-1]['id'],row['id']))
            return send({'messages':result,'status':row['status'],'more':len(result)==100},head=head)
        if path == '/api/chat/messages' and method == 'POST':
            row=visitor(c,h);limit(('send',row['id']),30,60)
            result=message(c,row['id'],'visitor',data)
            return send({'message':result})
        if path == '/api/chat/admin/login' and method == 'POST':
            limit(('login',ip(h)),8,900)
            stored=c.execute("SELECT value FROM settings WHERE key='password'").fetchone()
            password=data.get('password','')
            if not isinstance(password,str) or len(password)>200 or not stored or not password_valid(password,stored[0]): raise ChatError(401,'Password မမှန်ပါ။')
            token=secrets.token_urlsafe(32)
            c.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))
            c.execute('INSERT INTO sessions VALUES(?,?)',(digest(token),time.time()+28800))
            c.commit()
            return send({'ok':True},cookies=[cookie_header('ocdi_admin',token,28800)])
        if path.startswith('/api/chat/admin/'):
            admin(c,h)
            if path == '/api/chat/admin/session' and method=='GET': return send({'ok':True},head=head)
            if path == '/api/chat/admin/logout' and method=='POST':
                c.execute('DELETE FROM sessions WHERE token_hash=?',(digest(cookie(h,'ocdi_admin')),))
                return send({'ok':True},cookies=[cookie_header('ocdi_admin','',0)])
            if path == '/api/chat/admin/password' and method=='POST':
                old,new=data.get('current',''),data.get('password','')
                stored=c.execute("SELECT value FROM settings WHERE key='password'").fetchone()[0]
                if not isinstance(old,str) or not password_valid(old,stored): raise ChatError(403,'လက်ရှိ password မမှန်ပါ။')
                if not isinstance(new,str) or not 14<=len(new)<=200: raise ChatError(400,'Password စာလုံး အနည်းဆုံး ၁၄ လုံး သုံးပါ။')
                c.execute("UPDATE settings SET value=? WHERE key='password'",(password_hash(new),))
                c.execute('DELETE FROM sessions')
                return send({'ok':True},cookies=[cookie_header('ocdi_admin','',0)])
            if path == '/api/chat/admin/conversations' and method=='GET':
                c.execute("UPDATE settings SET value=? WHERE key='admin_seen'",(str(time.time()),))
                query=q.get('q',[''])[0].strip()[:100]
                where='''WHERE EXISTS(SELECT 1 FROM messages WHERE conversation=conversations.id)
                AND (?='' OR instr(lower(name),lower(?))>0 OR EXISTS(
                  SELECT 1 FROM messages WHERE conversation=conversations.id AND instr(lower(body),lower(?))>0))'''
                values=(query,query,query)
                total=c.execute('SELECT count(*) FROM conversations '+where,values).fetchone()[0]
                pages=max(1,(total+49)//50)
                page=max(1,min(cursor(q,'page','1'),pages))
                rows=c.execute('''SELECT id,name,created,updated,status,
                (SELECT count(*) FROM messages WHERE conversation=conversations.id AND role='visitor' AND id>admin_read) AS unread,
                (SELECT body FROM messages WHERE conversation=conversations.id ORDER BY id DESC LIMIT 1) AS preview
                FROM conversations '''+where+''' ORDER BY updated DESC,id DESC LIMIT 50 OFFSET ?''',values+((page-1)*50,)).fetchall()
                unread=c.execute("SELECT count(*) FROM messages m JOIN conversations c ON c.id=m.conversation WHERE m.role='visitor' AND m.id>c.admin_read").fetchone()[0]
                return send({'conversations':[dict(r) for r in rows],'total':total,'page':page,'pages':pages,'unread':unread},head=head)
            ident=q.get('id',[''])[0] if method=='GET' else data.get('id','')
            if not isinstance(ident,str): raise ChatError(400,'စကားပြော နံပါတ် မမှန်ပါ။')
            row=conversation(c,ident)
            if path=='/api/chat/admin/messages' and method=='GET':
                after=cursor(q)
                result=messages(c,ident,after)
                if result: c.execute('UPDATE conversations SET admin_read=max(admin_read,?) WHERE id=?',(result[-1]['id'],ident))
                return send({'messages':result,'name':row['name'],'status':row['status'],'more':len(result)==100},head=head)
            if path=='/api/chat/admin/messages' and method=='POST':
                limit(('admin-send',ip(h)),60,60)
                return send({'message':message(c,ident,'admin',data)})
            if path=='/api/chat/admin/status' and method=='POST':
                status=data.get('status','')
                if status not in ['open','closed']: raise ChatError(400,'အခြေအနေ မမှန်ပါ။')
                c.execute('UPDATE conversations SET status=? WHERE id=?',(status,ident))
                return send({'ok':True})
        raise ChatError(404,'Chat လမ်းကြောင်း မတွေ့ပါ။')

def handle(h, method, head=False):
    parsed=urlsplit(h.path); path=parsed.path
    static={'/chat/':'chat.html','/chat/admin/':'chat-admin.html','/chat.js':'chat.js','/chat-admin.js':'chat-admin.js','/chat-widget.js':'chat-widget.js','/chat.css':'chat.css'}
    if path in ['/chat','/chat/admin'] and method=='GET': h.redirect(path+'/');return True
    if path in static and method=='GET': h.file(ROOT/static[path],head,'no-store');return True
    if not path.startswith('/api/chat/'): return False
    try: api(h,method,path,parse_qs(parsed.query),head)
    except ChatError as e: response(h,{'message':e.message},e.status,head=head)
    except (BrokenPipeError, ConnectionResetError): pass
    except Exception as e:
        h.log_error('Chat request failed: %s',type(e).__name__)
        response(h,{'message':'ခေတ္တ ပို့မရပါ။ သင့်စာကို မဖျက်ဘဲ ပြန်စမ်းပါ။'},503,head=head)
    return True

