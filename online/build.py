"""Build the online source in a fresh directory, without copying local secrets."""
import argparse,hashlib,shutil,subprocess
from pathlib import Path
src=Path(__file__).resolve().parent
repo=src.parent
p=argparse.ArgumentParser()
p.add_argument('out',type=Path)
p.add_argument('--api',required=True,help='Public HTTPS API base ending in /api')
p.add_argument('--media',type=Path,help='Local folder with the three optional site assets')
a=p.parse_args()
from urllib.parse import urlsplit
u=urlsplit(a.api)
if u.scheme!='https' or not u.hostname or '@' in u.netloc or any(c in a.api for c in "'\\<>\"") or u.query or u.fragment or not u.path.endswith('/api'):
    p.error('Use a public HTTPS URL ending in /api, without credentials or query parameters.')
out=a.out.resolve()
if out.is_relative_to(repo):p.error('Choose an output path outside the repository.')
out.mkdir(parents=True,exist_ok=False)
for line in (repo/'SHA256SUMS').read_text().splitlines():
    digest,name=line.split('  ',1)
    if not name.startswith(('backend/','web/')):continue
    data=(repo/name).read_bytes()
    if hashlib.sha256(data).hexdigest()!=digest:raise ValueError(name)
    (out/name).parent.mkdir(exist_ok=True,parents=True)
    (out/name).write_bytes(data)
subprocess.run(['git','apply','--whitespace=nowarn',str(src/'cloud.patch')],cwd=out,check=True)
(out/'web').rename(out/'public')
for sub in ('service','public'):
    for path in (src/sub).iterdir():
        if path.name in {'Dockerfile','linux.lock','split.py','index.html','trip.html','entry.js','judge.js','config.js'}:
            (out/sub).mkdir(exist_ok=True)
            shutil.copyfile(path,out/sub/path.name)
(out/'backend').rename(out/'service/backend')
for name in ['acceptance.mjs','free.py','schema.sql']:shutil.copyfile(src/name,out/name)
pub=out/'public'
cfg=pub/'config.js'
cfg.write_text(cfg.read_text().replace('https://tls-review-348309-7-1330265879.sh.run.tcloudbase.com/api',a.api))
if a.media:
    for name,digest in [('assets/travelers.jpg','89f7bd4eb5acf84743340a711fb85d4993af5b06b77b7108fd6f4a655591ab9b'),('demo.mp4','921b410a380d9630d28608be16164c0fa763cecb831a2e3d1e2e01542a196133'),('tonglushu.png','7425f6a37bae2e33e1d6c2a4859bb835390cb69e3bee4ea0359074a9d8c359b7')]:
        data=(a.media/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError(name)
        (pub/name).write_bytes(data)
else:
    page=pub/'index.html'
    html=page.read_text().replace('assets/travelers.jpg','assets/friends.jpg')
    page.write_text(''.join(line for line in html.splitlines(True) if '<details id="movie"' not in line).replace('视频使用本机 Qwen3 4B。',''))
print(out)
