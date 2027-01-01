const bar=document.querySelector('#review');
bar.style='padding:10px 16px;background:#eaf5ed;font-size:14px;color:#075c39;display:flex;align-items:center;gap:12px;flex-wrap:wrap';
bar.innerHTML='<a href="./index.html" style="color:inherit">‹ 体验首页</a>';
if(new URLSearchParams(location.search).has('invite')){sessionStorage.removeItem('judge_role');sessionStorage.removeItem('judge_tid');sessionStorage.removeItem('sample')}
const group=JSON.parse(sessionStorage.sample||'null');
if(group && sessionStorage.judge_role && group.id===sessionStorage.judge_tid){
 const select=document.createElement('select');
 select.style='width:auto;min-height:36px;padding:4px 8px;font-size:14px';
 select.setAttribute('aria-label','切换示例角色');
 group.people.forEach(([name,key],i)=>select.add(new Option(name+(i?'':'（组织者）'),String(i),false,key===sessionStorage.judge_role)));
 select.onchange=()=>{sessionStorage.judge_role=group.people[select.value][1];location.reload()};
 bar.append('示例身份',select);
}
await import('./app.js');
