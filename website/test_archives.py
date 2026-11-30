import http.client,json,sys,threading
import server
service=server.Server(('127.0.0.1',18081),server.Handler)
threading.Thread(target=service.serve_forever,daemon=True).start()
def get(path,status=200):
    c=http.client.HTTPConnection('127.0.0.1',18081,timeout=15);c.request('GET',path);r=c.getresponse();raw=r.read();c.close();assert r.status==status,(path,r.status);return json.loads(raw)
try:
    count=0
    for category in server.CATEGORIES:
        posts=[p for p in server.POSTS if category in p['categoryIds']]
        if not posts:continue
        month=posts[0]['dateISO'][:7]
        d=get('/api/list?category='+category+'&month='+month)
        expected=[p for p in posts if p['dateISO'].startswith(month)]
        assert d['total']==len(expected)
        assert all(category in p['categoryIds'] and p['dateISO'].startswith(month) for p in d['posts'])
        assert server.CATEGORIES[category]['title'] in d['heading']
        count+=1
    for publication in ['','myawady','km','mal']:
        all_issues=[i for i in server.ISSUES.values() if not publication or i['publication']==publication]
        months=sorted({i['date'][:7] for i in all_issues})
        d=get('/api/newspapers?publication='+publication)
        assert {a['month'] for a in d['archives']}==set(months)
        for month in months:
            d=get('/api/newspapers?publication='+publication+'&month='+month)
            assert len(d['issues'])==sum(i['date'].startswith(month) for i in all_issues)
            assert all(i['date'].startswith(month) and (not publication or i['publication']==publication) for i in d['issues'])
        assert get('/api/newspapers?publication='+publication+'&month=1900-01')['issues']==[]
    get('/api/newspapers?publication=km&month=2026-99',400)
    print('PASS archive context: '+str(count)+' categories, all newspaper publications, month counts, empty months, invalid dates',flush=True)
finally:
    service.shutdown();service.server_close()
