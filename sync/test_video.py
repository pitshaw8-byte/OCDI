import importlib.util,tempfile
from pathlib import Path
spec=importlib.util.spec_from_file_location('sync','/opt/ocdi-pct-sync/sync.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
url='https://pct.com.mm/wp-content/uploads/2026/11/kp-1.mov'
local=m.local_video(url);p=m.ASSETS/local.split('/')[-1];info=m.probe(p)
assert info['format']['duration'] and p.stat().st_size>100000
print('PASS real MOV downloaded, MP4 prepared and validated',local,p.stat().st_size,flush=True)
with tempfile.TemporaryDirectory(prefix='ocdi-bad-media-') as tmp:
 m.STATE=Path(tmp);m.ASSETS=Path(tmp)/'assets';m.ASSETS.mkdir()
 def corrupt(url,dest,kind):dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(b'incomplete video')
 m.download=corrupt
 try:m.local_video('https://pct.com.mm/wp-content/uploads/broken.mov');raise AssertionError('Corrupt media accepted')
 except m.subprocess.CalledProcessError:pass
 assert not list(m.ASSETS.glob('*.mp4')) and not list((m.STATE/'media').glob('*'))
 print('PASS corrupt media blocked; bad download removed for retry',flush=True)
