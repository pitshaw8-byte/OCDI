"""Private in-app notifications and public, visibility-checked comment anchors."""
import re,time
from urllib.parse import urlencode
import social_service as social
with social.connect() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,recipient TEXT NOT NULL REFERENCES users(id),actor TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL,comment_id INTEGER NOT NULL REFERENCES comments(id),reply_id INTEGER REFERENCES replies(id),created REAL NOT NULL,read_at REAL,event_key TEXT NOT NULL UNIQUE);
 CREATE INDEX IF NOT EXISTS notifications_recipient ON notifications(recipient,id);
 CREATE INDEX IF NOT EXISTS notifications_unread ON notifications(recipient,read_at);''')

VISIBLE=""" FROM notifications n JOIN comments c ON c.id=n.comment_id JOIN users u ON u.id=n.actor LEFT JOIN replies r ON r.id=n.reply_id
 WHERE n.recipient=? AND c.status='visible' AND u.active=1 AND (n.reply_id IS NULL OR (r.status='visible' AND r.comment_id=c.id))
 AND (n.kind!='comment_like' OR EXISTS(SELECT 1 FROM comment_likes l WHERE l.kind='comment' AND l.target=c.id AND l.user_id=n.actor))
 AND (n.kind!='reply_like' OR EXISTS(SELECT 1 FROM comment_likes l WHERE l.kind='reply' AND l.target=r.id AND l.user_id=n.actor))"""

def notify(c,recipient,actor,kind,comment_id,reply_id=None):
 if recipient==actor:return
 key=kind+':'+actor+':'+str(reply_id if reply_id is not None else comment_id)
 c.execute('INSERT OR IGNORE INTO notifications(recipient,actor,kind,comment_id,reply_id,created,event_key) VALUES(?,?,?,?,?,?,?)',(recipient,actor,kind,comment_id,reply_id,time.time(),key))

def counts(c,user):
 row=c.execute('SELECT count(*) AS unread,coalesce(max(n.id),0) AS latestId'+VISIBLE+' AND n.read_at IS NULL',(user,)).fetchone()
 latest=c.execute('SELECT coalesce(max(n.id),0)'+VISIBLE,(user,)).fetchone()[0]
 return {'unread':row['unread'],'latestId':latest}

def link(row,server):
 post=server.BY_ID.get(row['article'])
 if not post:raise social.SocialError(404,'သက်ဆိုင်ရာသတင်းကို မတွေ့ပါ။')
 return post['path']+('?' + urlencode({'reply':row['reply_id']}) if row['reply_id'] is not None else '')+'#comment-'+str(row['comment_id'])

def route(h,method,path,q,data,c,viewer,server,send):
 if path=='/api/social/comment-target' and method=='GET':
  import discussion_service
  ident=social.number(q,'comment',0,9223372036854775807);reply_id=social.number(q,'reply',0,9223372036854775807)
  row=c.execute("SELECT comments.*,users.name FROM comments JOIN users ON users.id=comments.user_id WHERE comments.id=? AND comments.status='visible'",(ident,)).fetchone()
  if not row:raise social.SocialError(404,'ဤ Comment ကို ဖယ်ထားခြင်း သို့မဟုတ် ဖျောက်ထားခြင်း ဖြစ်နိုင်ပါသည်။')
  reply=None
  if reply_id:
   r=c.execute("SELECT replies.*,users.name FROM replies JOIN users ON users.id=replies.user_id WHERE replies.id=? AND comment_id=? AND replies.status='visible'",(reply_id,ident)).fetchone()
   if not r:raise social.SocialError(404,'ဤ Reply ကို ဖယ်ထားခြင်း သို့မဟုတ် ဖျောက်ထားခြင်း ဖြစ်နိုင်ပါသည်။')
   reply=discussion_service.reply_data(c,r,viewer)
  return send({'comment':social.comment_data(row,viewer),'reply':reply})
 viewer=social.current(c,h,True);user=viewer['user_id']
 if path=='/api/social/notifications/count' and method=='GET':return send(counts(c,user))
 if path=='/api/social/notifications' and method=='GET':
  before=social.number(q,'before',9223372036854775807,9223372036854775807)
  rows=c.execute('SELECT n.*,c.article,c.body AS comment_body,u.name,r.body AS reply_body'+VISIBLE+' AND n.id<? ORDER BY n.id DESC LIMIT 21',(user,before)).fetchall();more=len(rows)>20;rows=rows[:20];items=[]
  for row in rows:
   if row['article'] not in server.BY_ID:continue
   items.append({'id':row['id'],'kind':row['kind'],'name':row['name'],'avatar':social.avatar_url(row['actor']),'created':row['created'],'read':row['read_at'] is not None,'commentId':row['comment_id'],'replyId':row['reply_id'],'excerpt':(row['reply_body'] or row['comment_body'])[:150],'url':link(row,server)})
  return send({'notifications':items,'more':more,'nextBefore':rows[-1]['id'] if rows else None,**counts(c,user)})
 if path=='/api/social/notifications/read-all' and method=='POST':
  social.csrf(h,viewer);c.execute('UPDATE notifications SET read_at=? WHERE recipient=? AND read_at IS NULL',(time.time(),user));return send({'ok':True,'unread':0})
 match=re.fullmatch(r'/api/social/notifications/([0-9]{1,18})/open',path)
 if match and method=='POST':
  social.csrf(h,viewer);row=c.execute('SELECT n.*,c.article'+VISIBLE+' AND n.id=?',(user,int(match[1]))).fetchone()
  if not row:raise social.SocialError(404,'ဤ Notification ၏ Comment/Reply ကို မတွေ့ပါ။')
  target=link(row,server);c.execute('UPDATE notifications SET read_at=coalesce(read_at,?) WHERE recipient=? AND id=?',(time.time(),user,row['id']));return send({'url':target})
 raise social.SocialError(404,'မတွေ့ပါ။')
