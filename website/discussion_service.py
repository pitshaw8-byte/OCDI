"""Authenticated, idempotent likes and one-level comment threads."""
import re,time
import social_service as social
with social.connect() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY AUTOINCREMENT,comment_id INTEGER NOT NULL REFERENCES comments(id),user_id TEXT NOT NULL REFERENCES users(id),body TEXT NOT NULL,created REAL NOT NULL,status TEXT NOT NULL DEFAULT 'visible',request_id TEXT NOT NULL,UNIQUE(user_id,request_id));
 CREATE INDEX IF NOT EXISTS replies_parent ON replies(comment_id,status,id);
 CREATE TABLE IF NOT EXISTS comment_likes(user_id TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL,target INTEGER NOT NULL,created REAL NOT NULL,PRIMARY KEY(user_id,kind,target));
 CREATE INDEX IF NOT EXISTS likes_target ON comment_likes(kind,target);''')

def metrics(c,kind,ident,viewer):
 count=c.execute('SELECT count(*) FROM comment_likes WHERE kind=? AND target=?',(kind,ident)).fetchone()[0]
 liked=bool(viewer and c.execute('SELECT 1 FROM comment_likes WHERE kind=? AND target=? AND user_id=?',(kind,ident,viewer['user_id'])).fetchone())
 return {'likeCount':count,'liked':liked}

def summary(ident,viewer):
 with social.connect() as c:
  return {**metrics(c,'comment',ident,viewer),'replyCount':c.execute("SELECT count(*) FROM replies WHERE comment_id=? AND status='visible'",(ident,)).fetchone()[0]}

def parent(c,ident):
 row=c.execute("SELECT * FROM comments WHERE id=? AND status='visible'",(ident,)).fetchone()
 if not row:raise social.SocialError(404,'ဤ Comment ကို မတွေ့ပါ။')
 return row

def reply_data(c,row,viewer):
 return {'id':row['id'],'commentId':row['comment_id'],'name':row['name'],'avatar':social.avatar_url(row['user_id']),'body':row['body'],'created':row['created'],'mine':bool(viewer and viewer['user_id']==row['user_id']),**metrics(c,'reply',row['id'],viewer)}

def route(h,method,path,q,data,c,viewer,server,send):
 import notification_service
 match=re.fullmatch(r'/api/social/(comments|replies)/([0-9]{1,18})/(like|replies|delete)',path)
 if not match:raise social.SocialError(404,'မတွေ့ပါ။')
 kind,ident,action=match[1],int(match[2]),match[3]
 if action=='delete' and kind=='replies' and method=='POST':
  viewer=social.current(c,h,True);social.csrf(h,viewer);row=c.execute('SELECT * FROM replies WHERE id=?',(ident,)).fetchone()
  if not row or row['user_id']!=viewer['user_id']:raise social.SocialError(404,'Reply ကို မတွေ့ပါ။')
  c.execute("UPDATE replies SET status='deleted' WHERE id=?",(ident,));return send({'ok':True})
 if kind=='comments':root=parent(c,ident)
 else:
  row=c.execute("SELECT * FROM replies WHERE id=? AND status='visible'",(ident,)).fetchone()
  if not row:raise social.SocialError(404,'Reply ကို မတွေ့ပါ။')
  root=parent(c,row['comment_id'])
 if action=='like' and method=='POST':
  viewer=social.current(c,h,True);social.csrf(h,viewer);liked=data.get('liked')
  if not isinstance(liked,bool):raise social.SocialError(400,'Like ကို ပြန်ရွေးပါ။')
  social.limit(('likes',viewer['user_id']),120,60);target='comment' if kind=='comments' else 'reply'
  if liked:
   inserted=c.execute('INSERT OR IGNORE INTO comment_likes VALUES(?,?,?,?)',(viewer['user_id'],target,ident,time.time()))
   if inserted.rowcount:notification_service.notify(c,root['user_id'] if kind=='comments' else row['user_id'],viewer['user_id'],'comment_like' if kind=='comments' else 'reply_like',root['id'],None if kind=='comments' else ident)
  else:c.execute('DELETE FROM comment_likes WHERE user_id=? AND kind=? AND target=?',(viewer['user_id'],target,ident))
  return send(metrics(c,target,ident,viewer))
 if kind!='comments' or action!='replies':raise social.SocialError(404,'မတွေ့ပါ။')
 if method=='POST':
  viewer=social.current(c,h,True);social.csrf(h,viewer);body=data.get('body');request=data.get('requestId','')
  if not isinstance(body,str) or not 1<=len(body.strip())<=1500 or any(ord(ch)<32 and ch not in '\n\t' for ch in body):raise social.SocialError(400,'Reply ကို စာလုံး ၁ လုံးမှ ၁၅၀၀ လုံးအတွင်း ရေးပါ။')
  if not isinstance(request,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,100}',request):raise social.SocialError(400,'စာပို့ request မမှန်ပါ။')
  existing=c.execute('SELECT * FROM replies WHERE user_id=? AND request_id=?',(viewer['user_id'],request)).fetchone()
  if existing:
   if existing['comment_id']!=ident or existing['body']!=body.strip():raise social.SocialError(409,'Reply ကို ပြန်စစ်ပါ။')
  else:
   social.limit(('replies',viewer['user_id']),5,60);social.limit(('replies-day',viewer['user_id']),100,86400)
   inserted=c.execute('INSERT INTO replies(comment_id,user_id,body,created,request_id) VALUES(?,?,?,?,?)',(ident,viewer['user_id'],body.strip(),time.time(),request))
   notification_service.notify(c,root['user_id'],viewer['user_id'],'comment_reply',root['id'],inserted.lastrowid)
  row=c.execute('SELECT replies.*,users.name FROM replies JOIN users ON users.id=replies.user_id WHERE replies.user_id=? AND request_id=?',(viewer['user_id'],request)).fetchone()
  return send({'reply':reply_data(c,row,viewer)},201)
 if method!='GET':raise social.SocialError(404,'မတွေ့ပါ။')
 before=social.number(q,'before',9223372036854775807,9223372036854775807);rows=c.execute("SELECT replies.*,users.name FROM replies JOIN users ON users.id=replies.user_id WHERE comment_id=? AND status='visible' AND replies.id<? ORDER BY replies.id DESC LIMIT 21",(ident,before)).fetchall();more=len(rows)>20;rows=rows[:20]
 total=c.execute("SELECT count(*) FROM replies WHERE comment_id=? AND status='visible'",(ident,)).fetchone()[0]
 return send({'replies':[reply_data(c,row,viewer) for row in rows],'total':total,'more':more,'nextBefore':rows[-1]['id'] if rows else None})

def moderation(h,method,path,q,head,server):
 import chat_service
 try:
  with chat_service.connect() as chat:chat_service.admin(chat,h)
 except chat_service.ChatError:raise social.SocialError(401,'Chat Admin အဖြစ် Login ဝင်ပါ။')
 data=social.body(h) if method=='POST' else {}
 with social.connect() as c:
  if path.endswith('/reply-visibility') and method=='POST':
   ident=data.get('id');hidden=data.get('hidden')
   if not isinstance(ident,int) or isinstance(ident,bool) or not isinstance(hidden,bool):raise social.SocialError(400,'Reply ကို ပြန်ရွေးပါ။')
   c.execute("UPDATE replies SET status=? WHERE id=? AND status!='deleted'",('hidden' if hidden else 'visible',ident));c.commit();return social.response(h,{'ok':True})
  if path.endswith('/replies') and method=='GET':
   rows=c.execute("SELECT replies.*,users.name,comments.article FROM replies JOIN users ON users.id=replies.user_id JOIN comments ON comments.id=replies.comment_id WHERE replies.status!='deleted' ORDER BY replies.id DESC LIMIT 100").fetchall()
   return social.response(h,{'replies':[{**reply_data(c,row,None),'status':row['status'],'title':server.BY_ID.get(row['article'],{}).get('title',''),'path':server.BY_ID.get(row['article'],{}).get('path','/')} for row in rows]},head=head)
 raise social.SocialError(404,'မတွေ့ပါ။')
