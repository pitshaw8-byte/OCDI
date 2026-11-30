"""Bounded PNG avatars stored on the OCDI volume. No original metadata is retained."""
import base64,binascii,os,re,secrets,struct,zlib
from pathlib import Path
import social_service as social
ROOT=social.DATA/'avatars';ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
with social.connect() as c:c.execute('CREATE TABLE IF NOT EXISTS avatars(user_id TEXT PRIMARY KEY REFERENCES users(id),filename TEXT NOT NULL)')

def url(user_id):
 with social.connect() as c:row=c.execute('SELECT filename FROM avatars WHERE user_id=?',(user_id,)).fetchone()
 return '/api/social/avatars/'+row['filename'] if row else None

def png(encoded):
 if not isinstance(encoded,str) or len(encoded)>1466668:raise ValueError()
 source=base64.b64decode(encoded,validate=True)
 if not 50<=len(source)<=1100000 or source[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError()
 offset=8;header=None;parts=[];ended=False;closed=False
 while offset<len(source):
  if offset+12>len(source):raise ValueError()
  size=struct.unpack('!I',source[offset:offset+4])[0];kind=source[offset+4:offset+8];end=offset+12+size
  if end>len(source):raise ValueError()
  data=source[offset+8:offset+8+size];crc=struct.unpack('!I',source[offset+8+size:end])[0]
  if zlib.crc32(kind+data)&0xffffffff!=crc:raise ValueError()
  if header is None:
   if kind!=b'IHDR' or size!=13:raise ValueError()
   width,height,depth,color,compression,filters,interlace=struct.unpack('!IIBBBBB',data)
   if not 32<=width<=512 or not 32<=height<=512 or depth!=8 or color not in (2,6) or compression or filters or interlace:raise ValueError()
   header=data;stride=width*(3 if color==2 else 4);expected=height*(stride+1)
  elif kind==b'IHDR':raise ValueError()
  elif kind==b'IDAT':
   if closed:raise ValueError()
   parts.append(data)
  elif kind==b'IEND':
   if size or not parts or end!=len(source):raise ValueError()
   ended=True;break
  else:
   if not kind[0]&32:raise ValueError()
   if parts:closed=True
  offset=end
 if not ended:raise ValueError()
 decoder=zlib.decompressobj();raw=decoder.decompress(b''.join(parts),expected+1)
 if len(raw)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:raise ValueError()
 if any(raw[row*(stride+1)]>4 for row in range(height)):raise ValueError()
 def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(raw,6))+chunk(b'IEND',b'')

def update(h,data,c,send):
 viewer=social.current(c,h,True);social.csrf(h,viewer);social.limit(('avatar-attempt',viewer['user_id']),30,3600)
 image=data.get('image','')
 if image is None:clean=None
 else:
  try:clean=png(image)
  except (ValueError,binascii.Error,zlib.error,struct.error):raise social.SocialError(400,'ဓာတ်ပုံကို ပြန်ရွေးပြီး တင်ပါ။ JPG၊ PNG၊ WebP ပုံကို သုံးပါ။')
 social.limit(('avatar-change',viewer['user_id']),10,3600);social.limit(('avatar-day',viewer['user_id']),30,86400)
 if clean is None:c.execute('DELETE FROM avatars WHERE user_id=?',(viewer['user_id'],))
 else:
  filename=secrets.token_hex(24)+'.png';path=ROOT/filename
  descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(descriptor,'wb') as f:f.write(clean)
  c.execute('INSERT INTO avatars(user_id,filename) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET filename=excluded.filename',(viewer['user_id'],filename))
 c.commit();user=c.execute('SELECT * FROM users WHERE id=?',(viewer['user_id'],)).fetchone()
 return send({'user':social.public_user(user)})

def serve(h,head=False):
 path=h.path.split('?',1)[0]
 match=re.fullmatch(r'/api/social/avatars/([a-f0-9]{48}\.png)',path)
 if not match:return False
 with social.connect() as c:row=c.execute('SELECT 1 FROM avatars WHERE filename=?',(match[1],)).fetchone()
 file=ROOT/match[1]
 if not row or not file.is_file():
  h.send_response(204);h.common_headers('image/png',0,'no-store');h.end_headers()
 else:h.file(file,head,'public, max-age=300')
 return True
