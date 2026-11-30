#!/usr/bin/env python3
"""Sync newspaper issues linked from PCT's newspaper menu."""
import argparse,datetime as dt,fcntl,hashlib,html,importlib.util,json,re,shutil,urllib.parse as up
from pathlib import Path
spec=importlib.util.spec_from_file_location('pct_sync',Path(__file__).with_name('sync.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def fetch(url):
 with m.request(url) as r:return r.read(8*1024*1024).decode('utf-8','replace')
def clean(s):return m.plain(s)
def moi(publication,name):
 url='https://www.moi.gov.mm/'+publication+'/';body=fetch(url);result=[]
 for row in body.split('<div class="news-container">')[1:]:
  title=re.search(r'class="a-title"[^>]*>\s*<a[^>]*>(.*?)</a>',row,re.S);pdf=re.search(r'href=["\x27]([^"\x27]*file-download[^"\x27]*)["\x27]',row);image=re.search(r'<img[^>]+src=["\x27]([^"\x27]+)',row)
  if not title or not pdf:continue
  date=None
  for fmt in ['%d %B %y','%d %b %y','%d %B %Y','%d %b %Y']:
   try:date=dt.datetime.strptime(clean(title.group(1)),fmt).strftime('%Y-%m-%d');break
   except ValueError:pass
  if date:result.append({'id':publication+'-'+date,'publication':publication,'publicationTitle':name,'title':name+' · '+date,'date':date,'publisherPage':url,'_pdf':up.urljoin(url,html.unescape(pdf.group(1))),'_image':up.urljoin(url,html.unescape(image.group(1))) if image else ''})
 return result
def myawady():
 root='https://myawady.net.mm';url=root+'/pdf-file-amiuacaarern/mwttiisttngcaa';body=fetch(url);result=[];seen=set()
 for href in re.findall(r'href=["\x27]([^"\x27]+)["\x27]',body):
  href=html.unescape(href);match=re.search(r'/(\d{1,2})-(\d{1,2})-(20\d{2})-[^/?#]*',href)
  if not match:continue
  day,month,year=map(int,match.groups());date=dt.date(year,month,day).isoformat();ident='myawady-'+date
  if ident in seen:continue
  seen.add(ident);result.append({'id':ident,'publication':'myawady','publicationTitle':'မြဝတီ','title':'မြဝတီ · '+date,'date':date,'publisherPage':up.urljoin(root,href)})
 return result
class IssueError(Exception):pass
def cache(issue,asset_map):
 if issue['publication']=='myawady':
  body=fetch(issue['publisherPage']);frames=re.findall(r'<iframe[^>]+src=["\x27]([^"\x27]+)',body,re.I);pdf=''
  for frame in frames:
   query=up.parse_qs(up.urlsplit(html.unescape(frame)).query);candidate=html.unescape(frame) if up.urlsplit(html.unescape(frame)).path.lower().endswith('.pdf') else query.get('file',[''])[0]
   if up.urlsplit(candidate).path.lower().endswith('.pdf'):pdf=candidate;break
  if not pdf:raise IssueError('No PDF on publisher page')
  images=re.findall(r'<img[^>]+src=["\x27]([^"\x27]+)',body,re.I);image=next((up.urljoin(issue['publisherPage'],html.unescape(s)) for s in images if 'page_01' in s or 'page-01' in s),'')
 else:pdf=issue['_pdf'];image=issue['_image']
 pdf_name='pct-paper-'+hashlib.sha256(pdf.encode()).hexdigest()[:24]+'.pdf';m.download(pdf,m.ASSETS/pdf_name,'pdf')
 with (m.ASSETS/pdf_name).open('rb') as f:
  if f.read(5)!=b'%PDF-':raise IssueError('Downloaded file is not a PDF')
 issue['pdf']='/assets/'+pdf_name;asset_map[pdf_name]={'url':pdf,'kind':'pdf'}
 issue['image']=''
 if image:
  ext=Path(up.urlsplit(image).path).suffix.lower();ext=ext if ext in ['.jpg','.jpeg','.png','.webp'] else '.jpg';name='pct-paper-'+hashlib.sha256(image.encode()).hexdigest()[:24]+ext;m.download(image,m.ASSETS/name,'image');issue['image']='/assets/'+name;asset_map[name]={'url':image,'kind':'image'}
 issue['path']='/newspapers/read/'+issue['id']+'/'
 return {k:v for k,v in issue.items() if not k.startswith('_')}
def run(dry=False):
 with (m.STATE/'run.lock').open('w') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:print('Publisher busy; next timer will retry');return
  catalog=m.load(m.ROOT/'catalog.json',{});issues=catalog.get('newspapers',[]);ids={i['id'] for i in issues};found=[];errors=[]
  for publication,name in [('myawady','မြဝတီ'),('km','ကြေးမုံ'),('mal','မြန်မာ့အလင်း')]:
   try:found.extend(myawady() if publication=='myawady' else moi(publication,name))
   except Exception as e:errors.append({'publication':publication,'error':str(e)[:180]})
  missing=[i for i in found if i['id'] not in ids]
  if dry:print(json.dumps({'discovered':len(found),'missing':missing,'errors':errors},ensure_ascii=False));return
  asset_map=m.load(m.ROOT/'_asset-map.json',{});added=[]
  for issue in missing[:20]:
   try:
    record=cache(issue,asset_map)
    if record['id'] not in ids:issues.append(record);ids.add(record['id']);added.append(record['id'])
   except Exception as e:errors.append({'id':issue['id'],'error':str(e)[:180]})
  if added:
   backup=m.STATE/'backups'/dt.datetime.now().strftime('%Y%m%d-%H%M%S-papers');backup.mkdir(parents=True)
   for name in ['catalog.json','_asset-map.json']:shutil.copy2(m.ROOT/name,backup/name)
   issues.sort(key=lambda i:(i['date'],i['publication']),reverse=True);catalog['newspapers']=issues;catalog['statistics']['newspaperIssues']=len(issues);catalog['settings']['importedAt']=m.now();m.atomic(m.ROOT/'_asset-map.json',asset_map);(m.STATE/'reload-needed').touch();m.atomic(m.ROOT/'catalog.json',catalog);m.restart();(m.STATE/'reload-needed').unlink()
  status=m.load(m.STATE/'status.json',{});status.update(status='partial' if errors or status.get('pendingCount',0) else 'ok',newspaperLastRun=m.now(),newspaperPublishedIds=added,newspaperErrors=errors,newspaperTotal=len(issues),newspaperLatestDates={p:max((i['date'] for i in issues if i['publication']==p),default='') for p in ['myawady','km','mal']});m.atomic(m.STATE/'status.json',status);m.atomic(m.ROOT/'sync-status.json',status);print(json.dumps(status,ensure_ascii=False),flush=True)
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--dry-run',action='store_true');args=parser.parse_args();run(args.dry_run)

