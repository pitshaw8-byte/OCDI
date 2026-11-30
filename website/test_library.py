import http.client,json,threading
import server
service=server.Server(('127.0.0.1',18082),server.Handler)
threading.Thread(target=service.serve_forever,daemon=True).start()
def get(path):
    c=http.client.HTTPConnection('127.0.0.1',18082,timeout=60);c.request('GET',path);r=c.getresponse();raw=r.read();c.close();assert r.status==200,(path,r.status);return json.loads(raw)
try:
    report=json.loads((server.ROOT/'_history-import.json').read_text())
    counts={}
    for publication in ['myawady','km','mal']:
        papers=get('/api/newspapers?publication='+publication+'&per_page=24')
        assert papers['total']>=8
        ids=set()
        for page in range(1,papers['pages']+1):
            data=get('/api/newspapers?publication='+publication+'&per_page=24&page='+str(page))
            assert all(i['publication']==publication for i in data['issues'])
            assert not ids.intersection(i['id'] for i in data['issues'])
            ids.update(i['id'] for i in data['issues'])
        assert len(ids)==papers['total']
        counts[publication]=papers['total']
        for month in report['months']:
            data=get('/api/newspapers?publication='+publication+'&month='+month+'&per_page=24')
            assert all(i['date'].startswith(month) and i['publication']==publication for i in data['issues'])
            expected=sum(i['publication']==publication and i['date'].startswith(month) for i in server.ISSUES.values())
            assert data['total']==expected
    for ident,issue in server.ISSUES.items():
        assert issue['pdf'].split('/')[-1] in server.ASSET_MAP
    for ident in report['cachedSamples']:
        issue=server.ISSUES[ident]
        file=server.ASSETS/issue['pdf'].split('/')[-1]
        with file.open('rb') as f:assert f.read(5)==b'%PDF-'
        assert file.stat().st_size>100000
        assert get('/api/newspaper?id='+ident)['issue']['id']==ident
    print(json.dumps({'passed':True,'totalIssues':len(server.ISSUES),'publications':counts,'months':len(report['months']),'cachedHistoricalSamples':report['cachedSamples'],'allMetadataValid':True}),flush=True)
finally:service.shutdown();service.server_close()
