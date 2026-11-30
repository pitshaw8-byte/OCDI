import hashlib,http.cookiejar,json,os,secrets,tempfile,threading,unittest,urllib.request,urllib.error,sys
from pathlib import Path
temp=tempfile.TemporaryDirectory();chatdata=Path(temp.name)/'chat';chatdata.mkdir();os.environ['OCDI_CHAT_DATA']=str(chatdata);os.environ['OCDI_SOCIAL_DATA']=str(Path(temp.name)/'social');os.environ['OCDI_CHAT_ORIGIN']='http://127.0.0.1';os.environ['OCDI_SOCIAL_ORIGIN']='http://127.0.0.1'
admin_password='Isolated-admin-password-12345';salt='b2'*16
(chatdata/'initial-admin.json').write_text(json.dumps({'passwordHash':salt+':'+hashlib.pbkdf2_hmac('sha256',admin_password.encode(),bytes.fromhex(salt),600000).hex()}))
import server,social_service as social,chat_service as chat
httpd=server.Server(('127.0.0.1',0),server.Handler);threading.Thread(target=httpd.serve_forever,daemon=True).start();base='http://127.0.0.1:'+str(httpd.server_port);social.ORIGIN=base;chat.ORIGIN=base
article=server.POSTS[0]['id'];other=server.POSTS[1]['id']
class Client:
 def __init__(self):self.jar=http.cookiejar.CookieJar();self.open=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,data=None,origin=True,csrf=True):
  headers={}
  if data is not None:
   headers['Content-Type']='application/json'
   if origin:headers['Origin']=base
   if csrf:headers['X-CSRF-Token']=self.csrf
  request=urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
  try:r=self.open.open(request,timeout=20)
  except urllib.error.HTTPError as error:r=error
  raw=r.read();payload=json.loads(raw) if raw and 'application/json' in r.headers.get('Content-Type','') else raw
  if isinstance(payload,dict) and payload.get('csrf'):self.csrf=payload['csrf']
  return r.status,payload,dict(r.headers)
class Tests(unittest.TestCase):
 def test_four_character_passwords(self):
  for i,value in enumerate(['1234','abcd','a1b2']):
   client=Client();address='four-'+str(i)+'@example.invalid'
   self.assertEqual(client.call('/api/social/signup',{'name':'Four Reader','email':address,'password':value})[0],201)
   self.assertEqual(client.call('/api/social/logout',{})[0],200)
   self.assertEqual(client.call('/api/social/login',{'email':address,'password':value})[0],200)
  for value in ['','1','ab','123']:
   self.assertEqual(Client().call('/api/social/signup',{'name':'Short Reader','email':'short-'+str(len(value))+'@example.invalid','password':value})[0],400)
 def test_accounts_feed_comments_security_and_moderation(self):
  a,b,guest,admin=Client(),Client(),Client(),Client();password='Isolated-passphrase-12345'
  self.assertEqual(guest.call('/api/social/session')[1]['user'],None)
  self.assertEqual(guest.call('/api/social/feed')[0],401)
  self.assertEqual(guest.call('/api/social/comments',{'article':article,'body':'hello','requestId':secrets.token_urlsafe(16)})[0],401)
  self.assertEqual(a.call('/api/social/signup',{'name':'Reader A','email':'a@example.invalid','password':password},origin=False)[0],403)
  self.assertEqual(a.call('/api/social/signup',{'name':'Reader A','email':'invalid','password':password})[0],400)
  self.assertEqual(a.call('/api/social/signup',{'name':'Reader A','email':'a@example.invalid','password':'abc'})[0],400)
  status,user,headers=a.call('/api/social/signup',{'name':'Reader A','email':'A@EXAMPLE.INVALID','password':password});self.assertEqual(status,201);self.assertEqual(user['user']['email'],'a@example.invalid');self.assertIn('HttpOnly',headers['Set-Cookie']);self.assertIn('SameSite=Strict',headers['Set-Cookie']);self.assertNotIn('password',user['user'])
  self.assertEqual(b.call('/api/social/signup',{'name':'Reader A','email':'a@example.invalid','password':password})[0],409)
  self.assertEqual(b.call('/api/social/signup',{'name':'Reader B','email':'b@example.invalid','password':password})[0],201)
  self.assertEqual(guest.call('/api/social/profile')[0],401)
  self.assertEqual(guest.call('/api/social/profile',{'name':'Guest','bio':''})[0],401)
  self.assertEqual(a.call('/api/social/profile',{'name':'New Name','bio':''},csrf=False)[0],403)
  self.assertEqual(a.call('/api/social/profile',{'name':'x','bio':''})[0],400)
  self.assertEqual(a.call('/api/social/profile',{'name':'Reader A','bio':'x'*301})[0],400)
  before=a.call('/api/social/profile')[1];self.assertEqual(before['total'],0);self.assertNotIn('password',before['user']);self.assertEqual(before['user']['email'],'a@example.invalid')
  edited=a.call('/api/social/profile',{'name':'Updated Reader','bio':'မြန်မာ Profile <script>','userId':'other-user'})[1];self.assertEqual(edited['user']['name'],'Updated Reader');self.assertEqual(edited['user']['bio'],'မြန်မာ Profile <script>')
  self.assertEqual(a.call('/api/social/session')[1]['user']['name'],'Updated Reader');self.assertEqual(b.call('/api/social/profile')[1]['user']['name'],'Reader B')
  self.assertEqual(a.call('/api/social/profile',{'name':'Reader A','bio':'မြန်မာ Profile <script>'})[0],200)
  self.assertEqual(a.call('/social/profile/')[0],200)
  feed=a.call('/api/social/feed?per_page=2')[1];self.assertEqual(len(feed['posts']),2);self.assertEqual(feed['posts'][0]['id'],article);self.assertEqual(feed['total'],len(server.POSTS))
  self.assertEqual(a.call('/api/social/comments',{'article':article,'body':'hello','requestId':secrets.token_urlsafe(16)},csrf=False)[0],403)
  self.assertEqual(a.call('/api/social/comments',{'article':'nonexistent','body':'hello','requestId':secrets.token_urlsafe(16)})[0],404)
  self.assertEqual(a.call('/api/social/comments',{'article':article,'body':'x'*1501,'requestId':secrets.token_urlsafe(16)})[0],400)
  text='မြန်မာလို မှတ်ချက် <img src=x onerror=alert(1)> & "quoted"';message={'article':article,'body':text,'requestId':secrets.token_urlsafe(16)}
  status,sent,_=a.call('/api/social/comments',message);self.assertEqual(status,201);ident=sent['comment']['id'];self.assertEqual(a.call('/api/social/comments',message)[1]['comment']['id'],ident)
  mine=a.call('/api/social/profile')[1];self.assertEqual(mine['total'],1);self.assertEqual(mine['comments'][0]['id'],ident);self.assertTrue(mine['comments'][0]['mine']);self.assertEqual(b.call('/api/social/profile')[1]['total'],0)
  public=guest.call('/api/social/comments?article='+article)[1];self.assertEqual(public['total'],1);self.assertEqual(public['comments'][0]['body'],text);self.assertNotIn('email',public['comments'][0]);self.assertNotIn('user_id',public['comments'][0]);self.assertFalse(public['comments'][0]['mine'])
  self.assertTrue(a.call('/api/social/comments?article='+article)[1]['comments'][0]['mine']);self.assertEqual(a.call('/api/social/feed?per_page=1')[1]['posts'][0]['commentCount'],1)
  self.assertEqual(b.call('/api/social/comments/'+str(ident)+'/delete',{})[0],404)
  self.assertEqual(guest.call('/api/chat/admin/social/comments')[0],401)
  self.assertEqual(admin.call('/api/chat/admin/login',{'password':admin_password})[0],200)
  self.assertEqual(admin.call('/api/chat/admin/social/comments')[0],200)
  self.assertEqual(admin.call('/api/chat/admin/social/visibility',{'id':ident,'hidden':True},origin=False)[0],403)
  self.assertEqual(admin.call('/api/chat/admin/social/visibility',{'id':ident,'hidden':True})[0],200);self.assertEqual(guest.call('/api/social/comments?article='+article)[1]['total'],0)
  self.assertEqual(admin.call('/api/chat/admin/social/visibility',{'id':ident,'hidden':False})[0],200);self.assertEqual(guest.call('/api/social/comments?article='+article)[1]['total'],1)
  self.assertEqual(a.call('/api/social/comments/'+str(ident)+'/delete',{})[0],200);self.assertEqual(guest.call('/api/social/comments?article='+article)[1]['total'],0)
  with social.connect() as c:
   uid=c.execute('SELECT id FROM users WHERE email=?',('a@example.invalid',)).fetchone()[0]
   for n in range(23):c.execute('INSERT INTO comments(article,user_id,body,created,request_id) VALUES(?,?,?,?,?)',(other,uid,'Isolated pagination '+str(n),float(n+1),'page-request-'+str(n)))
   stored=c.execute('SELECT password FROM users WHERE id=?',(uid,)).fetchone()[0];self.assertNotEqual(stored,password);self.assertTrue(social.password_valid(password,stored))
  history=a.call('/api/social/profile')[1];self.assertEqual(history['total'],23);self.assertEqual(len(history['comments']),20);self.assertEqual(history['pages'],2);self.assertEqual(len(a.call('/api/social/profile?page=2')[1]['comments']),3)
  first=a.call('/api/social/comments?article='+other)[1];self.assertEqual(len(first['comments']),20);self.assertTrue(first['more']);second=a.call('/api/social/comments?article='+other+'&before='+str(first['nextBefore']))[1];self.assertEqual(len(second['comments']),3);self.assertFalse(set(c['id'] for c in first['comments'])&set(c['id'] for c in second['comments']))
  self.assertEqual(a.call('/api/social/logout',{},csrf=False)[0],403)
  self.assertEqual(a.call('/api/social/logout',{})[0],200);self.assertEqual(a.call('/api/social/feed')[0],401)
  self.assertEqual(a.call('/api/social/login',{'email':'a@example.invalid','password':'wrong-password'})[0],401);self.assertEqual(a.call('/api/social/login',{'email':'a@example.invalid','password':password})[0],200);self.assertEqual(a.call('/api/social/session')[1]['user']['name'],'Reader A')
  for n in range(5):self.assertEqual(a.call('/api/social/comments',{'article':article,'body':'Rate fixture '+str(n),'requestId':secrets.token_urlsafe(16)})[0],201 if n<4 else 429)
  self.assertEqual(a.call('/social/')[0],200);self.assertEqual(a.call('/social.js')[0],200);self.assertEqual(a.call('/social-data/social.sqlite3')[0],404)
  with social.connect() as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests));httpd.shutdown();httpd.server_close();temp.cleanup()
 if result.wasSuccessful():print(json.dumps({'passed':True,'checks':['signup/login/logout','duplicate and invalid account validation','hashed passwords and private database','authenticated latest news feed','CSRF and origin checks','authenticated comments and idempotency','public authors hide emails','own-comment deletion and IDOR protection','moderator hide/unhide','comment pagination','comment rate limiting','social routes and static assets','private profile and validated edits','profile owner isolation and comment history pagination'],'testStorage':'isolated temporary databases'}))
 sys.exit(0 if result.wasSuccessful() else 1)
