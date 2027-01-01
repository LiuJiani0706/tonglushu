import os,time,httpx,uuid,base64
def uid():return uuid.uuid4().hex
c=httpx.Client(base_url=os.environ["API"],headers={"X-Identity":uid(),"Origin":os.environ["SITE"]},timeout=86)
def run(url,b=None):
 r=c.post(url,json=b) if b else c.get(url)
 if r.status_code!=200:print(url.split('/')[-1],r.status_code,str(r.json().get("detail"))[:85],flush=True)
 return r.raise_for_status().json()
t=run('/trips',dict(name='北京路线实测',person='小禾',destination='北京',start='2031-04-04',end='2031-04-04',key=uid()))
print('created',t['version'],flush=True)
path='/trips/'+t['id']
h=run('/health')
r=run(path+'/action',dict(op='generate',mode='real',strategy='beijing',key=uid(),text='只去北海公园、故宫、景山公园，走路为主，别绕路',route_mode='foot',allow_preview=True,catalog_revision=h['beijing_catalog']['revision']))
for _ in range(40):
 time.sleep(2)
 a=run(path)
 if a['runs'][-1]['status']!='running':
  print(a['runs'][-1]['status'],a['runs'][-1].get('error'),[v['place'] for v in (a.get('draft') or {}).get('items',[])],flush=True);break
