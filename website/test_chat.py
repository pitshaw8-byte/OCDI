import hashlib, http.server, json, os, tempfile, threading, unittest, urllib.request, urllib.error, http.cookiejar, sys
from pathlib import Path

temp = tempfile.TemporaryDirectory()
os.environ['OCDI_CHAT_DATA'] = temp.name
password='Test-only-password-12345'
salt='a1'*16
Path(temp.name,'initial-admin.json').write_text(json.dumps({'passwordHash':salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()}))
os.environ['OCDI_CHAT_ORIGIN']='http://127.0.0.1'
import chat_service as chat

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def common_headers(self,mime,length,cache='no-store'):
        self.send_header('Content-Type',mime); self.send_header('Content-Length',str(length)); self.send_header('Cache-Control',cache)
    def do_GET(self): chat.handle(self,'GET')
    def do_POST(self): chat.handle(self,'POST')

server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
base='http://127.0.0.1:'+str(server.server_port)
chat.ORIGIN=base

class Client:
    def __init__(self):
        self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
    def call(self,path,data=None,origin=True):
        headers={}
        if data is not None:
            headers['Content-Type']='application/json'
            if origin: headers['Origin']=base
        r=urllib.request.Request(base+'/api/chat/'+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
        try: result=self.opener.open(r)
        except urllib.error.HTTPError as e: result=e
        return result.status,json.loads(result.read())

class Tests(unittest.TestCase):
    def test_full_private_support_flow(self):
        a,b,admin=Client(),Client(),Client()
        self.assertEqual(a.call('session')[1],{'active':False})
        self.assertEqual(a.call('session',{},origin=False)[0],403)
        self.assertEqual(a.call('admin/conversations')[0],401)
        self.assertEqual(a.call('session',{'name':'Visitor A'})[0],200)
        self.assertEqual(b.call('session',{'name':'Visitor B'})[0],200)
        sent={'body':'စမ်းသပ်စာ <script>alert(1)</script>','requestId':'test-request-12345678'}
        self.assertEqual(a.call('messages',sent)[0],200)
        self.assertEqual(a.call('messages',sent)[0],200)
        self.assertEqual(len(a.call('messages')[1]['messages']),1)
        self.assertEqual(b.call('messages')[1]['messages'],[])
        self.assertEqual(admin.call('admin/login',{'password':'wrong'})[0],401)
        self.assertEqual(admin.call('admin/login',{'password':password})[0],200)
        conversations=admin.call('admin/conversations')[1]['conversations']
        self.assertEqual(len(conversations),1)
        ident=conversations[0]['id'];self.assertEqual(conversations[0]['unread'],1)
        self.assertEqual(b.call('admin/messages?id='+ident)[0],401)
        self.assertEqual(len(admin.call('admin/messages?id='+ident)[1]['messages']),1)
        self.assertEqual(admin.call('admin/conversations')[1]['conversations'][0]['unread'],0)
        reply={'id':ident,'body':'OCDI စာပြန်ပါသည်။','requestId':'admin-request-123456'}
        self.assertEqual(admin.call('admin/messages',reply)[0],200)
        self.assertEqual(a.call('session')[1]['unread'],1)
        self.assertEqual(a.call('session')[1]['online'],True)
        self.assertEqual(a.call('messages?after=1')[1]['messages'][0]['body'],reply['body'])
        self.assertEqual(a.call('session')[1]['unread'],0)
        self.assertEqual(b.call('messages')[1]['messages'],[])
        self.assertEqual(admin.call('admin/status',{'id':ident,'status':'closed'})[0],200)
        self.assertEqual(a.call('session')[1]['status'],'closed')
        self.assertEqual(a.call('messages',{'body':'နောက်ထပ် မေးခွန်း','requestId':'another-request-12345'})[0],200)
        self.assertEqual(a.call('session')[1]['status'],'open')
        self.assertEqual(a.call('messages',{'body':'x'*3001,'requestId':'long-request-12345678'})[0],400)
        self.assertEqual(admin.call('admin/password',{'current':'wrong','password':'a-long-new-password'})[0],403)
        self.assertEqual(admin.call('admin/password',{'current':password,'password':'a-long-new-password'})[0],200)
        self.assertEqual(admin.call('admin/conversations')[0],401)
        self.assertEqual(admin.call('admin/login',{'password':password})[0],401)
        self.assertEqual(admin.call('admin/login',{'password':'a-long-new-password'})[0],200)
        self.assertEqual(len(a.call('messages')[1]['messages']),3)
        self.assertEqual(a.call('messages?after='+('9'*80))[0],400)
        self.assertEqual(admin.call('admin/messages?id='+ident+'&after='+('9'*80))[0],400)
        self.assertEqual(admin.call('admin/conversations?page=invalid')[0],400)
        with chat.connect() as c:
            now=chat.time.time()
            for n in range(60):
                fixture='fixture-'+str(n)
                c.execute('INSERT INTO conversations(id,token_hash,name,created,updated) VALUES(?,?,?,?,?)',(fixture,'fixture-hash-'+str(n),'Fixture '+str(n),now-n-10,now-n-10))
                c.execute('INSERT INTO messages(conversation,role,body,created,request_id) VALUES(?,?,?,?,?)',(fixture,'visitor','Searchable historical body '+str(n),now-n-10,'fixture-message-'+str(n)))
        page1=admin.call('admin/conversations')[1]
        page2=admin.call('admin/conversations?page=2')[1]
        self.assertEqual(page1['total'],61)
        self.assertEqual(page1['pages'],2)
        self.assertEqual(len(page1['conversations']),50)
        self.assertEqual(len(page2['conversations']),11)
        self.assertTrue({r['id'] for r in page1['conversations']}.isdisjoint({r['id'] for r in page2['conversations']}))
        self.assertEqual(admin.call('admin/conversations?q=historical%20body%2059')[1]['total'],1)
        self.assertEqual(admin.call('admin/conversations?q=absent-search-text')[1]['total'],0)
        self.assertEqual(admin.call('admin/logout',{})[0],200)
        self.assertEqual(admin.call('admin/conversations')[0],401)
        with chat.connect() as c:
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(c.execute('SELECT count(*) FROM messages').fetchone()[0],63)
            self.assertNotIn(password,Path(chat.DB).read_bytes().decode('latin1'))
        print('PASS: isolated visitors, CSRF, authentication, message persistence, deduplication, unread counts, admin replies, reopen, password rotation, logout, history pagination, full-message search and invalid cursor handling')

if __name__=='__main__':
    result=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    server.shutdown();server.server_close()
    sys.exit(0 if result.wasSuccessful() else 1)
