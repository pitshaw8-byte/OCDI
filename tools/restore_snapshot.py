#!/usr/bin/env python3
import argparse,shutil,zipfile,tarfile,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--media-dir',required=True,type=Path);p.add_argument('--target',required=True,type=Path);a=p.parse_args()
root=Path(__file__).resolve().parents[1];a.target.mkdir(parents=True,exist_ok=True)
web=a.target/'releases/notification1';shutil.copytree(root/'website',web,dirs_exist_ok=True)
for name in ['ocdi-news-data.zip','ocdi-news-content.zip']:
 with zipfile.ZipFile(root/'data'/name) as z:
  for item in z.infolist():
   rel=Path(item.filename);assert rel.parts[0]=='website' and '..' not in rel.parts
   target=web.joinpath(*rel.parts[1:]);target.parent.mkdir(parents=True,exist_ok=True)
   if not item.is_dir():
    with z.open(item) as src,target.open('wb') as dst:shutil.copyfileobj(src,dst)
parts=sorted(a.media_dir.glob('ocdi-media-part-*.tar'));expected=json.loads((root/'inventory.json').read_text())['mediaParts']
if len(parts)!=expected:raise SystemExit(f'Expected {expected} media archives; found {len(parts)}')
for part in parts:
 with tarfile.open(part) as t:t.extractall(a.target,filter='data')
shutil.copytree(root/'sync',a.target/'sync',dirs_exist_ok=True)
print('Restored public website snapshot to',a.target.resolve())
