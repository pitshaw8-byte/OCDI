import concurrent.futures as cf
import hashlib
import html
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import re
import sys
import unicodedata
import urllib.parse as up
import urllib.request as ur
import uuid

ROOT = Path(__file__).resolve().parent
DATA = Path('/app/releases/complete')
sys.path.insert(0, str(ROOT))
sys.path.append(str(DATA))
import server

def atomic(path, data):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    temporary.replace(path)

def key(value):
    value = up.unquote(Path(up.urlsplit(value).path).name)
    value = re.sub(r'-(?:[0-9]+x[0-9]+|scaled|rotated)(?=\.[^.]+$)', '', value, flags=re.I)
    return unicodedata.normalize('NFC', value).casefold()

library = {}
by_filename = {}
for file in Path('/app/media-library-cache').glob('library-*.json'):
    for item in json.loads(file.read_text()):
        library[str(item['id'])] = item
        source = item.get('source_url', '')
        by_filename.setdefault(up.unquote(Path(up.urlsplit(source).path).name).casefold(), set()).add(source)

spec = importlib.util.spec_from_file_location('owner', DATA / 'import-full.py')
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)
owner.ALLOWED_ASSET_HOSTS.update(json.loads((DATA / '_asset-hosts.json').read_text()))
asset_map = json.loads((DATA / '_asset-map.json').read_text())
owner.ASSET_MAP.update(asset_map)
records = []
candidates = {}
conflicts = set()
class References(HTMLParser):
    def handle_starttag(self, tag, attrs):
        if tag != 'img':
            return
        attrs = dict(attrs)
        source = attrs.get('data-src') or attrs.get('src') or ''
        parsed = up.urlsplit(up.urljoin('https://pct.com.mm/', html.unescape(source)))
        match = re.search(r'\bwp-image-(\d+)\b', attrs.get('class', ''))
        if parsed.hostname not in ['pct.com.mm', 'www.pct.com.mm'] or not match:
            return
        name = owner.asset(source).split('/')[-1]
        if (server.ASSETS / name).exists() or name not in asset_map:
            return
        attachment = library.get(match[1])
        if not attachment:
            return
        details = attachment.get('media_details') or {}
        if not isinstance(details, dict):
            return
        expected = {key(attachment.get('source_url', '')), key(details.get('original_image', ''))}
        if key(source) not in expected:
            return
        sizes = details.get('sizes') or {}
        urls = [attachment.get('source_url', '')] + [value.get('source_url', '') for value in (sizes.values() if isinstance(sizes, dict) else []) if isinstance(value, dict)]
        old = asset_map[name]
        known = set(old.get('alternatives', [])) | {old['url']}
        new = [u for u in dict.fromkeys(urls) if u and u not in known and up.urlsplit(u).hostname in server.MEDIA_HOSTS]
        if new:
            if name in candidates and candidates[name]['attachment'] != match[1]:
                conflicts.add(name)
            candidates[name] = {'attachment': match[1], 'urls': new}

for kind in ['posts', 'pages']:
    for file in Path('/app/full-import-cache').glob(kind + '-*.json'):
        for row in json.loads(file.read_text()):
            records.append(row)
            References().feed(row.get('content', {}).get('rendered', ''))
for name in conflicts:
    candidates.pop(name, None)

# A uniquely named document can be found at its authoritative media-library URL.
for name, entry in asset_map.items():
    if entry['kind'] != 'pdf' or (server.ASSETS / name).exists():
        continue
    filename = up.unquote(Path(up.urlsplit(entry['url']).path).name).casefold()
    found = by_filename.get(filename, set())
    if len(found) == 1 and len(Path(filename).stem) >= 12:
        url = next(iter(found))
        if up.unquote(up.urlsplit(url).path) != up.unquote(up.urlsplit(entry['url']).path):
            candidates[name] = {'attachment': 'document', 'urls': [url]}

def recover(pair):
    name, reference = pair
    original = asset_map[name]
    for url in reference['urls']:
        if up.urlsplit(url).hostname not in server.MEDIA_HOSTS:
            continue
        candidate = {**original, 'url': url, 'alternatives': []}
        try:
            content = server.remote_asset_bytes(candidate)
            target = server.ASSETS / name
            temporary = target.with_name(target.name + '.' + uuid.uuid4().hex + '.tmp')
            temporary.write_bytes(content)
            temporary.replace(target)
            return {'name': name, 'attachment': reference['attachment'], 'url': url}
        except Exception:
            pass
    return None

with cf.ThreadPoolExecutor(max_workers=4) as pool:
    repaired = [result for result in pool.map(recover, candidates.items()) if result]
for result in repaired:
    entry = asset_map[result['name']]
    entry['alternatives'] = list(dict.fromkeys([result['url']] + entry.get('alternatives', [])))

# Keep telephone and email contacts usable instead of sending them to /information/.
path = DATA / 'import-full.py'
code = path.read_text()
needle = "        value = urllib.parse.urljoin(self.source, html.unescape(value or ''))"
replacement = "        contact = html.unescape(value or '').strip()\n        if re.fullmatch(r'tel:\\+?[0-9 ()-]{5,30}', contact, re.I) or re.fullmatch(r'mailto:[^@\\s]+@[^@\\s]+\\.[^@\\s?]+', contact, re.I):\n            return contact\n" + needle
if 'contact = html.unescape' not in code:
    code = code.replace(needle, replacement, 1)
    compile(code, str(path), 'exec')
    path.write_text(code)
spec = importlib.util.spec_from_file_location('owner_contacts', path)
contacts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contacts)
contacts.ALLOWED_ASSET_HOSTS.update(owner.ALLOWED_ASSET_HOSTS)
contacts.ASSET_MAP.update(asset_map)
catalog = json.loads((DATA / 'catalog.json').read_text())
posts = {post['id']: post for post in catalog['posts'] + catalog['pages']}
sources = json.loads((DATA / '_import-sources.json').read_text())
links = {contacts.canonical(url): posts[ident]['path'] for ident, url in sources.items() if ident in posts}
links.update({'id:' + ident: post['path'] for ident, post in posts.items()})
with ur.urlopen(ur.Request('https://pct.com.mm/wp-json/wp/v2/categories?per_page=100&_fields=id,link',headers={'User-Agent':'OCDI-AuthorizedImport/3.0'}),timeout=30) as response:
    for category in json.loads(response.read()):
        links[contacts.canonical(category['link'])]='/category/'+str(category['id'])+'/'
contact_pages = []
for row in records:
    ident = str(row['id'])
    body = row.get('content', {}).get('rendered', '')
    if ident in posts and re.search(r'href=["\x27](?:tel:|mailto:)', body, re.I):
        parser = contacts.RichText(links, row['link'])
        parser.feed(body)
        target = DATA / 'content' / posts[ident]['contentFile']
        backup = DATA / 'backups' / 'before-contact-links'
        backup.mkdir(parents=True, exist_ok=True)
        if not (backup / target.name).exists():
            (backup / target.name).write_bytes(target.read_bytes())
        temporary = target.with_suffix('.tmp')
        temporary.write_text(''.join(parser.parts))
        temporary.replace(target)
        contact_pages.append(ident)

contacts.ASSET_MAP.update(asset_map)
atomic(DATA / '_asset-map.json', contacts.ASSET_MAP)
remaining = [{'name': name, 'url': entry['url'], 'kind': entry['kind']} for name, entry in contacts.ASSET_MAP.items() if not (server.ASSETS / name).exists()]
audit = {'total': len(contacts.ASSET_MAP), 'cached': len(contacts.ASSET_MAP) - len(remaining), 'unavailable': remaining}
atomic(DATA / '_asset-audit.json', audit)
atomic(server.ASSETS / 'ocdi-asset-audit.json', audit)
report = {'candidates': len(candidates), 'recovered': repaired, 'contactPages': contact_pages, 'cached': audit['cached'], 'unavailable': len(remaining)}
atomic(ROOT / '_reference-recovery.json', report)
atomic(server.ASSETS / 'ocdi-reference-recovery.json', report)
print('REFERENCE RECOVERY COMPLETE', json.dumps(report), flush=True)
