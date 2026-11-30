import collections
import http.client
import json
from pathlib import Path
import re
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server

service = server.Server(('127.0.0.1', 18080), server.Handler)
threading.Thread(target=service.serve_forever, daemon=True).start()
checks = []
def request(path, method='GET', headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', 18080, timeout=30)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result
def data(path):
    status, headers, body = request(path)
    assert status == 200, (path, status)
    return json.loads(body)
def passed(name):
    checks.append(name)
    print('PASS', name, flush=True)

assert request('/')[0] == 200
site = data('/api/site')
assert site['statistics']['posts'] == len(server.POSTS) >= 19588
assert all((server.ROOT / 'content' / post['contentFile']).is_file() for post in server.POSTS + server.PAGES)
passed('all imported article files exist')
for category in server.CATEGORIES.values():
    listing = data('/api/list?category=' + category['id'])
    assert listing['total'] == category['localCount']
passed('all category counts and data')
last = data('/api/list?page=999999999')
assert last['page'] == last['pages'] and last['posts']
assert data('/api/list?page=-9')['page'] == 1
for path, status in [('/api/list?category=999999',404),('/api/list?month=2026-99',400),('/category/999999/',404),('/news/no-such-article/',404),('/newspapers/read/no-such-issue/',404),('/api/newspapers?publication=unknown',404)]:
    assert request(path)[0] == status, path
passed('invalid routes and pagination')
first = server.POSTS[0]
assert request('/?p=' + first['id'])[1]['Location'] == first['path']
assert request('/search?q=test')[1]['Location'] == '/search/?q=test'
legacy = next((path, target) for path,target in server.LEGACY_PATHS.items() if path and path != target.rstrip('/'))
status, headers, body = request(urllib.parse.quote(legacy[0], safe='/') + '/')
assert status == 308 and headers['Location'] == legacy[1]
passed('WordPress and historical article links stay on OCDI')

started = time.monotonic()
index = server.search_index()
frequency = collections.Counter(word for text in index.values() for word in set(re.findall(r'\b[a-z]{10,30}\b', text)))
proof = None
for post in server.POSTS:
    metadata = server.normalized(post['title'] + ' ' + post['summary'])
    for word in re.findall(r'\b[a-z]{10,30}\b', index[post['id']]):
        if frequency[word] == 1 and word not in metadata:
            result = data('/api/list?q=' + urllib.parse.quote(word))
            assert any(item['id'] == post['id'] for item in result['posts'])
            assert any(item.get('searchSnippet') for item in result['posts'])
            proof = {'word': word, 'post': post['path']}
            break
    if proof:
        break
assert proof, 'No body-only search demonstration found'
page = next(p for p in server.PAGES if p['id'] == '86875')
assert any(item['kind'] == 'pages' for item in data('/api/list?q=' + urllib.parse.quote(page['title']))['posts'])
passed('body-only search and page search')
search_seconds = round(time.monotonic() - started, 3)

assert len(server.ISSUES) >= 28
for issue in server.ISSUES.values():
    path = server.ASSETS / issue['pdf'].split('/')[-1]
    if not path.is_file():
        continue
    status, headers, body = request(issue['pdf'], headers={'Range':'bytes=0-4'})
    assert status == 206 and body == b'%PDF-' and issue['id'] in headers['Content-Disposition']
    status, headers, body = request(issue['pdf'], headers={'Range':'bytes=-7'})
    with path.open('rb') as stream:
        stream.seek(-7, 2)
        assert body == stream.read()
    assert status == 206
    assert request(issue['pdf'], headers={'Range':'bytes=-0'})[0] == 416
passed('cached newspaper PDFs and suffix range support; historical source availability verified during import')
missing = next(name for name in server.UNAVAILABLE_ASSETS if server.ASSET_MAP.get(name, {}).get('kind') == 'image' and not (server.ASSETS/name).exists())
started = time.monotonic()
status, headers, body = request('/assets/' + missing)
assert headers['Cache-Control'] == 'no-store' and time.monotonic() - started < 2
for kind in ['pdf', 'audio']:
    names = [name for name in server.UNAVAILABLE_ASSETS if server.ASSET_MAP.get(name, {}).get('kind') == kind and not (server.ASSETS/name).exists()]
    if not names:
        continue
    name = names[0]
    status, headers, body = request('/assets/' + name)
    assert status == 404 and headers['Content-Type'].startswith('text/html')
passed('known missing media returns promptly with readable status')
video = next(post for post in server.POSTS if any(m['src'] in server.UNAVAILABLE_VIDEOS for m in post.get('videoMedia', [])))
record = data('/api/article?id=' + video['id'])['post']
assert any(m['available'] is False for m in record['videoMedia'])
assert len(data('/api/article?id=86875')['post']['videoMedia']) == 19
passed('unavailable video flags and full Vlog list')
service.shutdown()
report = {'stage':'passed','checks':checks,'categories':len(server.CATEGORIES),'posts':len(server.POSTS),'pages':len(server.PAGES),'newspapers':len(server.ISSUES),'bodySearchProof':proof,'searchColdSeconds':search_seconds}
(server.ROOT / '_usability-tests.json').write_text(json.dumps(report))
(server.ASSETS / 'ocdi-usability-tests.json').write_text(json.dumps(report))
print('USABILITY CHECKS PASSED',json.dumps(report),flush=True)
