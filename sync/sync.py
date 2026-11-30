#!/usr/bin/env python3
"""PCT -> OCDI. Fetch public posts, stage complete media, commit unique sources."""
import argparse,calendar,collections,datetime as dt,fcntl,hashlib,html,importlib.util,json,os,re,shutil,ssl,subprocess,sys,time,unicodedata,urllib.parse as up,urllib.request as ur,uuid
from pathlib import Path
from html.parser import HTMLParser
BASE=Path('/var/lib/docker/volumes/ocdi_home_site/_data')
ROOT=BASE/'releases/notification1'
ASSETS=BASE/'assets'
STATE=Path('/var/lib/ocdi-pct-sync');STATE.mkdir(parents=True,exist_ok=True)
API='https://pct.com.mm/wp-json/wp/v2/'
ORIGIN='https://ocdi.digitalnetmyanmar.tech'
CONTAINER='ocdi-home-ocdi-web-1'
TLS=ssl.create_default_context()
if (ROOT/'rapidssl-intermediate.pem').exists():TLS.load_verify_locations(cafile=str(ROOT/'rapidssl-intermediate.pem'))
def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def load(p,default):return json.loads(p.read_text()) if p.exists() else default
def atomic(p,obj):
 p.parent.mkdir(parents=True,exist_ok=True);t=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp');t.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')));os.replace(t,p)
def canonical(s):
 p=up.urlsplit(html.unescape(s));return unicodedata.normalize('NFC',up.unquote(p.path)).rstrip('/') or '/'
def plain(s):return re.sub(r'\s+',' ',html.unescape(re.sub('<[^>]*>',' ',s))).strip()
def request(url):
 p=up.urlsplit(url)
 if p.scheme!='https' or p.username or p.password:raise ValueError('Only HTTPS sources supported')
 req=ur.Request(up.quote(url,safe=':/?=&%+;,@!$\'()*[]'),headers={'User-Agent':'OCDI-PCT-Sync/1.0','Cache-Control':'no-cache'})
 response=ur.urlopen(req,timeout=75,context=TLS)
 if up.urlsplit(response.url).scheme!='https':raise ValueError('Unsafe redirect')
 return response
def api(path,**params):
 params['ocdi_sync']=str(int(time.time()));url=API+path+('?' if params else '')+up.urlencode(params)
 last=None
 for attempt in range(3):
  try:
   with request(url) as r:return json.load(r),dict(r.headers)
  except Exception as e:last=e;time.sleep(attempt+1)
 raise last
def get_many(**params):
 result=[];page=1
 while True:
  batch,headers=api('posts',per_page=100,page=page,**params);result.extend(batch)
  total=int(next((v for k,v in headers.items() if k.lower()=='x-wp-totalpages'),'1'))
  if page>=total:break
  page+=1
  if page>1000:raise ValueError('Unexpected source pagination')
 return result
class Media(HTMLParser):
 def __init__(self,source):super().__init__(convert_charrefs=True);self.source=source;self.videos=[];self.embeds=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);s=a.get('src') or (a.get('href') if tag=='a' else '') or ''
  s=up.urljoin(self.source,s);p=up.urlsplit(s)
  if p.scheme not in ('http','https'):return
  if re.search(r'\.(mp4|webm|mov|mkv|m4v)$',p.path,re.I):self.videos.append(s)
  if tag=='iframe':
   if p.hostname in ('www.youtube.com','youtube.com','www.youtube-nocookie.com','player.vimeo.com','www.facebook.com','www.dailymotion.com','geo.dailymotion.com'):self.embeds.append(s)
def download(url,dest,kind):
 if dest.exists() and dest.stat().st_size>0:return
 dest.parent.mkdir(parents=True,exist_ok=True)
 temp=dest.with_name(dest.name+'.part');size=0
 try:
  with request(url) as r,temp.open('wb') as out:
   typ=r.headers.get('Content-Type','').lower();length=int(r.headers.get('Content-Length','0'))
   if kind=='image' and not typ.startswith('image/'):raise ValueError('Source is not an image')
   if kind=='pdf' and 'pdf' not in typ and 'octet-stream' not in typ:raise ValueError('Source is not a PDF')
   if kind=='video' and ('text/' in typ or 'html' in typ):raise ValueError('Source is not a video')
   if length>600*1024*1024:raise ValueError('Media exceeds 600MB limit')
   while True:
    data=r.read(1024*1024)
    if not data:break
    size+=len(data)
    if size>600*1024*1024:raise ValueError('Media exceeds 600MB limit')
    out.write(data)
  if size==0 or (length and size!=length):raise ValueError('Incomplete source download')
  os.replace(temp,dest)
 finally:
  temp.unlink(missing_ok=True)
def probe(path):
 r=subprocess.run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)],capture_output=True,text=True,timeout=90,check=True)
 data=json.loads(r.stdout)
 if not any(s.get('codec_type')=='video' for s in data['streams']):raise ValueError('No video stream')
 if float(data.get('format',{}).get('duration','0'))<=0:raise ValueError('Invalid video duration')
 return data
def local_video(url):
 if up.urlsplit(url).hostname not in ('pct.com.mm','www.pct.com.mm'):raise ValueError('Unapproved video host')
 key=hashlib.sha256(url.encode()).hexdigest()[:24];dest=ASSETS/('pct-sync-'+key+'.mp4')
 if dest.exists():probe(dest);return '/assets/'+dest.name
 raw=STATE/'media'/('source-'+key+Path(up.urlsplit(url).path).suffix.lower());download(url,raw,'video')
 try:info=probe(raw)
 except Exception:raw.unlink(missing_ok=True);raise
 video=next(s for s in info['streams'] if s['codec_type']=='video');audio=next((s for s in info['streams'] if s['codec_type']=='audio'),{})
 temp=dest.with_name(dest.stem+'.tmp.mp4')
 args=['ffmpeg','-nostdin','-y','-v','error','-threads','1','-i',str(raw),'-map','0:v:0','-map','0:a:0?']
 args+=['-c:v','copy'] if video['codec_name']=='h264' else ['-c:v','libx264','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-threads','1']
 args+=['-c:a','copy'] if audio.get('codec_name')=='aac' else ['-c:a','aac','-b:a','128k']
 args+=['-movflags','+faststart',str(temp)]
 try:
  subprocess.run(args,capture_output=True,timeout=1800,check=True);probe(temp);os.replace(temp,dest);raw.unlink(missing_ok=True)
 finally:temp.unlink(missing_ok=True)
 return '/assets/'+dest.name
def utility():
 folder=BASE/'releases/complete';sys.path.insert(0,str(folder));spec=importlib.util.spec_from_file_location('pct_import_utility',folder/'import-full.py');module=importlib.util.module_from_spec(spec)
 source=(folder/'import-full.py').read_text().replace('/app/',str(BASE)+'/')
 exec(compile(source,str(folder/'import-full.py'),'exec'),module.__dict__)
 module.ASSET_MAP=load(ROOT/'_asset-map.json',{});return module
class Publisher:
 def __init__(self,root=ROOT):
  self.root=root;self.catalog=load(root/'catalog.json',{});self.sources=load(root/'_import-sources.json',{});self.ids={str(p['id']) for p in self.catalog['posts']+self.catalog.get('pages',[])};self.paths={canonical(s) for i,s in self.sources.items() if str(i) in self.ids};self.added=[]
 def exists(self,item):return str(item['id']) in self.ids or canonical(item['link']) in self.paths
 def accept(self,item,post,body):
  if self.exists(item):return False
  ident=str(item['id']);f=self.root/'content'/post['contentFile'];f.parent.mkdir(parents=True,exist_ok=True);temp=f.with_suffix('.tmp');temp.write_text(body);os.replace(temp,f)
  self.catalog['posts'].append(post);self.sources[ident]=item['link'];self.ids.add(ident);self.paths.add(canonical(item['link']));self.added.append(ident);return True
 def rebuild(self,categories):
  c=self.catalog;posts=c['posts'];posts.sort(key=lambda p:p.get('dateISO',''),reverse=True);settings=c['settings'];settings['categories']=list(categories.values())
  for cat in categories.values():cat['localCount']=sum(cat['id'] in p.get('categoryIds',[]) for p in posts)
  settings['categories'].sort(key=lambda x:x['title'])
  for p in posts:
   if p['id'] in self.added:p['categories']=[categories[i] for i in p['categoryIds'] if i in categories]
  settings['homeIds']=[p['id'] for p in posts[:9]]
  months=sorted({p['date'][:7] for p in posts if re.match(r'^\d{4}-\d{2}',p.get('date',''))},reverse=True)
  settings['archives']=[{'title':calendar.month_name[int(m[5:7])]+' '+m[:4],'url':'/archive/'+m[:4]+'/'+m[5:7]+'/','month':m} for m in months]
  for w in settings.get('widgets',[]):
   if 'posts_tabs' in w.get('id','') or 'featured_posts' in w.get('id','') or 'grid_posts' in w.get('id',''):w['postIds']=[p['id'] for p in posts[:8]]
  settings['importedAt']=now();stats=c['statistics'];stats.update(posts=len(posts),pages=len(c.get('pages',[])),categories=len(categories),archives=len(months),videoPosts=sum(bool(p.get('hasVideo')) for p in posts),fullTextArticles=sum(bool(p.get('hasFullText')) for p in posts))
 def commit(self):
  if not self.added:return
  backup=STATE/'backups'/dt.datetime.now().strftime('%Y%m%d-%H%M%S');backup.mkdir(parents=True,exist_ok=True)
  for name in ['catalog.json','_import-sources.json','_asset-map.json']:shutil.copy2(self.root/name,backup/name)
  # Source map first is crash safe: exists() only counts mappings with catalog rows.
  atomic(self.root/'_import-sources.json',self.sources);atomic(self.root/'catalog.json',self.catalog)
def build(item,pub,owner,categories):
 ident=str(item['id']);raw=item.get('content',{}).get('rendered','');media=Media(item['link']);media.feed(raw)
 post_ids={p['id'] for p in pub.catalog['posts']}
 links={owner.canonical(s):('/news/' if i in post_ids else '/pages/')+i+'/' for i,s in pub.sources.items()}
 links[owner.canonical(item['link'])]='/news/'+ident+'/'
 for i in pub.ids:links['id:'+i]='/news/'+i+'/'
 body=owner.RichText(links,item['link']).finish(raw)
 # Featured images are resolved through WordPress attachment IDs.
 image=''
 if item.get('featured_media'):
  attachment,_=api('media/'+str(item['featured_media']));image=owner.asset(attachment['source_url'],'image')
 names=set(re.findall(r'/assets/([^\s"\'<>?,]+)',body))
 if image:names.add(image.split('/')[-1])
 for name in names:
  if '/' in name or name not in owner.ASSET_MAP:raise ValueError('Unresolved local media '+name)
  entry=owner.ASSET_MAP[name];download(entry['url'],ASSETS/name,entry.get('kind','image'))
 videos=[{'kind':'file','src':local_video(url),'type':'video/mp4','available':True} for url in dict.fromkeys(media.videos)]
 videos.extend({'kind':'iframe','src':url,'available':True} for url in dict.fromkeys(media.embeds))
 if not image:
  imgs=re.findall(r'<img[^>]+src="([^"]+)"',body);image=imgs[0] if imgs else ''
 text=plain(body);title=plain(item['title']['rendered'])
 if not title:raise ValueError('Empty source title')
 if not text and not names and not videos:raise ValueError('Source body is empty; waiting for content')
 body+='<p class="source-credit">မူရင်း — <a href="'+html.escape(item['link'],quote=True)+'" target="_blank" rel="noopener noreferrer">PCT</a></p>'
 ids=[str(i) for i in item.get('categories',[])];allids=list(ids)
 for i in ids:
  parent=categories.get(i,{}).get('parent','');seen=set()
  while parent and parent not in seen:
   seen.add(parent)
   if parent not in allids:allids.append(parent)
   parent=categories.get(parent,{}).get('parent','')
 post={'id':ident,'path':'/news/'+ident+'/','title':title,'dateISO':item['date'],'date':item['date'][:10],'author':'စွမ်းအားရှင်','categoryIds':allids,'categories':[],'image':image,'summary':plain(item.get('excerpt',{}).get('rendered',''))[:260] or text[:260],'hasFullText':bool(text),'hasVideo':bool(videos),'videoMedia':videos,'contentFile':ident+'.html','kind':'news','videoSource':item['link'],'sourceId':ident,'sourceUrl':item['link'],'sourceModified':item.get('modified','')}
 return post,body
def restart():
 subprocess.run(['docker','restart',CONTAINER],capture_output=True,timeout=90,check=True)
 for n in range(20):
  try:
   with request(ORIGIN+'/api/site?sync='+str(int(time.time()))) as r:
    if r.status==200:return
  except Exception:time.sleep(1)
 raise RuntimeError('OCDI reload health check failed')
def run(full=False):
 with (STATE/'run.lock').open('w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return {'status':'already-running'}
  state=load(STATE/'state.json',{'pending':{}});pub=Publisher();start=now();failures=[];skipped=0
  # Recover a committed catalog if a prior run stopped before server reload.
  if (STATE/'reload-needed').exists():restart();(STATE/'reload-needed').unlink()
  latest,headers=api('posts',per_page=1,_fields='id,date,link,title')
  cutoff=(dt.datetime.now()-dt.timedelta(days=7)).strftime('%Y-%m-%dT00:00:00')
  candidates=get_many(after=cutoff,_fields='id,date,link')
  daily=full or time.time()-state.get('fullAuditEpoch',0)>86400
  if daily:
   candidates=get_many(_fields='id,date,link');state['fullAuditEpoch']=time.time()
  unique={str(p['id']):p for p in candidates};pending=state.setdefault('pending',{})
  for item in unique.values():
   if pub.exists(item):skipped+=1
   else:pending.setdefault(str(item['id']),{'link':item['link']})
  owner=None;categories={c['id']:c for c in pub.catalog['settings']['categories']}
  for ident,entry in list(pending.items())[:50]:
   if ident in pub.ids:pending.pop(ident,None);continue
   try:
    item,_=api('posts/'+ident)
    if pub.exists(item):pending.pop(ident,None);skipped+=1;continue
    if owner is None:
     owner=utility();cats,_=api('categories',per_page=100,hide_empty='false')
     for c in cats:categories[str(c['id'])]={'id':str(c['id']),'title':plain(c['name']),'parent':str(c['parent']) if c['parent'] else '','path':'/category/'+str(c['id'])+'/','sourceCount':c['count'],'localCount':0}
    post,body=build(item,pub,owner,categories)
    if pub.accept(item,post,body):pending.pop(ident,None)
   except Exception as e:
    entry.update(error=str(e)[:220],lastAttempt=now(),attempts=entry.get('attempts',0)+1);failures.append({'id':ident,'error':str(e)[:220]})
  if pub.added:
   pub.rebuild(categories);atomic(ROOT/'_asset-map.json',owner.ASSET_MAP);(STATE/'reload-needed').touch();pub.commit();restart();(STATE/'reload-needed').unlink()
  state.update(lastSuccess=now(),lastRun=start,latestSourceDate=latest[0]['date'] if latest else None);atomic(STATE/'state.json',state)
  report={'status':'ok' if not failures else 'partial','lastSuccess':state['lastSuccess'],'intervalMinutes':15,'source':'https://pct.com.mm/','latestSourceDate':state['latestSourceDate'],'sourceTotal':int(next((v for k,v in headers.items() if k.lower()=='x-wp-total'),'0')),'publishedIds':pub.added,'publishedCount':len(pub.added),'existingSkipped':skipped,'pendingCount':len(pending),'pending':[{ 'id':i,'error':p.get('error','queued')} for i,p in list(pending.items())[:20]],'catalogPosts':len(pub.catalog['posts']),'duplicateIds':len(pub.catalog['posts'])-len({p['id'] for p in pub.catalog['posts']}),'fullAudit':daily}
  atomic(STATE/'status.json',report);atomic(ROOT/'sync-status.json',report);print(json.dumps(report,ensure_ascii=False),flush=True);return report
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--full-audit',action='store_true');args=parser.parse_args()
 try:run(args.full_audit)
 except Exception as e:
  status=load(STATE/'status.json',{});status.update(status='error',lastAttempt=now(),error=str(e)[:300]);atomic(STATE/'status.json',status);atomic(ROOT/'sync-status.json',status);raise

