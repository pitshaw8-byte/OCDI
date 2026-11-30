import base64,json,struct,zlib,unittest,sys,secrets
import test_social as old
from test_social import Client,article,base,social
def image(color=80,width=64,height=64,filter_byte=0,raw_extra=b''):
 def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
 raw=(bytes([filter_byte])+bytes([color,100,150,255])*width)*height+raw_extra
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',width,height,8,6,0,0,0))+chunk(b'tEXt',b'Secret metadata\x00must be stripped')+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
def encoded(value):return base64.b64encode(value).decode()
class AvatarTests(unittest.TestCase):
 def test_avatar_validation_ownership_comment_updates_and_removal(self):
  a,b,guest=Client(),Client(),Client();password='Avatar-isolated-password-123'
  self.assertEqual(a.call('/api/social/signup',{'name':'Photo A','email':'photo-a@example.invalid','password':password})[0],201)
  self.assertEqual(b.call('/api/social/signup',{'name':'Photo B','email':'photo-b@example.invalid','password':password})[0],201)
  photo=encoded(image())
  self.assertEqual(guest.call('/api/social/avatar',{'image':photo})[0],401)
  self.assertEqual(a.call('/api/social/avatar',{'image':photo},csrf=False)[0],403)
  self.assertEqual(a.call('/api/social/avatar',{'image':photo},origin=False)[0],403)
  for bad in ['not base64',encoded(b'<svg onload=alert(1)>'),encoded(image(width=1024)),encoded(image(filter_byte=5)),encoded(image(raw_extra=b'x'*100000)),encoded(image()[:-1]+b'x')]:
   self.assertEqual(a.call('/api/social/avatar',{'image':bad})[0],400)
  status,value,_=a.call('/api/social/avatar',{'image':photo});self.assertEqual(status,200);first=value['user']['avatar'];self.assertRegex(first,r'^/api/social/avatars/[a-f0-9]{48}\.png$')
  status,raw,headers=guest.call(first);self.assertEqual(status,200);self.assertIn('image/png',headers['Content-Type']);self.assertTrue(raw.startswith(b'\x89PNG'));self.assertNotIn(b'Secret metadata',raw)
  self.assertEqual(a.call('/api/social/profile')[1]['user']['avatar'],first);self.assertEqual(a.call('/api/social/session')[1]['user']['avatar'],first);self.assertIsNone(b.call('/api/social/profile')[1]['user']['avatar'])
  self.assertEqual(a.call('/api/social/comments',{'article':article,'body':'Isolated avatar comment','requestId':secrets.token_urlsafe(20)})[0],201)
  comments=guest.call('/api/social/comments?article='+article)[1]['comments'];mine=next(c for c in comments if c['name']=='Photo A');self.assertEqual(mine['avatar'],first);self.assertNotIn('email',mine)
  second=a.call('/api/social/avatar',{'image':encoded(image(200)),'userId':'other-user'})[1]['user']['avatar'];self.assertNotEqual(first,second);self.assertEqual(guest.call(first)[0],204);self.assertIsNone(b.call('/api/social/session')[1]['user']['avatar'])
  updated=next(c for c in guest.call('/api/social/comments?article='+article)[1]['comments'] if c['name']=='Photo A');self.assertEqual(updated['avatar'],second)
  self.assertEqual(a.call('/api/social/profile',{'name':'Photo Updated','bio':''})[0],200);updated=next(c for c in guest.call('/api/social/comments?article='+article)[1]['comments'] if c['name']=='Photo Updated');self.assertEqual(updated['avatar'],second)
  self.assertIsNone(a.call('/api/social/avatar',{'image':None})[1]['user']['avatar']);self.assertEqual(guest.call(second)[0],204);self.assertIsNone(next(c for c in guest.call('/api/social/comments?article='+article)[1]['comments'] if c['name']=='Photo Updated')['avatar'])
  self.assertEqual(guest.call('/social-data/avatars/'+first.split('/')[-1])[0],404);self.assertEqual(guest.call('/avatar_service.py')[0],404)
if __name__=='__main__':
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(old.Tests),unittest.defaultTestLoader.loadTestsFromTestCase(AvatarTests)]);result=unittest.TextTestRunner().run(suite);old.httpd.shutdown();old.httpd.server_close();old.temp.cleanup()
 if result.wasSuccessful():print(json.dumps({'passed':True,'checks':['existing accounts/profile/comments/moderation','image validation and metadata stripping','bounded decompression and dimensions','anonymous and CSRF protection','own avatar isolation','public comment avatar and name updates','replace/remove old image retirement','private upload directory protection'],'storage':'isolated temporary databases and images'}))
 sys.exit(0 if result.wasSuccessful() else 1)
