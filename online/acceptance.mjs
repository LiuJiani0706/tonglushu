import assert from 'node:assert/strict';
global.window={TLS_API_BASE:process.env.API};
const origin=process.env.SITE;
global.location={};global.localStorage={removeItem:()=>{}};global.sessionStorage={removeItem:()=>{}};
let box={append:()=>{}},buttons=process.argv.slice(2).map(kind=>({dataset:{kind}}));global.document={querySelector:s=>box,querySelectorAll:s=>buttons,createElement:s=>({})};
const base=window.TLS_API_BASE;
const original=global.fetch;
global.fetch=async (url,opt={})=>{
 let resp=await original(url,{...opt,headers:{...opt.headers,Origin:origin}});
 if(resp.headers.get("access-control-allow-origin")!==origin)throw Error('CORS mismatch: '+resp.status);
 if(resp.status>=400)console.log('HTTP',resp.status,String(url).split('/').pop().slice(0,8));
 return resp
};
const opts=await fetch(base+'/trips',{method:'OPTIONS',headers:{'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type,x-identity'}});assert.ok(opts.ok);
const fresh=await fetch(base+'/trips',{headers:{'X-Identity':crypto.randomUUID()}});assert.equal(fresh.status,200);assert.deepEqual(await fresh.json(),[]);
await import('./public/judge.js');await new Promise(r=>setTimeout(r,1500));
for(let b of buttons){
 await b.onclick();console.log(b.dataset.kind,location.href,box.textContent);if(!location.href)throw Error('Scenario blocked');
 const trip=base+'/trips/'+sessionStorage.judge_tid,people=JSON.parse(sessionStorage.sample).people;
 assert.equal((await fetch(trip,{headers:{'X-Identity':crypto.randomUUID()}})).status,403);
 async function req(i,op,data={},expected=200){
 let r=await fetch(trip+(op?'/action':''),{headers:{'X-Identity':people[i][1],'Content-Type':'application/json'},method:op?'POST':'GET',body:op?JSON.stringify({op,key:crypto.randomUUID(),...data}):undefined});
 assert.equal(r.status,expected);return await r.json()
 }
 const state=await req(0),d=state.draft;
 console.log(d.items.map(i=>i.time),state.interactions.length,state.runs.map(r=>r.status));
 if(b.dataset.kind==='team'){
  assert.equal(state.interactions.length,2);
  const a=state.interactions.find(x=>x.target_member_id===state.members.find(m=>m.name==='小南').id),c=state.interactions.find(x=>x.id!==a.id);
  const answer=(q,decision)=>({interaction_id:q.id,run_id:q.run_id,draft_id:q.draft_id,decision});
  await req(1,'answer',answer(c,'accept'),403);
  await req(1,'answer',answer(a,'accept'));await req(2,'answer',answer(c,'reject'));
  await req(0,'publish',{draft_id:d.id,accept:true},409);assert.equal((await req(0)).version,0);console.log('PASS answer isolation and rejection')
 }else{
 assert.deepEqual(d.items.map(i=>i.time),['10:00','13:04','14:03','18:00']);
 await req(1,'publish',{draft_id:d.id,accept:true},403);await req(0,'publish',{draft_id:d.id,accept:true});
 let one=await req(0),two=await req(1);assert.equal(two.version,2);assert.deepEqual(one.published.items,two.published.items);console.log('PASS revised v2 synchronized')
 }
 location.href=''
}
