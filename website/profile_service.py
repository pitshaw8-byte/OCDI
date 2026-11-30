"""Private profile and comment history for the current OCDI reader."""
import math
import social_service as social

def profile(h,method,q,data,c,server,send):
 viewer=social.current(c,h,True)
 c.execute('CREATE TABLE IF NOT EXISTS profiles(user_id TEXT PRIMARY KEY REFERENCES users(id),bio TEXT NOT NULL DEFAULT \'\')')
 if method=='POST':
  social.csrf(h,viewer);name=data.get('name');bio=data.get('bio','')
  if not isinstance(name,str) or not 2<=len(name.strip())<=60 or any(ord(ch)<32 for ch in name):raise social.SocialError(400,'အမည်ကို စာလုံး ၂ လုံးမှ ၆၀ လုံးအတွင်း ဖြည့်ပါ။')
  if not isinstance(bio,str) or len(bio)>300 or any(ord(ch)<32 and ch not in '\n\t' for ch in bio):raise social.SocialError(400,'ကိုယ်ရေးအကျဉ်းကို စာလုံး ၃၀၀ အတွင်း ရေးပါ။')
  social.limit(('profile-edit',viewer['user_id']),20,3600)
  c.execute('UPDATE users SET name=? WHERE id=?',(name.strip(),viewer['user_id']))
  c.execute('INSERT INTO profiles(user_id,bio) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET bio=excluded.bio',(viewer['user_id'],bio.strip()))
 elif method!='GET':raise social.SocialError(404,'မတွေ့ပါ။')
 user=c.execute('SELECT id,name,email,created FROM users WHERE id=?',(viewer['user_id'],)).fetchone()
 bio=c.execute('SELECT bio FROM profiles WHERE user_id=?',(viewer['user_id'],)).fetchone()
 total=c.execute("SELECT count(*) FROM comments WHERE user_id=? AND status!='deleted'",(viewer['user_id'],)).fetchone()[0]
 pages=max(1,math.ceil(total/20));page=min(pages,max(1,social.number(q,'page',1)))
 rows=c.execute("SELECT comments.*,users.name FROM comments JOIN users ON users.id=comments.user_id WHERE user_id=? AND status!='deleted' ORDER BY comments.id DESC LIMIT 20 OFFSET ?",(viewer['user_id'],(page-1)*20)).fetchall()
 history=[]
 for row in rows:
  post=server.BY_ID.get(row['article'])
  history.append({**social.comment_data(row,viewer),'status':row['status'],'title':post['title'] if post else 'စွမ်းအားရှင် သတင်း','path':post['path'] if post else None})
 return send({'user':{**dict(user),'avatar':social.avatar_url(user['id']),'bio':bio['bio'] if bio else ''},'comments':history,'total':total,'page':page,'pages':pages})
