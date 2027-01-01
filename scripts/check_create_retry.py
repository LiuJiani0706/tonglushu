import os, subprocess, sys, tempfile

sys.path.insert(0, "scripts")
from check_platform_http import serve

js = r"""
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
const url=process.argv[1];
const br=await chromium.launch({executablePath:process.env.TLS_CHROME||undefined,headless:true});
try {
for(const width of [375,390,430]){
const page=await br.newPage({viewport:{width,height:844},isMobile:true,hasTouch:true,reducedMotion:'reduce'});
page.setDefaultTimeout(5000);
let n=0,keys=[],codes=[];
await page.route('**/*',async r=>{
  const q=r.request(), u=new URL(q.url());
  if(u.origin!==url)return r.abort();
  if(u.pathname!='/api/trips'||q.method()!=='POST')return r.continue();
  ++n; keys.push(Boolean(q.postDataJSON().key));
  const result=await r.fetch(); codes.push(result.status());
  if(n===1)return r.abort('failed');
  return r.fulfill({response:result});
});
const next=()=>page.locator('dialog[open] button[type=submit]').click();
const fill=(k,v)=>page.locator('dialog[open] [name='+k+']').fill(v);
await page.goto(url);
await page.getByRole('button',{name:'创建旅行',exact:true}).click();
await page.locator('[data-destination="北京"]').click();
await next(); await page.locator('dialog input[value="known"]').check();
await fill('start','2027-03-20');await fill('end','2027-03-21');
await next();await fill('person','小禾');await next();await fill('name','北京两日游');await next();
const failed=page.waitForEvent('requestfailed',{predicate:q=>q.url().endsWith('/api/trips')&&q.method()==='POST'});
await next();await failed;
const count=()=>page.evaluate(async()=>{let resp=await fetch('/api/trips',{headers:{'X-Identity':localStorage.tls_identity}});let rows=await resp.json();return new Set(rows.filter(v=>v.name==='北京两日游').map(v=>v.id)).size});
const before=await count();assert.equal(before,1);
if(width===390){await page.reload();await page.locator('[data-action="create"]').click();}
if(width===430){await page.getByRole('button',{name:'关闭',exact:true}).click();await page.getByRole('button',{name:'创建旅行',exact:true}).click();}
await next();await page.getByRole('button',{name:'先跳过，进入路书',exact:true}).waitFor();
const after=await count();
assert.deepEqual(keys,[true,true]);assert.equal(after,1);
await page.evaluate(()=>localStorage.removeItem("tls_trip"));
await page.goto(url);
await page.locator('[data-action="create"]').click();
await page.locator('[data-destination="北京"]').click();
await next(); await page.locator('dialog input[value="known"]').check();
await fill('start','2027-03-20');await fill('end','2027-03-21');
await next();await fill('person','小禾');await next();await fill('name','北京两日游');await next();
await next();await page.getByRole('button',{name:'先跳过，进入路书',exact:true}).waitFor();
const deliberate=await count();assert.equal(deliberate,2);
console.log(JSON.stringify({width,before,after,deliberate,keys,codes,duplicate:after>1}));
await page.close();
}
}finally{await br.close()}
"""
with tempfile.TemporaryDirectory() as tmp, serve(tmp, web=True) as c:
    subprocess.run(
        ["node", "--input-type=module", "-e", js, str(c.base_url).rstrip("/")],
        check=True,
    )
