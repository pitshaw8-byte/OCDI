import http.client,json,pathlib,re,threading,urllib.parse
import server,media_visibility
counts={'posts':0,'hiddenImageReferences':0,'hiddenVideoReferences':0,'cleanBodies':0}
for original in server.POSTS+server.PAGES:
 public=server.public_post(original);counts['posts']+=1
 assert not media_visibility.unavailable(public['image'],server.UNAVAILABLE_ASSETS,server.ASSETS)
 assert public['hasVideo']==bool(public['videoMedia'])
 assert all(m['src'] not in server.UNAVAILABLE_VIDEOS and (((m['kind']=='file' or m.get('available') is True) or m.get('available') is True) or m.get('available') is True) for m in public['videoMedia'])
 counts['hiddenImageReferences']+=bool(original.get('image')) and not bool(public['image'])
 counts['hiddenVideoReferences']+=len(original.get('videoMedia',[]))-len(public['videoMedia'])
 body=(server.ROOT/'content'/original['contentFile']).read_text();clean=media_visibility.clean_media_html(body,server.UNAVAILABLE_ASSETS,server.UNAVAILABLE_VIDEOS,server.ASSETS)
 for name in re.findall(r'/assets/([A-Za-z0-9_.-]+)',clean):assert name not in server.UNAVAILABLE_ASSETS or (server.ASSETS/name).is_file(),(original['id'],name)
 counts['cleanBodies']+=1
service=server.Server(('127.0.0.1',18087),server.Handler);threading.Thread(target=service.serve_forever,daemon=True).start()
def request(path,method='GET',headers=None):
 c=http.client.HTTPConnection('127.0.0.1',18087,timeout=15);c.request(method,path,headers=headers or {});r=c.getresponse();result=(r.status,dict(r.getheaders()),r.read());c.close();return result
try:
 for kind in ('image','pdf','audio'):
  name=next(n for n in server.UNAVAILABLE_ASSETS if server.ASSET_MAP[n]['kind']==kind and not (server.ASSETS/n).is_file())
  assert request('/assets/'+name,'HEAD')[0]==204
  status,headers,body=request('/assets/'+name,headers={'Sec-Fetch-Mode':'navigate'});assert status==302 and headers['Location'] in ('/categories/','/newspapers/')
 for ident in ('27455','27596','446','72555','28303'):
  status,headers,body=request('/api/article?id='+ident);assert status==200;record=json.loads(body)['post'];assert record['unavailableMedia']==[]
 restored=json.loads(request('/api/article?id=28303')[2])['post'];assert 'news-dd51cc1dd1bf83f2cee7.pdf' in restored['bodyHTML']
 badvideo=json.loads(request('/api/article?id=72555')[2])['post'];assert not badvideo['hasVideo'] and not badvideo['videoMedia']
 cached=next(i for i in server.ISSUES.values() if (server.ASSETS/i['pdf'].rsplit('/',1)[-1]).is_file());assert request(cached['pdf'],'HEAD')[0]==200;assert request(cached['pdf'],headers={'Range':'bytes=0-4'})[2]==b'%PDF-'
 assert len(server.ISSUES)==3486 and len(server.SETTINGS['archives'])==52
 print(json.dumps({'passed':True,**counts,'legacyMediaRedirects':True,'missingMediaHead204':True,'workingPDFRetained':True,'newspapers':len(server.ISSUES),'archives':52}))
finally:service.shutdown();service.server_close()
