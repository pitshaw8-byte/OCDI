import importlib.util,json,tempfile
from pathlib import Path
spec=importlib.util.spec_from_file_location('sync','/opt/ocdi-pct-sync/sync.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory(prefix='ocdi-sync-test-') as tmp:
 r=Path(tmp);m.atomic(r/'catalog.json',{'posts':[],'pages':[],'settings':{'categories':[],'widgets':[]},'statistics':{}});m.atomic(r/'_import-sources.json',{});m.atomic(r/'_asset-map.json',{})
 pub=m.Publisher(r);item={'id':123456789,'link':'https://pct.com.mm/2026/11/29/%E1%80%80/'}
 post={'id':'123456789','contentFile':'123456789.html','dateISO':'2026-11-29T09:00:00','date':'2026-11-29','categoryIds':[]}
 assert pub.accept(item,post,'<p>fixture only</p>')
 assert not pub.accept(item,post,'duplicate')
 assert pub.exists({'id':987654321,'link':'https://pct.com.mm/2026/11/29/က/'})
 pub.rebuild({});pub.commit();again=m.Publisher(r);assert again.exists(item);assert len(again.catalog['posts'])==1
 assert (r/'content/123456789.html').read_text()=='<p>fixture only</p>'
 assert again.catalog['settings']['homeIds']==['123456789']
 assert again.catalog['settings']['archives'][0]['month']=='2026-11'
 print('PASS duplicate ID, canonical Unicode URL, durable restart, home/archive index, no duplicate body')
owner=m.utility();live=m.Publisher();item,_=m.api('posts/98180');cats={c['id']:c for c in live.catalog['settings']['categories']};post,body=m.build(item,live,owner,cats)
assert post['title'] and 'PCT' in body and post['image'].startswith('/assets/')
assert (m.ASSETS/post['image'].split('/')[-1]).stat().st_size>0
print('PASS real source text and image staging',len(body),'bytes',post['image'])
