import {$,api,empty,esc,fmt,notify} from './shared.js';

let catalog=null,selectedKind='',selectedKey='',resTab='visual',toolTab='visual',lastRes=null,lastCall=null;

function schemaRows(schema={}){
  const props=schema.properties||{};
  const req=new Set(schema.required||[]);
  const keys=Object.keys(props);
  if(!keys.length)return '<div class="empty">No parameters</div>';
  return '<div class="schemaGrid">'+keys.map(k=>{
    const p=props[k]||{};
    const type=p.type||(p.anyOf?p.anyOf.map(x=>x.type).filter(Boolean).join(' | '):'any');
    return '<div class="schemaItem"><b>'+esc(k)+(req.has(k)?'<i>*</i>':'')+'</b><span>'+esc(type)+'</span></div>';
  }).join('')+'</div>';
}

function renderResourceVisual(uri,content){
  if(!content||typeof content!=='object')return '<pre>'+esc(String(content))+'</pre>';
  if(uri.endsWith('/datasets')&&content.datasets){
    const cards=Object.entries(content.datasets).map(([name,m])=>
      '<div class="mcpCard"><div class="heading"><b>'+esc(name)+'</b><span class="badge ok">'+esc(m.license||'CC BY 4.0')+'</span></div>'+
      '<div class="kv"><span>Coverage</span><b>'+esc(m.start_date)+' → '+esc(m.end_date)+'</b></div>'+
      '<div class="kv"><span>Raw / Clean</span><b>'+fmt(m.raw_rows)+' / '+fmt(m.final_rows)+'</b></div>'+
      '<div class="kv"><span>Duplicates / Invalid</span><b>'+fmt(m.duplicate_rows)+' / '+fmt(m.invalid_rows)+'</b></div>'+
      '<div class="kv"><span>Fields</span><b>'+esc((m.fields||[]).length)+' columns</b></div></div>'
    ).join('');
    const dict=Object.entries(content.dictionary||{}).map(([k,v])=>'<div class="kv"><code>'+esc(k)+'</code><span>'+esc(v)+'</span></div>').join('');
    return '<div class="mcpCards">'+cards+'</div><div class="mcpCard"><h3>Field Dictionary</h3>'+dict+'</div>';
  }
  if(uri.endsWith('/memory')&&content.transitions){
    const flows=Object.entries(content.transitions).map(([from,to])=>
      '<div class="kv"><span class="badge">'+esc(from)+'</span><b>'+(to.length?to.map(esc).join(' · '):'Terminal')+'</b></div>'
    ).join('');
    return '<div class="mcpCards"><div class="mcpCard"><h3>Hybrid Retrieval</h3>'+
      '<div class="kv"><span>Engine</span><b>'+esc(content.search)+'</b></div>'+
      '<div class="kv"><span>RRF k</span><b>'+esc(content.rrf_k)+'</b></div>'+
      '<div class="kv"><span>Dedup Threshold</span><b>'+esc(content.similarity_threshold)+'</b></div></div>'+
      '<div class="mcpCard"><h3>State Machine</h3>'+flows+'</div></div>';
  }
  return '<pre>'+esc(JSON.stringify(content,null,2))+'</pre>';
}

function renderToolVisual(tool,data){
  const res=data.response;
  if(!res||typeof res!=='object')return '<pre>'+esc(String(res))+'</pre>';
  if(tool==='detect_ridership_anomalies'&&Array.isArray(res.anomalies)){
    if(!res.anomalies.length)return empty('No anomalies detected in window.');
    return '<div class="tableScroll"><table><thead><tr><th>Date</th><th>Mode</th><th>Observed</th><th>Baseline</th><th>Delta</th><th>Severity</th></tr></thead><tbody>'+
      res.anomalies.map(a=>'<tr><td><b>'+esc(a.date)+'</b></td><td>'+esc(a.mode)+'</td><td>'+fmt(a.observed_value)+'</td><td>'+fmt(a.baseline_value)+'</td><td class="'+(a.deviation_pct<0?'blocked':'')+'">'+esc(a.deviation_pct)+'%</td><td><span class="badge">'+esc(a.severity)+'</span></td></tr>').join('')+
      '</tbody></table></div>';
  }
  if(tool==='get_ridership_summary'){
    return '<div class="mcpCards"><div class="mcpCard"><h3>Volume Summary</h3>'+
      '<div class="kv"><span>Total Trips</span><b>'+fmt(res.total)+'</b></div>'+
      '<div class="kv"><span>Daily Mean</span><b>'+fmt(res.daily_mean)+'</b></div>'+
      '<div class="kv"><span>Prior Change</span><b>'+(res.change_pct==null?'—':res.change_pct+'%')+'</b></div>'+
      '<div class="kv"><span>Peak / Low Date</span><b>'+esc(res.max_date)+' / '+esc(res.min_date)+'</b></div></div></div>';
  }
  if(tool==='drilldown_komuter_od'&&Array.isArray(res.corridors)){
    return '<div class="mcpCards"><div class="mcpCard"><h3>Top Corridors · '+fmt(res.total)+' trips</h3>'+
      res.corridors.map(c=>'<div class="kv"><span>'+esc(c.origin)+' → '+esc(c.destination)+'</span><b>'+fmt(c.ridership)+'</b></div>').join('')+'</div>'+
      '<div class="mcpCard"><h3>Peak Hours</h3>'+
      (res.peak_hours||[]).slice(0,5).map(h=>'<div class="kv"><span>'+esc(h.time)+'</span><b>'+fmt(h.ridership)+'</b></div>').join('')+'</div></div>';
  }
  if(tool==='agentic_clean_records'&&Array.isArray(res.decisions)){
    return '<div class="tableScroll"><table><thead><tr><th>#</th><th>Decision</th><th>Engine</th><th>Repaired</th><th>Reasoning</th></tr></thead><tbody>'+
      res.decisions.map(d=>{
        const rep=d.repaired?d.repaired.origin+' → '+d.repaired.destination+' ('+d.repaired.time+', '+fmt(d.repaired.ridership)+')':'—';
        return '<tr><td>'+esc(d.row_index)+'</td><td><span class="badge">'+esc(d.decision)+'</span></td><td>'+esc(d.engine)+'</td><td><b>'+esc(rep)+'</b></td><td>'+esc(d.reasoning)+'</td></tr>';
      }).join('')+'</tbody></table></div>';
  }
  if(tool==='sync_and_clean_datasets'){
    const changed=(res.changed_datasets||[]).join(', ')||'None';
    return '<div class="mcpCards"><div class="mcpCard"><h3>Upstream Sync Status</h3>'+
      '<div class="kv"><span>Status</span><b>'+esc(res.status)+'</b></div>'+
      '<div class="kv"><span>Trigger</span><b>'+esc(res.trigger)+'</b></div>'+
      '<div class="kv"><span>Changed Datasets</span><b>'+esc(changed)+'</b></div>'+
      '<div class="kv"><span>OD Year</span><b>'+esc(res.resolved_year)+'</b></div>'+
      '<div class="kv"><span>Checked At</span><b>'+esc(res.last_checked_at)+'</b></div></div></div>';
  }
  if(tool==='search_ops_memory'&&Array.isArray(res.results)){
    if(!res.results.length)return empty('No memory hits.');
    return '<div class="mcpCards">'+res.results.map(r=>
      '<div class="mcpCard"><div class="heading"><b>'+esc(r.title||r.canonical_name||r.fact_key)+'</b><span class="badge">'+esc(r.memory_type)+'</span></div>'+
      '<div class="kv"><span>RRF / Cosine / FTS</span><b>'+Number(r.rrf_score).toFixed(4)+' / '+Number(r.vector_score).toFixed(4)+' / '+Number(r.fts_score).toFixed(4)+'</b></div></div>'
    ).join('')+'</div>';
  }
  return '<pre>'+esc(JSON.stringify(res,null,2))+'</pre>';
}

function drawOutput(){
  const out=$('mcpOutput');
  if(selectedKind==='resource'){
    if(!lastRes){out.innerHTML=empty('Loading MCP resource…');return}
    out.innerHTML='<div class="mcpMeta"><span class="badge ok">'+esc(lastRes.protocol)+'</span><span class="badge">'+esc(lastRes.elapsed_ms)+' ms</span>'+
      '<div class="seg mcpTab"><button data-rtab="visual" class="'+(resTab==='visual'?'selected':'')+'">Structured</button><button data-rtab="raw" class="'+(resTab==='raw'?'selected':'')+'">Raw JSON</button></div></div>'+
      (resTab==='visual'?renderResourceVisual(lastRes.uri,lastRes.content):'<pre>'+esc(JSON.stringify(lastRes,null,2))+'</pre>');
    return;
  }
  if(!lastCall){out.innerHTML=empty('Click Execute via MCP to run live JSON-RPC call.');return}
  if(lastCall.blocked){
    out.innerHTML='<div class="verdictBar blocked"><b>HTTP 403</b><span>'+esc(lastCall.error)+'</span></div>'+
      '<pre>'+esc(JSON.stringify(lastCall,null,2))+'</pre>';
    return;
  }
  out.innerHTML='<div class="mcpMeta"><span class="badge '+(lastCall.is_error?'warn':'ok')+'">'+esc(lastCall.protocol)+'</span><span class="badge">'+esc(lastCall.elapsed_ms)+' ms</span>'+
    '<div class="seg mcpTab"><button data-ttab="visual" class="'+(toolTab==='visual'?'selected':'')+'">Result</button><button data-ttab="raw" class="'+(toolTab==='raw'?'selected':'')+'">Protocol Frame</button></div></div>'+
    (toolTab==='visual'?renderToolVisual(lastCall.tool,lastCall):'<pre>'+esc(JSON.stringify({request:lastCall.request,response:lastCall.response},null,2))+'</pre>');
}

async function selectResource(uri){
  selectedKind='resource';selectedKey=uri;lastRes=null;lastCall=null;
  renderCatalog();
  const r=catalog.resources.find(x=>x.uri===uri);
  $('mcpHead').innerHTML='<div class="heading"><h2>'+esc(uri)+'</h2><span class="badge ok">RESOURCE</span></div>';
  $('mcpEditor').hidden=true;
  drawOutput();
  try{
    lastRes=await api('mcp/resource?uri='+encodeURIComponent(uri));
    if(selectedKind==='resource'&&selectedKey===uri)drawOutput();
  }catch(e){$('mcpOutput').innerHTML=empty(e.message)}
}

function selectTool(name){
  selectedKind='tool';selectedKey=name;lastCall=null;lastRes=null;
  renderCatalog();
  const t=catalog.tools.find(x=>x.name===name);
  const locked=t.access!=='read';
  $('mcpHead').innerHTML='<div class="heading"><h2>'+esc(t.name)+'</h2><span class="badge '+(locked?'locked':'ok')+'">'+(locked?'WRITE · LOCKED':'READ TOOL')+'</span></div>'+
    schemaRows(t.input_schema);
  $('mcpEditor').hidden=false;
  $('mcpArgs').value=JSON.stringify(t.example||{},null,2);
  $('mcpRun').textContent=locked?'Test Write Guard':'Execute via MCP';
  $('mcpRun').className=locked?'soft':'primary';
  drawOutput();
}

function renderCatalog(){
  if(!catalog)return;
  $('mcpResources').innerHTML=catalog.resources.map(r=>
    '<button class="mcpItem '+(selectedKind==='resource'&&selectedKey===r.uri?'current':'')+'" data-res="'+esc(r.uri)+'"><span>'+esc(r.uri.replace('cityops://schema/','schema/'))+'</span><i class="pill ok">URI</i></button>'
  ).join('');
  $('mcpTools').innerHTML=catalog.tools.map(t=>
    '<button class="mcpItem '+(selectedKind==='tool'&&selectedKey===t.name?'current':'')+'" data-tool="'+esc(t.name)+'"><span>'+esc(t.name)+'</span><i class="pill '+(t.access==='read'?'ok':'locked')+'">'+(t.access==='read'?'READ':'LOCK')+'</i></button>'
  ).join('');
}

export async function readMCP(force=false){
  if(catalog&&!force)return;
  $('mcpStats').innerHTML='<span class="badge">Handshaking…</span>';
  try{
    catalog=await api('mcp/inspect');
    $('mcpStats').innerHTML=
      '<span class="badge ok">FastMCP · Streamable HTTP</span>'+
      '<span class="badge">'+fmt(catalog.tool_count)+' Tools · '+fmt(catalog.resource_count)+' Resources</span>'+
      '<span class="badge">'+esc(catalog.handshake_ms)+' ms</span>'+
      '<span class="badge ok">0 Destructive</span>';
    renderCatalog();
    if(!selectedKey){
      selectTool('detect_ridership_anomalies');
      await runTool();
    }
  }catch(e){
    $('mcpStats').innerHTML='<span class="badge locked">MCP Offline</span>';
    notify(e.message);
  }
}

async function runTool(){
  if(selectedKind!=='tool'||!selectedKey)return;
  const btn=$('mcpRun');
  btn.disabled=true;
  $('mcpOutput').innerHTML=empty('Calling MCP server…');
  try{
    const parsed=JSON.parse($('mcpArgs').value||'{}');
    const r=await fetch('/api/mcp/call',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({tool:selectedKey,arguments:parsed}),
    });
    const body=await r.json();
    lastCall=r.status===403?body:(r.ok?body:{tool:selectedKey,protocol:'MCP JSON-RPC 2.0',elapsed_ms:0,is_error:true,request:{tool:selectedKey,arguments:parsed},response:body});
    drawOutput();
  }catch(e){
    $('mcpOutput').innerHTML=empty(e.message);
  }finally{btn.disabled=false}
}

$('mcpResources').onclick=e=>{const b=e.target.closest('[data-res]');if(b)selectResource(b.dataset.res)};
$('mcpTools').onclick=e=>{const b=e.target.closest('[data-tool]');if(b)selectTool(b.dataset.tool)};
$('mcpRun').onclick=runTool;
$('mcpReset').onclick=()=>{
  const t=catalog?.tools.find(x=>x.name===selectedKey);
  if(t)$('mcpArgs').value=JSON.stringify(t.example||{},null,2);
};
$('mcpRefresh').onclick=()=>{catalog=null;readMCP(true)};
$('mcpOutput').onclick=e=>{
  if(e.target.dataset.rtab){resTab=e.target.dataset.rtab;drawOutput()}
  if(e.target.dataset.ttab){toolTab=e.target.dataset.ttab;drawOutput()}
};
