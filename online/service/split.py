from pathlib import Path
import shutil
root = Path('/usr/local/lib/python3.12/site-packages')
sizes = [0]*8
def size(p):
    return sum(a.stat().st_size for a in p.rglob('*') if a.is_file()) if p.is_dir() else p.stat().st_size
for sz,p in sorted(((size(p),p) for p in root.iterdir()),reverse=True):
    if p.name in ('pip','__pycache__') or p.name.startswith('pip-'):continue
    i=sizes.index(min(sizes))
    out=Path('/layers')/str(i)
    out.mkdir(exist_ok=True,parents=True)
    shutil.move(str(p),out/p.name)
    sizes[i]+=sz
print(sizes)
