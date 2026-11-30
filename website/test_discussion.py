import json,secrets,unittest,sys,time
import test_avatar as previous
from test_social import Client,article,social
class DiscussionTests(unittest.TestCase):
 def test_likes_replies_privacy_pagination_and_moderation(self):
  a,b,guest,admin=Client(),Client(),Client(),Client();password='Discussion-isolated-password-123'
  for client,name,address in [(a,'Thread A','thread-a@example.invalid'),(b,'Thread B','thread-b@example.invalid')]:self.assertEqual(client.call('/api/social/signup',{'name':name,'email':address,'password':password})[0],201)
  root=a.call('/api/social/comments',{'article':article,'body':'Isolated discussion root','requestId':secrets.token_urlsafe(20)})[1]['comment']['id'];like='/api/social/comments/'+str(root)+'/like';replies='/api/social/comments/'+str(root)+'/replies'
  self.assertEqual(guest.call(like,{'liked':True})[0],401);self.assertEqual(guest.call(replies,{'body':'Reply','requestId':secrets.token_urlsafe(20)})[0],401)
  self.assertEqual(a.call(like,{'liked':True},csrf=False)[0],403);self.assertEqual(a.call(like,{'liked':True},origin=False)[0],403);self.assertEqual(a.call(like,{'liked':'true'})[0],400)
  self.assertEqual(a.call(like,{'liked':True})[1],{'likeCount':1,'liked':True});self.assertEqual(a.call(like,{'liked':True})[1]['likeCount'],1);self.assertEqual(b.call(like,{'liked':True})[1]['likeCount'],2);self.assertEqual(a.call(like,{'liked':False})[1]['likeCount'],1);self.assertEqual(a.call(like,{'liked':False})[1]['likeCount'],1)
  self.assertEqual(a.call('/api/social/comments/999999999/replies',{'body':'No parent','requestId':secrets.token_urlsafe(20)})[0],404)
  self.assertEqual(a.call(replies,{'body':' ','requestId':secrets.token_urlsafe(20)})[0],400);self.assertEqual(a.call(replies,{'body':'x'*1501,'requestId':secrets.token_urlsafe(20)})[0],400)
  photo=a.call('/api/social/avatar',{'image':previous.encoded(previous.image())})[1]['user']['avatar']
  request={'body':'မြန်မာ Reply <img src=x onerror=alert(1)>','requestId':secrets.token_urlsafe(20)};status,value,_=a.call(replies,request);self.assertEqual(status,201);reply=value['reply'];ident=reply['id'];self.assertEqual(reply['avatar'],photo);self.assertEqual(reply['name'],'Thread A');self.assertTrue(reply['mine'])
  self.assertEqual(a.call(replies,request)[1]['reply']['id'],ident);self.assertEqual(a.call(replies,{**request,'body':'Different'})[0],409)
  public=guest.call(replies)[1];self.assertEqual(public['total'],1);self.assertEqual(public['replies'][0]['body'],request['body']);self.assertFalse(public['replies'][0]['mine']);self.assertNotIn('email',public['replies'][0]);self.assertNotIn('user_id',public['replies'][0])
  rootdata=next(c for c in guest.call('/api/social/comments?article='+article)[1]['comments'] if c['id']==root);self.assertEqual(rootdata['replyCount'],1);self.assertEqual(rootdata['likeCount'],1);self.assertFalse(rootdata['liked'])
  self.assertEqual(a.call('/api/social/replies/'+str(ident)+'/like',{'liked':True})[1]['likeCount'],1)
  self.assertEqual(b.call('/api/social/replies/'+str(ident)+'/delete',{})[0],404)
  self.assertEqual(a.call('/api/social/profile',{'name':'Thread Updated','bio':''})[0],200);self.assertEqual(guest.call(replies)[1]['replies'][0]['name'],'Thread Updated')
  self.assertEqual(guest.call('/api/chat/admin/social/replies')[0],401);self.assertEqual(admin.call('/api/chat/admin/login',{'password':previous.old.admin_password})[0],200)
  self.assertEqual(admin.call('/api/chat/admin/social/reply-visibility',{'id':ident,'hidden':True},origin=False)[0],403)
  self.assertEqual(admin.call('/api/chat/admin/social/reply-visibility',{'id':ident,'hidden':True})[0],200);self.assertEqual(guest.call(replies)[1]['total'],0);self.assertEqual(a.call('/api/social/replies/'+str(ident)+'/like',{'liked':False})[0],404)
  self.assertEqual(admin.call('/api/chat/admin/social/reply-visibility',{'id':ident,'hidden':False})[0],200);self.assertEqual(guest.call(replies)[1]['total'],1)
  self.assertEqual(admin.call('/api/chat/admin/social/visibility',{'id':root,'hidden':True})[0],200);self.assertEqual(guest.call(replies)[0],404);self.assertEqual(a.call(like,{'liked':True})[0],404)
  self.assertEqual(admin.call('/api/chat/admin/social/visibility',{'id':root,'hidden':False})[0],200)
  self.assertEqual(a.call('/api/social/replies/'+str(ident)+'/delete',{})[0],200);self.assertEqual(guest.call(replies)[1]['total'],0)
  with social.connect() as c:
   uid=c.execute('SELECT id FROM users WHERE email=?',('thread-b@example.invalid',)).fetchone()[0]
   for n in range(23):c.execute('INSERT INTO replies(comment_id,user_id,body,created,request_id) VALUES(?,?,?,?,?)',(root,uid,'Pagination '+str(n),time.time(),'reply-page-'+str(n)))
  page=guest.call(replies)[1];self.assertEqual(len(page['replies']),20);self.assertTrue(page['more']);nextpage=guest.call(replies+'?before='+str(page['nextBefore']))[1];self.assertEqual(len(nextpage['replies']),3);self.assertFalse(nextpage['more']);self.assertFalse(set(r['id'] for r in page['replies'])&set(r['id'] for r in nextpage['replies']))
  for n in range(5):self.assertEqual(a.call(replies,{'body':'Rate fixture '+str(n),'requestId':secrets.token_urlsafe(20)})[0],201 if n<4 else 429)
  self.assertEqual(a.call('/api/social/comments/'+str(root)+'/delete',{})[0],200);self.assertEqual(guest.call(replies)[0],404)
if __name__=='__main__':
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(previous.old.Tests),unittest.defaultTestLoader.loadTestsFromTestCase(previous.AvatarTests),unittest.defaultTestLoader.loadTestsFromTestCase(DiscussionTests)]);result=unittest.TextTestRunner().run(suite);previous.old.httpd.shutdown();previous.old.httpd.server_close();previous.old.temp.cleanup()
 if result.wasSuccessful():print(json.dumps({'passed':True,'checks':['accounts/profile/avatar/comments regression','idempotent like/unlike counts','reply validation and idempotency','reply current profile image/name','reply pagination','ownership and private data protection','CSRF/origin protection','reply moderation and parent visibility','reply deletion and rate limits'],'storage':'isolated temporary databases'}))
 sys.exit(0 if result.wasSuccessful() else 1)
