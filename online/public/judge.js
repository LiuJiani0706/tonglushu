import {randomId} from './id.js';
const $=s=>document.querySelector(s), msg=$('#msg'),storage=sessionStorage;
const buttons=[...document.querySelectorAll('nav button')];
function say(v){msg.textContent=v}
async function call(path,who,body){
 const r=await fetch(window.TLS_API_BASE+path,{method:body?'POST':'GET',headers:{'X-Identity':who,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(90000)});
 const json=await r.json();if(!r.ok)throw Error(typeof json.detail==='string'?json.detail:'服务繁忙，请稍后重试。');return json;
}
function fail(e){say(e.message.includes('fetch')||e.name==='TimeoutError'?'服务暂未连接，请稍后重试，或先观看演示。':e.message)}
say('请仅使用虚构资料，勿上传真实订单或个人信息。');
async function start(kind){
 if(kind==='free'){for(let k of ['sample','judge_tid','judge_role'])storage.removeItem(k);localStorage.removeItem('tls_trip');location.href='trip.html';return}
 const team=kind==='team',people=(team?['小禾','小南','小舟']:['小林','小南']).map(n=>[n,randomId()]),me=people[0][1],date='2031-04-04';
 const health=await call('/health',me);if(!health.real_configured)throw Error('云端模型尚未就绪，请先观看实测演示。');
 say('正在建立独立的北京示例行程…');
 const t=await call('/trips',me,{person:people[0][0],destination:'北京',name:team?'北京一日游':'北京慢游',start:date,end:team?date:'2031-04-05',key:randomId()});
 const path='/trips/'+t.id,act=(op,args,who=me)=>call(path+'/action',who,{op,key:randomId(),...args});
 for(const [person,who] of people.slice(1)){
  await call('/join',who,{person,invite:t.invite});
  if(team)await act('preferences',{preferences:{pace:'适中',currency:'CNY',budget_scope:'不确定',...(person==='小南'?{earliest_start:'11:00'}:{max_stops:2})}},who);
 }
 const rows=team?[['展馆','10:30',90,true],['公园','15:00',60,false],['晚餐','18:00',60,false]]:[['故宫博物院','09:00',180,true],['景山公园','12:30',45,false],['北海公园','13:30',60,false],['晚餐','18:00',60,true]];
 for(const [place,time,duration_minutes,booked] of rows) await act('material',{place,time,duration_minutes,booked,confirmed:true,date,source:'虚构演示资料'});
 const go=(index=0)=>{storage.sample=JSON.stringify({id:t.id,people});storage.judge_tid=t.id;storage.judge_role=people[index][1];location.href='trip.html'};
 const generate=async(text,scope={})=>{
  const r=await act('generate',{strategy:'existing',mode:'real',text,...scope});
  for(let i=0;i<130;i++){await new Promise(r=>setTimeout(r,1400));const state=await call(path,me),run=state.runs.find(a=>a.id===r.run_id);if(run&&run.status!=='running'){if(!state.draft||state.draft.run_id!==r.run_id)throw Error(run.error||'未能生成草稿');return state.draft}}
  throw Error('等待时间较长，请进入行程查看。');
 };
 try{
  say('规划和审核智能体正在核对行程，请稍候…');
  const draft=await generate('保留全部站点和原时刻，步行，检查可行性。');
  if(team){go(1);return}
  if(!draft.items.every((v,i)=>v.time===rows[i]?.[1])||draft.items.length!==4)throw Error('初稿与预设不同，请先核对。');
  await act('publish',{draft_id:draft.id,accept:true});
  const stop=(await call(path,me)).published.items[0];
  const change=await act('booking_change',{version:1,item_id:stop.id,source_id:stop.source_ids[0],change:'move',confirmed:true,basis:'示例新票已核对',date,time:'10:00'});
  say('已建立示例首版。正在按新票重排后续，保留晚餐…');
  await generate('按新预约重排后续行程，晚餐别动',{strategy:'dynamic',version:1,target_item_id:stop.id,draft_id:change.draft_id});
  go();
 }catch(e){fail(e);const b=document.createElement('button');b.textContent='进入本次行程核对';b.onclick=()=>go();msg.append(' ',b)}
}
buttons.forEach(b=>b.onclick=async()=>{buttons.forEach(x=>x.disabled=true);try{await start(b.dataset.kind)}catch(e){fail(e)}finally{buttons.forEach(x=>x.disabled=false)}});
