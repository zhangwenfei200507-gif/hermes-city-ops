'use strict';
const $ = id => document.getElementById(id);
const icons = {
  cube:'M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10',
  plug:'M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0V8zM12 16v5',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7zM12 9a3 3 0 1 0 .01 6A3 3 0 1 0 12 9',
  eyeOff:'M3 3l18 18M10.6 10.6a3 3 0 0 0 4.2 4.2M9.9 5.2A10 10 0 0 1 22 12a16 16 0 0 1-3.2 4.1M6.6 6.6A16 16 0 0 0 2 12s4 7 10 7a9.7 9.7 0 0 0 4.3-1',
  shield:'M12 2l9 4v6q0 6-9 10-9-4-9-10V6zM8 12l3 3 5-6',
  left:'M15 5l-7 7 7 7', right:'M9 5l7 7-7 7',
  search:'M17 17l5 5M18 10a8 8 0 1 0-16 0 8 8 0 0 0 16 0',
  orbit:'M5 5a10 10 0 1 0 14 0M12 2a10 10 0 0 1 7 3M19 1v5h-5M12 9a3 3 0 1 0 .01 6A3 3 0 1 0 12 9',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  db:'M3 6c0-5 18-5 18 0s-18 5-18 0v12c0 5 18 5 18 0V6M3 12c0 5 18 5 18 0',
  play:'M4 4h16v16H4z M10 8l6 4-6 4z',
  spark:'M10 3q0 9 9 9-9 0-9 9 0-9-9-9 9 0 9-9M19 2v6m-3-3h6',
  people:'M3 21v-3q0-5 6-5t6 5v3M5 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0M16 4q6 3 0 7m1 3q5 0 5 6',
  train:'M5 3h14v15H5zM5 11h14M9 14v1m6-1v1M7 18l-3 4m13-4 3 4M12 3v8',
  alert:'M12 3L1 21h22zM12 9v5m0 3v.1',
  route:'M6 4h10a4 4 0 0 1 0 8H8a4 4 0 0 0 0 8h10M3 4a2 2 0 1 0 4 0 2 2 0 1 0-4 0M17 20a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
  filter:'M3 5h18l-7 8v6l-4-2v-4z',
  refresh:'M20 3v6h-6M4 21v-6h6M4 10a8 8 0 0 1 16-1M4 15a8 8 0 0 0 16-1',
};
document.querySelectorAll('[data-icon]').forEach(el => {
  el.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+icons[el.dataset.icon]+'"/></svg>';
});
const labels = {
  rail_komuter:'KTM Komuter', rail_komuter_utara:'Komuter Utara',rail_intercity:'KTM Intercity',
  rail_tebrau:'Shuttle Tebrau', rail_ets:'KTM ETS', rail_monorail:'KL Monorail',
  rail_lrt_kj:'LRT Kelana Jaya',rail_lrt_ampang:'LRT Ampang',rail_lrt_shah_alam:'LRT Shah Alam',
  rail_mrt_kajang:'MRT Kajang',rail_mrt_pjy:'MRT Putrajaya',
  bus_rkl:'Rapid KL Bus',bus_rkn:'Rapid Kuantan',bus_rpn:'Rapid Penang'
};
const fmt = v => v == null ? '—' : Number(v).toLocaleString('en-GB',{maximumFractionDigits:1});
const pct = n => n == null ? '—' : (n>0?'+':'')+n.toFixed(1)+'%';
const dateLabel = day => new Date(day+'T00:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',timeZone:'UTC'});
const offset = (day,n) => new Date(Date.parse(day)+n*86400000).toISOString().slice(0,10);
const esc = x => String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const empty = text => '<div class="empty">'+esc(text)+'</div>';
const details = (label,data) => '<details><summary>'+esc(label)+'</summary><pre>'+esc(JSON.stringify(data,null,2))+'</pre></details>';
const inlineFmt = s => esc(s)
  .replace(/`([^`]+)`/g,'<code>$1</code>')
  .replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');
function prose(text){
  const lines=String(text??'').replace(/\r\n/g,'\n').split('\n');
  let html='',inList=false;
  const close=()=>{if(inList){html+='</ul>';inList=false}};
  for(const raw of lines){
    const line=raw.trim();
    if(!line){close();continue}
    if(/^---+$/.test(line)){close();html+='<hr>';continue}
    const h=line.match(/^#{1,4}\s+(.+)$/);
    if(h){close();html+='<h4 class="briefHeading">'+inlineFmt(h[1])+'</h4>';continue}
    const li=line.match(/^[-*•]\s+(.+)$/);
    if(li){
      if(!inList){html+='<ul class="briefList">';inList=true}
      html+='<li>'+inlineFmt(li[1])+'</li>';
      continue;
    }
    close();
    html+='<p>'+inlineFmt(line)+'</p>';
  }
  close();
  return '<div class="prose">'+html+'</div>';
}
function notify(text=''){$('notice').hidden=!text;$('notice').textContent=text}
async function api(path, data){
  let r;
  try {
    r=await fetch('/api/'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
  } catch { throw new Error('Network unavailable.'); }
  if(!r.ok)throw new Error(({400:'Invalid request.',429:'Hermes is busy.',503:'Service unavailable.',504:'Hermes timed out.'})[r.status]||'Request failed.');
  try {return await r.json()} catch {throw new Error('Invalid service response.')}
}
function bind(form, action, target){
  $(form).onsubmit=async e=>{
    e.preventDefault();
    const btn=e.currentTarget.querySelector('[type=submit]')||e.currentTarget.querySelector('button');
    if(btn.disabled)return;
    btn.disabled=true;
    try{await action()}catch(err){if(target)$(target).innerHTML=empty(err.message);else notify(err.message)}
    finally{btn.disabled=false}
  }
}
function clock(){
  $('clock').textContent=new Date().toLocaleTimeString('en-GB',{timeZone:'Asia/Kuala_Lumpur'})+' MYT';
}
clock(); setInterval(clock,1000);
function bar(value){return '<span class="bar"><i style="width:'+Math.min(100,Math.max(0,value*100||0))+'%"></i></span>'}
function selected(group,button){$(group).querySelectorAll('button').forEach(b=>b.classList.toggle('selected',b===button))}

$('notice').onclick=()=>notify();
function current(){return ['analytics','mcp','memory','pipeline'].includes(location.hash.slice(1))?location.hash.slice(1):'live'}
export {$,api,bar,bind,clock,current,dateLabel,details,empty,esc,fmt,labels,notify,offset,pct,prose,selected};
