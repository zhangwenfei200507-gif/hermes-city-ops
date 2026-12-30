import {$,api,current,dateLabel,empty,esc,fmt,notify,offset,pct,selected,bar} from './shared.js';
import {setup,refreshChart,setFocusDate} from './analytics.js';
import {readMCP} from './mcp.js';
import {readMemory} from './panels.js';
import {readPipeline} from './pipeline.js';

let overviewBusy=false,initialized=false,range,seq=0,twin,day,data,station='',flags=[],level='all';
let hour=8,speed=1,timer,highlight,playing=false;
const small=matchMedia('(max-width: 900px)');
const names=()=>Object.keys(data?.station_totals||{});
const today=()=>data?.hourly_frames[hour];
const routes=()=>station?today()?.station_corridors[station]||[]:today()?.corridors||[];
const count=frame=>station?frame.stations[station]:frame.total;

function view(){
  const key=current();
  document.body.dataset.view=key;
  let matched=false;
  document.querySelectorAll('#mainNav a').forEach((el,i)=>{
    const active=el.hash==='#'+key;
    el.classList.toggle('active',active);
    if(active){matched=true;el.parentElement.style.setProperty('--index',i)}
  });
  $('mainNav').classList.toggle('inactive',!matched);
  $('mcpBtn').classList.toggle('active',key==='mcp');
  $('healthButton').classList.toggle('active',key==='pipeline');
  $('health').classList.remove('open');
  $('healthButton').setAttribute('aria-expanded','false');
  document.querySelectorAll('.page').forEach(el=>el.hidden=el.id!==key);
  twin?.visible(key==='live');
  if(key!=='live'){play(false);setZen(false)}
  notify();
  if(key==='mcp')readMCP();
  if(key==='memory')readMemory();
  if(key==='pipeline')readPipeline();
  if(key==='analytics')refreshChart();
}
function animate(id,value){
  const el=$(id),old=Number(el.dataset.value||0);
  el.dataset.value=value??'';
  if(value==null||value===old||matchMedia('(prefers-reduced-motion: reduce)').matches){
    el.textContent=fmt(value);return;
  }
  const start=performance.now();
  function tick(t){
    const k=Math.min(1,(t-start)/540);
    el.textContent=fmt(Math.round(value+(old-value)*(1-k)**3));
    if(k<1)requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}
function spark(id,values=[]){
  const chart=$(id);
  const valid=values.filter(Number.isFinite);
  chart.replaceChildren();
  if(valid.length<2)return;
  const low=Math.min(...valid),range=Math.max(...valid)-low;
  const path=values.map((value,i)=>{
    if(!Number.isFinite(value))return '';
    const x=2+i*96/(values.length-1);
    const y=range?35-(value-low)*30/range:20;
    return (Number.isFinite(values[i-1])?'L':'M')+x.toFixed(1)+' '+y.toFixed(1);
  }).join(' ');
  chart.innerHTML='<path d="'+path+'" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>';
}
async function overview(){
  if(overviewBusy)return;
  overviewBusy=true;
  try{
    const o=await api('overview');
    const sync=o.sync;
    const syncText=sync
      ?(sync.status==='synced'?'Synced':'Every '+(sync.interval_hours||6)+'h · Up to date')
      :'Scheduled';
    const telemetry=[
      ['postgres','PostgreSQL',o.health.postgres?o.embedding_dim+'d pgvector':'Offline'],
      ['mcp','FastMCP',o.health.mcp?'Streamable HTTP':'Offline'],
      ['hermes','Hermes',o.health.hermes?(o.llm_model||'Ready'):'Offline'],
      ['datasets','Datasets',o.health.datasets?(o.latest_date||'Loaded'):'Missing'],
      ['sync','Auto-Sync',syncText],
    ];
    $('services').innerHTML=
      '<div class="telHead"><span>System telemetry</span><small>'+new Date(o.refreshed_at).toLocaleTimeString('en-GB',{timeZone:'Asia/Kuala_Lumpur'})+' MYT</small></div>'+
      telemetry.map(([k,n,meta])=>
        '<div class="telRow"><span class="status '+((k==='sync'?sync?.status!=='error':o.health[k])?'ok':'')+'">'+n+'</span><small>'+esc(meta)+'</small></div>'
      ).join('')+
      '<div class="telDivider"></div>'+
      '<a class="pipeLink" href="#pipeline"><span><b>Data Pipeline &amp; Quality</b><small>Auto-sync, ledger &amp; dry-run</small></span><i>→</i></a>';
    const healthy=Object.values(o.health).every(Boolean);
    $('liveState').textContent=healthy?'LIVE':'ALERT';$('liveState').classList.toggle('ok',healthy);
    animate('active',o.active_incidents);
    if(!day){
      animate('total',o.total_ridership);animate('ktm',o.komuter_ridership);
      $('published').textContent=o.latest_date||'Unavailable';
      $('share').textContent=o.total_ridership&&o.komuter_ridership!=null?(100*o.komuter_ridership/o.total_ridership).toFixed(2)+'% share':'No data';
      spark('networkSpark',o.trends?.network);
      spark('lineSpark',o.trends?.komuter);
    }
    $('counts').innerHTML=Object.entries({entities:'Entities',facts:'Facts',incidents:'Incidents',audit_records:'Audits'}).map(([k,n])=>'<div><strong>'+fmt(o.memory[k])+'</strong><small>'+n+'</small></div>').join('');
    $('models').textContent=(o.embedding_provider==='fastembed'?'FastEmbed':'Offline hash')+' · '+o.embedding_dim+'d';
    $('models').title=o.embedding_provider==='fastembed'?o.embedding_model:'Hash fallback';
    $('askModel').textContent=o.llm_model;
    $('askModel').title=o.model_configured?'Configured':'Unavailable';
    $('services').title='Updated '+new Date(o.refreshed_at).toLocaleTimeString('en-GB',{timeZone:'Asia/Kuala_Lumpur'})+' MYT';
    if(!o.datasets){notify('Datasets unavailable.');return}

    const od=o.datasets.ridership_od_komuter;
    if(!initialized){
      setup(o,date=>{location.hash='live';selectDate(date)});
      if(current()==='analytics')refreshChart();
      initialized=true;
    }
    if(!range||range.end_date!==od.end_date||range.start_date!==od.start_date){
      const end=od.end_date<o.latest_date?od.end_date:o.latest_date;
      const start=od.start_date>offset(end,-89)?od.start_date:offset(end,-89);
      const next=await api('ridership/anomalies?'+new URLSearchParams({start,end,mode:'rail_komuter'}));
      flags=next.anomalies.sort((a,b)=>a.deviation_pct-b.deviation_pct);
      range=od;
      $('date').min=od.start_date;$('date').max=od.end_date;
      if(!day)selectDate(end);
      listFlags();
    }
  }catch(e){
    $('liveState').textContent='ALERT';$('liveState').classList.remove('ok');notify(e.message);
  }finally{overviewBusy=false}
}
function listFlags(){
  const shown=flags.filter(f=>level==='all'||f.severity===level);
  $('flagCount').textContent=shown.length;
  $('alerts').innerHTML=shown.map(f=>'<button class="alertRow '+(day===f.date?'current':'')+'" data-day="'+esc(f.date)+'" title="'+esc(f.severity+' · Z '+fmt(f.z_score))+'"><i class="dot '+esc(f.severity)+'"></i><span>'+dateLabel(f.date)+'</span><span>'+fmt(f.observed_value)+'</span><b>'+pct(f.deviation_pct)+'</b></button>').join('')||empty('No flagged days');
}
function expand(id,open){
  const panel=$(id);
  panel.classList.toggle('collapsed',!open);
  panel.querySelector('button.toggle').setAttribute('aria-expanded',String(open));
}
for(const id of ['left','right']){
  $(id).querySelector('.toggle').onclick=()=>{
    const open=$(id).classList.contains('collapsed');
    if(small.matches)expand(id==='left'?'right':'left',false);
    expand(id,open);
  };
  if(small.matches)expand(id,false);
}
small.onchange=()=>{for(const id of ['left','right'])expand(id,!small.matches)};
$('severities').onclick=e=>{
  if(e.target.dataset.level){level=e.target.dataset.level;selected('severities',e.target);listFlags()}
};
$('alerts').onclick=e=>{
  const day=e.target.closest('[data-day]')?.dataset.day;
  if(day){selectDate(day);if(small.matches)expand('left',false)}
};
$('date').onchange=()=>{if($('date').checkValidity())selectDate($('date').value)};
function applyDaySnapshot(snap){
  if(!snap)return;
  if(!snap.available){
    animate('total',null);animate('ktm',null);
    $('published').textContent=snap.date+' · Headline pending';
    $('share').textContent='OD only';
    $('dayFlag').textContent='';
    spark('networkSpark',[]);spark('lineSpark',[]);
    return;
  }
  animate('total',snap.total_ridership);
  animate('ktm',snap.komuter_ridership);
  const dod=snap.network_change_pct==null?'':' · '+pct(snap.network_change_pct)+' DoD';
  $('published').textContent=snap.date+dod;
  const dev=snap.komuter_deviation_pct==null
    ?(snap.komuter_share_pct!=null?snap.komuter_share_pct.toFixed(2)+'% share':'No baseline')
    :pct(snap.komuter_deviation_pct)+' vs 28d · '+(snap.komuter_share_pct!=null?snap.komuter_share_pct.toFixed(2)+'%':'');
  $('share').textContent=dev;
  $('share').classList.toggle('blocked',snap.komuter_deviation_pct!=null&&snap.komuter_deviation_pct<=-15);
  $('dayFlag').textContent=snap.flag?dateLabel(snap.date)+' · '+snap.flag.severity.toUpperCase()+' ('+pct(snap.flag.deviation_pct)+')':'Selected day normal';
  spark('networkSpark',snap.trends?.network);
  spark('lineSpark',snap.trends?.komuter);
}
async function selectDate(date){
  const id=++seq;
  day=date;$('date').value=date;highlight=null;
  setFocusDate(date);
  listFlags();notify();
  $('stage').classList.add('loading');
  try{
    const [result,snap]=await Promise.all([
      api('ridership/od-frames?date='+encodeURIComponent(date)),
      api('ridership/day-snapshot?date='+encodeURIComponent(date)).catch(()=>null),
    ]);
    if(id!==seq)return;
    data=result;
    applyDaySnapshot(snap);
    twin?.load(data);
    $('names').replaceChildren(...names().sort().map(n=>new Option(n,n)));
    if(!data.total)notify('No Komuter trips · '+date);
    choose(names().includes(station)?station:'',false);
  }catch(err){
    if(id===seq){
      day=data?.date||'';$('date').value=day;listFlags();notify(err.message);
    }
  }finally{if(id===seq)$('stage').classList.remove('loading')}
}
function choose(name,focus=true){
  if(!data)return;
  const match=names().find(n=>n.toLowerCase()===name.trim().toLowerCase());
  if(name.trim()&&!match){notify('Station unavailable');return}
  station=match||'';highlight=null;
  $('station').value=station;
  const ranked=names().sort((a,b)=>data.station_totals[b]-data.station_totals[a]);
  const picks=['',...new Set(['KL Sentral',...ranked].filter(n=>ranked.includes(n)))].slice(0,3);
  $('ranks').innerHTML=picks.map(n=>'<button data-station="'+esc(n)+'" class="'+(n===station?'selected':'')+'" title="'+fmt(n?data.station_totals[n]:data.total)+' trips">'+esc(n||'All')+'</button>').join('');
  const values=data.hourly_frames.map(count),max=Math.max(...values,1);
  $('hours').innerHTML=values.map((v,i)=>'<button data-hour="'+i+'" title="'+data.hourly_frames[i].time+' · '+fmt(v)+'" aria-label="'+i+' hours, '+fmt(v)+' trips"><i style="height:'+Math.max(4,v*100/max)+'%"></i></button>').join('');
  if(focus){
    notify();twin?.move(station||'City');
    selected('views',document.querySelector('[data-camera="'+(station==='KL Sentral'?station:station?'':'City')+'"]'));
    if(small.matches)expand('left',false);
    expand('right',true);
  }
  drawHour();
}
function drawHour(){
  const frame=today();
  $('scrub').value=hour;
  $('scrub').style.setProperty('--progress',hour/23*100+'%');
  $('time').textContent=String(hour).padStart(2,'0')+':00';
  $('zenTime').textContent=$('time').textContent;
  if(!frame)return;
  $('volume').textContent=fmt(frame.total)+' trips';
  $('hourLabel').textContent=frame.time;
  $('stationTrips').textContent=fmt(count(frame));
  selected('hours',$('hours').children[hour]);
  const list=routes();
  $('corridors').innerHTML=list.slice(0,5).map((c,i)=>'<button data-route="'+i+'" class="flow '+(highlight===c?'selected':'')+'"><span>'+esc(c.origin)+' → '+esc(c.destination)+'</span><b>'+fmt(c.ridership)+'</b>'+bar(c.ridership/list[0].ridership)+'</button>').join('')||empty('No trips');
  if(twin)twin.setFrame(frame,station,list,highlight,flags.some(f=>f.date===day));
  else if(!$('fallback').hidden)drawMap();
}
function switchHour(h){hour=h;highlight=null;drawHour()}
$('stations').onsubmit=e=>{e.preventDefault();choose($('station').value)};
$('station').onchange=()=>choose($('station').value);
$('station').onsearch=()=>choose($('station').value);
$('ranks').onclick=e=>{if(e.target.dataset.station!=null)choose(e.target.dataset.station)};
$('corridors').onclick=e=>{
  const b=e.target.closest('[data-route]');if(!b)return;
  const route=routes()[b.dataset.route];highlight=highlight===route?null:route;drawHour();
  twin?.move(highlight||station||'City');
  selected('views',null);
};
$('hours').onclick=e=>{const b=e.target.closest('[data-hour]');if(b)switchHour(+b.dataset.hour)};
$('scrub').oninput=e=>switchHour(+e.target.value);
function play(on){
  clearInterval(timer);playing=on;
  if(on)timer=setInterval(()=>switchHour((hour+1)%24),2000/speed);
  const sym=on?'Ⅱ':'▶',lbl=on?'Pause':'Play';
  for(const id of ['play','zenPlay']){$(id).textContent=sym;$(id).setAttribute('aria-label',lbl)}
}
function setZen(on){
  const active=Boolean(on)&&current()==='live';
  document.body.classList.toggle('zen3d',active);
  $('zenToggle').ariaPressed=String(active);
  $('zenRestore').hidden=!active;
  setTimeout(()=>window.dispatchEvent(new Event('resize')),260);
}
$('play').onclick=()=>play(!playing);
$('zenPlay').onclick=()=>play(!playing);
$('zenExit').onclick=()=>setZen(false);
$('speed').onclick=()=>{speed=speed===4?1:speed*2;$('speed').textContent=speed+'x';play(playing)};
$('views').onclick=e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.id==='zenToggle'){setZen(!document.body.classList.contains('zen3d'));return}
  if(b.id==='orbit'){
    b.ariaPressed=String(b.ariaPressed!=='true');twin?.orbit(b.ariaPressed==='true');return;
  }
  selected('views',b);
  if(b.dataset.camera==='KL Sentral')choose('KL Sentral');
  else {choose('',false);twin?.move(b.dataset.camera)}
};
document.addEventListener('keydown',e=>{
  if(e.key.toLowerCase()==='h'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&current()==='live'&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName||'')){
    setZen(!document.body.classList.contains('zen3d'));
  }
});

function drawMap(){
  const pt=n=>[data.coordinates[n].x,data.coordinates[n].z];
  const tracks=data.lines.map(line=>'<polyline points="'+line.map(p=>p.join(',')).join(' ')+'" fill="none" stroke="#0cb390" stroke-width=".15"/>');
  const arcs=routes().map(r=>{
    const [x,y]=pt(r.origin),[a,b]=pt(r.destination);
    return '<path d="M'+x+' '+y+' Q'+(x+a)/2+' '+(Math.min(y,b)-4)+' '+a+' '+b+'" fill="none" stroke="'+(r===highlight?'#fb4258':'#1070ff')+'" stroke-width=".11"/>';
  });
  const dots=names().map(n=>'<circle data-station="'+esc(n)+'" cx="'+pt(n)[0]+'" cy="'+pt(n)[1]+'" r="'+(.21+Math.sqrt(today().stations[n])*.016)+'" fill="'+(n===station?'#ff4a55':'#1268dc')+'"><title>'+esc(n)+' · '+fmt(today().stations[n])+'</title></circle>');
  $('fallback').innerHTML='<svg viewBox="-28 -19 53 38">'+[...tracks,...arcs,...dots].join('')+'</svg>';
}
async function startTwin(){
  try{
    const {createTwin}=await import('./city.js');
    twin=createTwin($('city'),$('tooltip'),choose);
    twin.visible(current()==='live');
    if(data){twin.load(data);drawHour()}
  }catch{
    twin=null;
    $('city').hidden=true;$('fallback').hidden=false;
    $('fallback').onclick=e=>{if(e.target.dataset.station)choose(e.target.dataset.station)};
    $('orbit').disabled=true;
    notify('WebGL unavailable · 2D map');
    if(data)drawMap();
  }
}
$('healthButton').onclick=()=>{
  const open=$('health').classList.toggle('open');
  $('healthButton').setAttribute('aria-expanded',String(open));
};
document.addEventListener('click',e=>{
  if(!e.target.closest('#health')){
    $('health').classList.remove('open');
    $('healthButton').setAttribute('aria-expanded','false');
  }
});
window.addEventListener('hashchange',view);
view();startTwin();overview();
setInterval(()=>{if(!document.hidden)overview()},30000);
