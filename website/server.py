import push_service
import social_service
import media_visibility
import shutil
import datetime, collections
import chat_service
import uuid
import http.server
import json
import html
import mimetypes
from pathlib import Path
import re
import ssl
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
TLS = ssl.create_default_context()
if (ROOT / 'rapidssl-intermediate.pem').exists():
    TLS.load_verify_locations(cafile=str(ROOT / 'rapidssl-intermediate.pem'))
ASSETS = Path('/app/assets')
CATALOG = json.loads((ROOT / 'catalog.json').read_text())
SETTINGS = CATALOG['settings']
POSTS = CATALOG['posts']
PAGES = CATALOG.get('pages', [])
BY_ID = {p['id']: p for p in POSTS + PAGES}
CATEGORIES = {c['id']: c for c in SETTINGS['categories']}
ALIASES = CATALOG.get('aliases', {})
ISSUES = {i['id']: i for i in CATALOG.get('newspapers', [])}
ASSET_MAP = json.loads((ROOT / '_asset-map.json').read_text())
def read_report(name, fallback):
    try:
        return json.loads((ROOT / name).read_text())
    except (OSError, ValueError):
        return fallback

UNAVAILABLE_ASSETS = {item['name'] for item in read_report('_asset-audit.json', {}).get('unavailable', [])}
UNAVAILABLE_VIDEOS = {item['url'] for item in read_report('_video-file-audit.json', {}).get('unavailable', [])}
LEGACY_PATHS = {}
for ident, source in read_report('_import-sources.json', {}).items():
    if ident in BY_ID:
        LEGACY_PATHS[urllib.parse.unquote(urllib.parse.urlsplit(source).path).rstrip('/')] = BY_ID[ident]['path']
PDF_NAMES = {issue['pdf'].split('/')[-1]: 'SwanArShin-' + issue['id'] + '.pdf' for issue in ISSUES.values()}
SEARCH_TEXT = None
SEARCH_LOCK = threading.Lock()

def normalized(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value).casefold()).strip()

def search_index():
    global SEARCH_TEXT
    if SEARCH_TEXT is None:
        with SEARCH_LOCK:
            if SEARCH_TEXT is None:
                fingerprint = [(ROOT / 'catalog.json').stat().st_mtime_ns, (ROOT / 'content').stat().st_mtime_ns, len(BY_ID), 1]
                cached = read_report('_search-index.json', {})
                if cached.get('fingerprint') == fingerprint:
                    SEARCH_TEXT = cached['text']
                    return SEARCH_TEXT
                result = {}
                for post in POSTS + PAGES:
                    file = ROOT / 'content' / post['contentFile']
                    body = file.read_text() if file.is_file() else ''
                    plain = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', body))).strip()
                    result[post['id']] = normalized(post['title'] + ' ' + post['summary'] + ' ' + plain)
                SEARCH_TEXT = result
                temporary = ROOT / ('_search-index.' + uuid.uuid4().hex + '.tmp')
                temporary.write_text(json.dumps({'fingerprint': fingerprint, 'text': result}, ensure_ascii=False, separators=(',', ':')))
                temporary.replace(ROOT / '_search-index.json')
    return SEARCH_TEXT

def public_post(post):
    return media_visibility.public_post(post, UNAVAILABLE_ASSETS, UNAVAILABLE_VIDEOS, ASSETS)
ASSET_HOSTS = {'pct.com.mm', 'www.pct.com.mm', 'myawady.net.mm', 'www.myawady.net.mm', 'moi.gov.mm', 'www.moi.gov.mm', 'i.ytimg.com'}
if (ROOT / '_asset-hosts.json').exists():
    ASSET_HOSTS.update(json.loads((ROOT / '_asset-hosts.json').read_text()))
MEDIA_HOSTS = {'pct.com.mm', 'www.pct.com.mm'}
FRAME_HOSTS = {'www.youtube.com', 'www.youtube-nocookie.com', 'player.vimeo.com', 'www.facebook.com', 'www.dailymotion.com', 'geo.dailymotion.com'}
media_origins, frame_origins = set(), set()
for post in POSTS + PAGES:
    for media in post.get('videoMedia', []):
        parsed = urllib.parse.urlsplit(media.get('src', ''))
        if parsed.scheme == 'https' and parsed.hostname in MEDIA_HOSTS and media['kind'] == 'file':
            media_origins.add('https://' + parsed.hostname)
        elif parsed.scheme == 'https' and parsed.hostname in FRAME_HOSTS and media['kind'] == 'iframe':
            frame_origins.add('https://' + parsed.hostname)
frame_origins.update({'https://drive.google.com', 'https://www.scribd.com', 'https://p.liveonlineradio.net'})
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; media-src 'self' " + ' '.join(sorted(media_origins)) + "; frame-src 'self' " + ' '.join(sorted(frame_origins)) + "; object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
FETCH_LIMIT = threading.BoundedSemaphore(6)
ASSET_LOCK = threading.Lock()
ASSET_FAILURES = {}
FILE_LOCKS = {}

def remote_asset_bytes(entry):
    parsed = urllib.parse.urlsplit(entry['url'])
    candidates = [entry['url']]
    if entry['kind'] == 'image':
        original = re.sub(r'-[0-9]+x[0-9]+(?=\.(?:jpe?g|png|webp|gif)$)', '', parsed.path, flags=re.I)
        if original != parsed.path:
            host = 'pct.com.mm' if parsed.hostname in ['pct.com.mm', 'www.pct.com.mm'] else parsed.netloc
            candidates.append(urllib.parse.urlunsplit(('https', host, original, parsed.query, '')))
    candidates.extend(u for u in entry.get('alternatives', []) if urllib.parse.urlsplit(u).scheme == 'https' and urllib.parse.urlsplit(u).hostname in ASSET_HOSTS)
    for candidate in dict.fromkeys(candidates):
        encoded = urllib.parse.quote(candidate, safe=':/?&=%#@+;,~!$()*[]')
        request = urllib.request.Request(encoded, headers={'User-Agent': 'OCDI-AssetCache/3.1'})
        try:
            with urllib.request.urlopen(request, timeout=45 if entry['kind']=='pdf' else 15, context=TLS) as response:
                assert urllib.parse.urlsplit(response.url).hostname in ASSET_HOSTS
                maximum = 256 * 1024 * 1024 if entry['kind'] == 'pdf' else 60 * 1024 * 1024 if entry['kind'] == 'audio' else 12 * 1024 * 1024
                content = response.read(maximum + 1)
                assert len(content) <= maximum
                mime = response.headers.get('Content-Type', '')
                assert (entry['kind'] == 'pdf' and content.startswith(b'%PDF-')) or (entry['kind'] == 'image' and mime.startswith('image/')) or (entry['kind'] == 'audio' and ('audio/' in mime or 'octet-stream' in mime))
                return content
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
    raise FileNotFoundError('Source asset is unavailable')

def image_key(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.hostname not in ['pct.com.mm', 'www.pct.com.mm']:
        return ''
    return re.sub(r'-[0-9]+x[0-9]+(?=\.(?:jpe?g|png|webp|gif)$)', '', urllib.parse.unquote(parsed.path), flags=re.I)

IMAGE_GROUPS = {}
for asset_name, asset_entry in ASSET_MAP.items():
    if asset_entry['kind'] == 'image':
        group = image_key(asset_entry['url'])
        if group:
            IMAGE_GROUPS.setdefault(group, []).append(asset_name)

def ensure_asset(name):
    path = ASSETS / name
    if path.is_file():
        return path
    entry = ASSET_MAP.get(name)
    if entry and shutil.disk_usage(ASSETS).free < 3*1024**3:
        return None
    if not entry or name in UNAVAILABLE_ASSETS or time.time() - ASSET_FAILURES.get(name, 0) < (60 if entry['kind']=='pdf' else 900):
        return None
    with ASSET_LOCK:
        lock = FILE_LOCKS.setdefault(name, threading.Lock())
    with lock:
        if path.is_file():
            return path
        if entry['kind'] == 'image':
            alternatives = [ASSETS / n for n in IMAGE_GROUPS.get(image_key(entry['url']), []) if n != name and (ASSETS / n).is_file()]
            if alternatives:
                best = max(alternatives, key=lambda file: file.stat().st_size)
                temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
                temporary.write_bytes(best.read_bytes())
                temporary.replace(path)
                return path
        parsed = urllib.parse.urlsplit(entry['url'])
        if parsed.scheme != 'https' or parsed.hostname not in ASSET_HOSTS:
            return None
        try:
            with FETCH_LIMIT:
                content = remote_asset_bytes(entry)
                temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
                temporary.write_bytes(content)
                temporary.replace(path)
                return path
        except Exception:
            ASSET_FAILURES[name] = time.time()
            return None

def listing(category='', month='', query='', page=1):
    items = POSTS + PAGES if query else POSTS
    heading = 'နောက်ဆုံးသတင်းများ'
    if category:
        items = [p for p in items if category in p['categoryIds']]
        heading = CATEGORIES.get(category, {}).get('title', 'သတင်းကဏ္ဍ')
    if month:
        items = [p for p in items if p['dateISO'].startswith(month)]
        heading = (heading + ' · ' if category else '') + month + ' မော်ကွန်းသတင်းများ'
    if query:
        needle = normalized(query[:150])
        index = search_index()
        items = [p for p in items if needle in index[p['id']] or any(needle in normalized(c['title']) for c in p['categories'])]
        items.sort(key=lambda p: (needle == normalized(p['title']), needle in normalized(p['title']), p['dateISO']), reverse=True)
        heading = '“' + query[:150] + '” ရှာဖွေမှုရလဒ်များ'
    pages = max(1, (len(items) + 8) // 9)
    page = max(1, min(page, pages))
    selected = [public_post(p) for p in items[(page - 1) * 9:page * 9]]
    if query:
        for post in selected:
            text = search_index()[post['id']]
            at = text.find(normalized(query[:150]))
            if at >= 0:
                post['searchSnippet'] = ('…' if at > 40 else '') + text[max(0, at - 40):at + 160] + '…'
    return {'heading': heading, 'posts': selected, 'total': len(items), 'page': page, 'pages': pages}

class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'OCDI'
    sys_version = ''

    def common_headers(self, mime, length, cache='no-cache'):
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        self.send_header('Content-Security-Policy', "frame-ancestors 'self'" if mime.startswith('application/pdf') else CSP)

    def respond(self, status, mime, body, head=False):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.common_headers(mime, len(body))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def json(self, data, status=200, head=False):
        self.respond(status, 'application/json; charset=utf-8', json.dumps(data, ensure_ascii=False, separators=(',', ':')), head)

    def redirect(self, location):
        self.send_response(308)
        self.send_header('Location', location)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def not_found(self, head=False, message='ဤစာမျက်နှာကို စွမ်းအားရှင် တွင် မတွေ့ပါ။'):
        body = '<!doctype html><html lang="my"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>စာမျက်နှာ မတွေ့ပါ | စွမ်းအားရှင်</title><link rel="stylesheet" href="/style.css"><main class="wrap error-reader"><h1>စာမျက်နှာ မတွေ့ပါ</h1><p>' + html.escape(message) + '</p><p><a href="/">ပင်မစာမျက်နှာ</a> · <a href="/categories/">သတင်းကဏ္ဍများ</a> · <a href="/search/">ရှာဖွေရန်</a></p></main></html>'
        self.respond(404, 'text/html; charset=utf-8', body, head)

    def file(self, path, head=False, cache='no-cache'):
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        requested_range = self.headers.get('Range', '')
        match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested_range)
        if requested_range:
            if match and match.group(1):
                start = int(match.group(1))
                end = min(int(match.group(2)) if match.group(2) else size - 1, size - 1)
            elif match and match.group(2) and int(match.group(2)) > 0:
                start = max(0, size - int(match.group(2)))
            else:
                start = size
            if start > end or start >= size:
                self.send_response(416)
                self.send_header('Content-Range', 'bytes */' + str(size))
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            status = 206
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if mime.startswith('text/') or mime == 'application/javascript':
            mime += '; charset=utf-8'
        self.send_response(status)
        self.common_headers(mime, end - start + 1, cache)
        self.send_header('Accept-Ranges', 'bytes')
        if status == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        if mime == 'application/pdf':
            self.send_header('Content-Disposition', 'inline; filename="' + PDF_NAMES.get(path.name, 'SwanArShin-document.pdf') + '"')
        self.end_headers()
        if not head:
            with path.open('rb') as stream:
                stream.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

    def serve(self, head=False):
        if push_service.handle(self, "GET", head):
            return
        if social_service.handle(self, "GET", head):
            return
        if chat_service.handle(self, "GET", head):
            return
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        params = urllib.parse.parse_qs(parsed.query)
        get = lambda key, default='': params.get(key, [default])[0]
        if path == '/' and any(key in params for key in ['p', 'page_id', 'cat', 's', 'm']):
            ident = get('p') or get('page_id')
            if ident:
                post = BY_ID.get(ALIASES.get(ident, ident))
                if not post:
                    self.not_found(head)
                else:
                    self.redirect(post['path'])
                return
            if get('cat') in CATEGORIES:
                self.redirect(CATEGORIES[get('cat')]['path'])
                return
            if 's' in params:
                self.redirect('/search/?' + urllib.parse.urlencode({'q': get('s')}))
                return
            if re.fullmatch(r'\d{6}', get('m')):
                self.redirect('/archive/' + get('m')[:4] + '/' + get('m')[4:] + '/')
                return
            self.not_found(head)
            return
        if path not in ['/', '/index.html'] and not path.startswith(('/api/', '/assets/')):
            legacy = LEGACY_PATHS.get(path.rstrip('/'))
            if legacy and path != legacy:
                self.redirect(legacy)
                return
            if path.rstrip('/') in ['/categories', '/information', '/search', '/newspapers'] and not path.endswith('/'):
                self.redirect(path + '/' + ('?' + parsed.query if parsed.query else ''))
                return
        if path == '/healthz':
            self.json({'status': 'ok', 'site': 'ocdi', 'storage': 'local', 'posts': len(POSTS), 'pages': len(PAGES), 'newspapers': len(ISSUES)}, head=head)
            return
        if path == '/api/site':
            widgets = [{**w, 'posts': [public_post(BY_ID[i]) for i in w['postIds'] if i in BY_ID]} for w in SETTINGS['widgets']]
            self.json({**SETTINGS, 'home': [public_post(BY_ID[i]) for i in SETTINGS['homeIds'] if i in BY_ID], 'widgets': widgets, 'statistics': CATALOG['statistics']}, head=head)
            return
        if path == '/api/list':
            if get('category') and get('category') not in CATEGORIES:
                self.json({'message': 'ဤသတင်းကဏ္ဍကို မတွေ့ပါ။'}, 404, head)
                return
            if get('month') and not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', get('month')):
                self.json({'message': 'လနှင့် နှစ်ကို ပြန်ရွေးပါ။'}, 400, head)
                return
            try:
                page = int(get('page', '1'))
            except ValueError:
                page = 1
            self.json(listing(get('category'), get('month'), get('q'), page), head=head)
            return
        if path == '/api/article':
            ident = ALIASES.get(get('id'), get('id'))
            post = BY_ID.get(ident)
            if not post:
                self.json({'error': 'not_found', 'message': 'ဤအကြောင်းအရာကို စွမ်းအားရှင် တွင် မတွေ့ပါ။'}, 404, head)
                return
            content = ROOT / 'content' / post['contentFile']
            full = content.read_text() if content.is_file() else ''
            full = media_visibility.clean_media_html(full, UNAVAILABLE_ASSETS, UNAVAILABLE_VIDEOS, ASSETS)
            full = re.sub(r'https://(?:tawk.to/chat|embed.tawk.to)/[^\s\"<>]+', '/chat/', full)
            related = [p for p in POSTS if p['id'] != post['id'] and set(p['categoryIds']) & set(post['categoryIds'])][:6]
            unavailable = sorted({name for name in re.findall(r'/assets/([A-Za-z0-9_.-]+)', full) if name in UNAVAILABLE_ASSETS and not (ASSETS / name).is_file()})
            self.json({'post': {**public_post(post), 'bodyHTML': full, 'unavailableMedia': [{'path': '/assets/' + name, 'kind': ASSET_MAP.get(name, {}).get('kind', 'image')} for name in unavailable]}, 'related': [public_post(p) for p in related]}, head=head)
            return
        if path == '/api/newspapers':
            publication = get('publication')
            if publication and publication not in ['myawady', 'km', 'mal']:
                self.json({'message': 'ဤသတင်းစာကို မတွေ့ပါ။'}, 404, head)
                return
            selected_month = get('month')
            if selected_month and not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', selected_month):
                self.json({'message': 'လနှင့် နှစ်ကို ပြန်ရွေးပါ။'}, 400, head)
                return
            all_items = [issue for issue in ISSUES.values() if not publication or issue['publication'] == publication]
            months = collections.Counter(issue['date'][:7] for issue in all_items)
            archives = [{'month': month, 'title': datetime.datetime.strptime(month, '%Y-%m').strftime('%B %Y'), 'url': '/archive/' + month.replace('-', '/') + '/', 'count': count} for month,count in sorted(months.items(),reverse=True)]
            items = [issue for issue in all_items if not selected_month or issue['date'].startswith(selected_month)]
            total = len(items)
            try:
                per_page = min(60,max(1,int(get('per_page')))) if get('per_page') else max(1,total)
                pages = max(1,(total+per_page-1)//per_page)
                page = max(1,min(pages,int(get('page','1'))))
            except ValueError:
                self.json({'message':'စာမျက်နှာ နံပါတ် ပြန်ရွေးပါ။'},400,head)
                return
            items = items[(page-1)*per_page:page*per_page]
            self.json({'issues': items, 'archives': archives, 'month': selected_month, 'total': total, 'page': page, 'pages': pages, 'perPage': per_page, 'publication': publication, 'publications': [{'id': 'myawady', 'title': 'မြဝတီ'}, {'id': 'km', 'title': 'ကြေးမုံ'}, {'id': 'mal', 'title': 'မြန်မာ့အလင်း'}]}, head=head)
            return
        if path == '/api/newspaper':
            issue = ISSUES.get(get('id'))
            self.json({'issue': issue}, 200 if issue else 404, head)
            return
        if path.startswith('/api/'):
            self.json({'error': 'not_found'}, 404, head)
            return
        if path.startswith('/assets/') and re.fullmatch(r'[A-Za-z0-9_.-]+', path[8:]):
            file = ensure_asset(path[8:])
            if not file:
                if not head and self.headers.get('Sec-Fetch-Mode') == 'navigate':
                    self.send_response(302)
                    self.send_header('Location', '/newspapers/' if path.lower().endswith('.pdf') else '/categories/')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                else:
                    self.respond(204, 'application/octet-stream', b'', head)
                return
            self.file(file, head, 'public,max-age=86400')
            return
        static = {'/style.css': 'style.css', '/app.js': 'app.js', '/favicon.svg': 'favicon.svg', '/robots.txt': 'robots.txt'}
        static.update({'/sync-status.json':'sync-status.json'})
        static.update({'/manifest.webmanifest':'manifest.webmanifest','/sw.js':'sw.js','/pwa.js':'pwa.js','/offline.html':'offline.html','/app/':'install.html'})
        if path in static:
            self.file(ROOT / static[path], head)
            return
        post_route = re.fullmatch(r'/(?:news|pages)/([A-Za-z0-9-]+)/?', path)
        category_route = re.fullmatch(r'/category/(\d+)/?', path)
        issue_route = re.fullmatch(r'/newspapers/read/([A-Za-z0-9-]+)/?', path)
        if post_route:
            ident = ALIASES.get(post_route[1], post_route[1])
            if ident not in BY_ID:
                self.not_found(head)
                return
            if path != BY_ID[ident]['path']:
                self.redirect(BY_ID[ident]['path'])
                return
        if (category_route and category_route[1] not in CATEGORIES) or (issue_route and issue_route[1] not in ISSUES):
            self.not_found(head)
            return
        if path in ['/', '/index.html', '/categories/', '/information/', '/search/', '/newspapers/'] or re.fullmatch(r'/category/\d+/?|/news/[A-Za-z0-9-]+/?|/pages/\d+/?|/archive/\d{4}/\d{2}/?|/page/\d+/?|/newspapers/(?:myawady|km|mal)/?|/newspapers/read/[A-Za-z0-9-]+/?', path):
            self.file(ROOT / 'index.html', head)
            return
        self.not_found(head)

    def do_GET(self):
        try:
            self.serve()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.log_error('Request failed: %s', type(error).__name__)
            self.json({'error': 'temporarily_unavailable', 'message': 'ခေတ္တမရရှိနိုင်ပါ။ ပြန်ဖွင့်ကြည့်ပါ။'}, 503)

    def do_POST(self):
        if push_service.handle(self, "POST"):
            return
        if social_service.handle(self, "POST"):
            return
        if not chat_service.handle(self, "POST"):
            self.json({"message":"Not found"},404)

    def do_HEAD(self):
        try:
            self.serve(head=True)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.log_error('Request failed: %s', type(error).__name__)
            self.json({'message': 'ခေတ္တမရရှိနိုင်ပါ။ ပြန်ဖွင့်ကြည့်ပါ။'}, 503, head=True)

if __name__ == '__main__':
    Server(('0.0.0.0', 8080), Handler).serve_forever()
