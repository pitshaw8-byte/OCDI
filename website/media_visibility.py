"""Public rendering only. Original imported content and audit data stay intact."""
import html,re,urllib.parse as up
from html.parser import HTMLParser

VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
def asset_name(value):
 try:
  parsed=up.urlsplit(html.unescape(value or ''))
  if parsed.path in ('/assets/ocdi-pdf-reader.html','/assets/ocdi-pdf-reader-clean3.html'):return asset_name(up.parse_qs(parsed.query).get('file',[''])[0])
  if parsed.hostname and parsed.hostname!='ocdi.digitalnetmyanmar.tech':return ''
  return parsed.path[8:] if parsed.path.startswith('/assets/') else ''
 except ValueError:return ''
def unavailable(value,missing,assets):
 name=asset_name(value)
 return bool(name and name in missing and not (assets/name).is_file())
def public_post(post,missing,bad_videos,assets):
 def available_file(m):
  if m.get('kind')!='file':return False
  src=m.get('src','');parsed=up.urlsplit(src)
  if parsed.scheme=='https' and parsed.hostname in ('pct.com.mm','www.pct.com.mm'):return src not in bad_videos
  name=asset_name(src)
  return bool(name and '/' not in name and name.lower().endswith(('.mp4','.webm')) and (assets/name).is_file())
 media=[{**m,'available':True} for m in post.get('videoMedia',[]) if available_file(m) or (m.get('kind')=='iframe' and m.get('available') is True)]
 image=post.get('image','')
 if image=='/favicon.svg' or unavailable(image,missing,assets):image=''
 return {**post,'image':image,'videoMedia':media,'hasVideo':bool(media)}
class Tree(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=False);self.root={'tag':'','attrs':[],'children':[]};self.stack=[self.root]
 def handle_starttag(self,tag,attrs):
  node={'tag':tag,'attrs':attrs,'children':[]};self.stack[-1]['children'].append(node)
  if tag not in VOID:self.stack.append(node)
 def handle_startendtag(self,tag,attrs):self.handle_starttag(tag,attrs);self.handle_endtag(tag)
 def handle_endtag(self,tag):
  for i in range(len(self.stack)-1,0,-1):
   if self.stack[i]['tag']==tag:self.stack=self.stack[:i];break
 def handle_data(self,data):self.stack[-1]['children'].append(data)
 def handle_entityref(self,name):self.handle_data('&'+name+';')
 def handle_charref(self,name):self.handle_data('&#'+name+';')
 def handle_comment(self,data):pass
def clean_media_html(body,missing,bad_videos,assets):
 body=body.replace('မူရင်းတင်ထားသော PDF ဖိုင် မရရှိသဖြင့် ကြေးမုံ ၈-၄-၂၀၂၃၊ စာမျက်နှာ ၆–၇ တွင် ဖော်ပြခဲ့သော ဆောင်းပါးမူကို ပြန်လည်ဖော်ပြထားပါသည်။','ဤဆောင်းပါးကို ကြေးမုံ ၈-၄-၂၀၂၃၊ စာမျက်နှာ ၆–၇ မှ ပြန်လည်ဖော်ပြထားပါသည်။')
 tree=Tree();tree.feed(body)
 def render(node):
  if isinstance(node,str):return node
  tag=node['tag'];attrs=dict(node['attrs']);src=attrs.get('src','');href=attrs.get('href','')
  if tag=='small' and any(isinstance(c,str) and 'အကိုးအကားလင့်ခ် မရနိုင်သေးပါ' in c for c in node['children']):return ''
  if 'source-unavailable' in attrs.get('class',''):attrs.pop('title',None)
  original_media=any(isinstance(c,dict) and c['tag'] in ('img','picture','audio','video','iframe') for c in node['children'])
  if tag in ('img','source','iframe','audio','video') and unavailable(src,missing,assets):return ''
  if tag=='a':
   p=up.urlsplit(href)
   if unavailable(href,missing,assets) or href in bad_videos:return ''
   if p.hostname in ('drive.google.com','www.scribd.com','p.liveonlineradio.net','p.onlineradiobox.com'):return ''
   if p.hostname and p.hostname!='ocdi.digitalnetmyanmar.tech' and re.search(r'\.(pdf|mp[34]|webm|m4a|wav|ogg)(?:$|\?)',href,re.I):return ''
  if tag=='iframe' and not asset_name(src):return ''
  if tag in ('video',) and src in bad_videos:return ''
  if tag=='source' and attrs.get('srcset'):
   values=[v.strip() for v in attrs['srcset'].split(',') if not unavailable(v.strip().split(' ')[0],missing,assets)]
   if not values:return ''
   attrs['srcset']=', '.join(values)
  if tag=='img' and attrs.get('srcset'):
   values=[v.strip() for v in attrs['srcset'].split(',') if not unavailable(v.strip().split(' ')[0],missing,assets)]
   if values:attrs['srcset']=', '.join(values)
   else:attrs.pop('srcset',None)
  content=''.join(render(c) for c in node['children'])
  if tag=='audio' and not src and '<source' not in content:return ''
  if tag in ('figure','picture') and original_media and not re.search(r'<(?:img|audio|video|iframe|picture)\b',content):return ''
  if tag in ('p','div','span','a','figure','picture') and not re.sub(r'<[^>]*>|\s|&nbsp;','',content) and not re.search(r'<(?:img|audio|video|iframe|br)\b',content):return ''
  if not tag:return content
  attributes=''.join(' '+k+('="'+html.escape(v,quote=True)+'"' if v is not None else '') for k,v in attrs.items())
  return '<'+tag+attributes+'>'+content+('' if tag in VOID else '</'+tag+'>')
 return render(tree.root)
