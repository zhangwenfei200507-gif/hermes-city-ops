import {$,api,empty,esc,fmt,notify,selected} from './shared.js';

let report=null,mode='ridership_od_komuter';

function renderLedger(datasets){
  const rows=Object.entries(datasets||{}).map(([name,m])=>
    '<tr>'+
      '<td><b>'+esc(name)+'</b><small>'+esc((m.fields||[]).length)+' columns</small></td>'+
      '<td>'+esc(m.start_date)+' → '+esc(m.end_date)+'</td>'+
      '<td>'+fmt(m.raw_rows)+'</td>'+
      '<td>'+fmt(m.window_rows)+'</td>'+
      '<td><b>'+fmt(m.final_rows)+'</b></td>'+
      '<td class="'+(m.invalid_rows?'high':'')+'">'+fmt(m.invalid_rows)+'</td>'+
      '<td>'+fmt(m.duplicate_rows)+'</td>'+
      '<td>'+fmt(m.missing_cells_handled)+'</td>'+
      '<td>'+fmt(m.injection_rows??0)+'</td>'+
      '<td><a class="extLink" href="'+esc(m.catalogue)+'" target="_blank" rel="noopener">data.gov.my ↗</a></td>'+
    '</tr>'
  ).join('');
  $('pipeLedger').innerHTML=rows
    ?'<table><thead><tr><th>Dataset</th><th>Coverage</th><th>Raw</th><th>Window</th><th>Clean</th><th>Invalid Dropped</th><th>Duplicates</th><th>Nulls Kept</th><th>Injections</th><th>Source</th></tr></thead><tbody>'+rows+'</tbody></table>'
    :empty('Quality report unavailable.');
}

function renderRules(invariants){
  $('pipeRules').innerHTML=invariants?.length
    ?'<table><thead><tr><th>Rule</th><th>Scope</th><th>Behavior</th></tr></thead><tbody>'+
      invariants.map(r=>'<tr><td><code>'+esc(r.id)+'</code></td><td>'+esc(r.scope)+'</td><td>'+esc(r.rule)+'</td></tr>').join('')+
      '</tbody></table>'
    :empty('No rules loaded.');
}

function decisionClass(d=''){
  if(d==='REPAIR_ACCEPT')return 'ok';
  if(d==='DUPLICATE_NOOP')return 'warn';
  if(d==='QUARANTINE_INJECTION'||d==='FLAG_CONFLICT')return 'locked';
  return '';
}

function engineLabel(eng=''){
  if(eng==='agentic_llm')return 'Agentic LLM';
  if(eng==='symbolic_fast_path')return 'Fast Path';
  if(eng==='symbolic_fallback')return 'Symbolic';
  return eng;
}

function renderDecisionsHistory(items){
  const list=items||[];
  $('pipeDecCount').textContent=fmt(list.length);
  if(!list.length){
    $('pipeDecisions').innerHTML=empty('No agentic decisions logged yet. Run Agentic mode to record lineage.');
    return;
  }
  $('pipeDecisions').innerHTML='<table><thead><tr><th>Time (MYT)</th><th>Decision</th><th>Engine</th><th>Raw Input</th><th>Normalized Output</th><th>Reasoning</th></tr></thead><tbody>'+
    list.map(d=>{
      const rep=d.repaired_row?d.repaired_row.origin+' → '+d.repaired_row.destination+' ('+d.repaired_row.time+', '+fmt(d.repaired_row.ridership)+')':'—';
      return '<tr>'+
        '<td class="nowrap">'+esc(new Date(d.created_at).toLocaleTimeString('en-GB',{timeZone:'Asia/Kuala_Lumpur'}))+'</td>'+
        '<td class="nowrap"><span class="badge '+decisionClass(d.decision)+'">'+esc(d.decision)+'</span></td>'+
        '<td class="nowrap">'+esc(engineLabel(d.engine))+'<small>'+esc(d.model)+(d.repair_attempts?' · '+d.repair_attempts+' retry':'')+'</small></td>'+
        '<td><small>'+esc(d.raw_preview)+'</small></td>'+
        '<td><b>'+esc(rep)+'</b></td>'+
        '<td>'+esc(d.reasoning)+'</td>'+
      '</tr>';
    }).join('')+'</tbody></table>';
}

function loadSample(){
  const sample=mode==='agentic_od'
    ?(report?.agentic_sample||[])
    :(report?.samples?.[mode]||[]);
  $('pipeInput').value=JSON.stringify(sample,null,2);
  $('pipeHint').textContent=mode==='agentic_od'
    ?'Symbolic fast path + Golden Station Ontology + 3-round physics self-correction via MCP (0 Parquet modified).'
    :'Deterministic symbolic fast path in memory. Zero Parquet files modified.';
}

async function runCleaner(){
  const btn=$('pipeRun');
  btn.disabled=true;
  $('pipeSummary').innerHTML='<span class="model">'+(mode==='agentic_od'?'Running Neuro-Symbolic Agent via MCP…':'Running symbolic cleaner…')+'</span>';
  try{
    const rows=JSON.parse($('pipeInput').value||'[]');
    if(!Array.isArray(rows)||!rows.length)throw new Error('Provide a non-empty JSON array of rows.');

    if(mode==='agentic_od'){
      const resp=await api('pipeline/agentic-dry-run',{dataset:'ridership_od_komuter',rows});
      const res=resp.result||{};
      const st=res.stats||{};
      const metrics=[
        ['Engine',res.model||'deterministic','ok'],
        ['Input',st.input_rows,''],
        ['Fast Path',st.fast_path_rows,''],
        ['Agentic',st.agentic_rows,'ok'],
        ['Repaired Kept',st.repaired_kept,'ok'],
        ['Dedup',st.duplicates_removed,st.duplicates_removed?'warn':''],
        ['Dropped',st.dropped_invalid,st.dropped_invalid?'locked':''],
        ['Injections',st.quarantined_injections,st.quarantined_injections?'locked':''],
        ['Self-Repairs',st.repair_attempts,''],
        ['Elapsed',res.elapsed_ms+' ms',''],
      ];
      $('pipeSummary').innerHTML=metrics.map(([k,v,cls])=>
        '<div class="statCell"><span>'+esc(k)+'</span><b class="'+cls+'">'+esc(typeof v==='number'?fmt(v):v)+'</b></div>'
      ).join('');
      const decs=res.decisions||[];
      $('pipeOutput').innerHTML=decs.length
        ?'<table><thead><tr><th>#</th><th>Decision</th><th>Engine</th><th>Normalized Output</th><th>Reasoning</th></tr></thead><tbody>'+
          decs.map(d=>{
            const rep=d.repaired?d.repaired.date+' '+d.repaired.time+' · '+d.repaired.origin+' → '+d.repaired.destination+' ('+fmt(d.repaired.ridership)+')':'—';
            return '<tr><td class="nowrap">'+esc(d.row_index)+'</td><td class="nowrap"><span class="badge '+decisionClass(d.decision)+'">'+esc(d.decision)+'</span></td>'+
              '<td class="nowrap">'+esc(engineLabel(d.engine))+'</td><td><b>'+esc(rep)+'</b></td><td>'+esc(d.reasoning)+'</td></tr>';
          }).join('')+'</tbody></table>'
        :empty('No decisions returned.');
      // Refresh persisted PostgreSQL audit ledger
      const latest=await api('pipeline/quality');
      report=latest;
      renderDecisionsHistory(latest.decisions_history);
      return;
    }

    const res=await api('pipeline/dry-run',{dataset:mode,rows});
    const st=res.stats||{};
    const metrics=[
      ['Input',res.input_rows,''],
      ['Kept',st.final_rows,'ok'],
      ['Invalid Dropped',st.invalid_rows,st.invalid_rows?'locked':''],
      ['Duplicates',st.duplicate_rows,st.duplicate_rows?'warn':''],
      ['Negatives',st.negative_cells,st.negative_cells?'locked':''],
      ['Nulls Handled',st.missing_cells_handled,''],
      ...(st.injection_rows!=null?[['Injections',st.injection_rows,st.injection_rows?'locked':'']]:[]),
      ['Elapsed',res.elapsed_ms+' ms',''],
    ];
    $('pipeSummary').innerHTML=metrics.map(([k,v,cls])=>
      '<div class="statCell"><span>'+esc(k)+'</span><b class="'+cls+'">'+esc(typeof v==='number'?fmt(v):v)+'</b></div>'
    ).join('');
    const cols=res.columns||[];
    const body=(res.cleaned_rows||[]).map(row=>
      '<tr>'+cols.map(c=>'<td>'+(row[c]==null?'<span class="nullVal">null</span>':esc(row[c]))+'</td>').join('')+'</tr>'
    ).join('');
    $('pipeOutput').innerHTML=body
      ?'<table><thead><tr>'+cols.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>'+body+'</tbody></table>'
      :empty('All input rows were rejected by schema invariants.');
  }catch(err){
    $('pipeSummary').innerHTML='';
    $('pipeOutput').innerHTML=empty(err.message);
  }finally{btn.disabled=false}
}

function renderSyncBadge(sync){
  const el=$('pipeSyncBadge');
  if(!sync){el.textContent='Auto-sync pending';el.className='badge';return}
  const checked=sync.last_checked_at
    ?new Date(sync.last_checked_at).toLocaleTimeString('en-GB',{timeZone:'Asia/Kuala_Lumpur'})+' MYT'
    :'—';
  const label=sync.status==='synced'
    ?'Auto-Sync: Synced · '+checked
    :sync.status==='update_available'
      ?'Update available · '+checked
      :'Auto-Sync: Every '+(sync.interval_hours||6)+'h · Up to date · '+checked;
  el.textContent=label;
  el.className='badge '+(sync.status==='update_available'?'warn':'ok');
}

export async function readPipeline(force=false){
  if(report&&!force)return;
  try{
    report=await api('pipeline/quality');
    $('pipeUpdated').textContent='Last cleaned '+new Date(report.updated_at).toLocaleString('en-GB',{timeZone:'Asia/Kuala_Lumpur'})+' MYT';
    renderSyncBadge(report.sync_state);
    renderLedger(report.datasets);
    renderRules(report.invariants);
    renderDecisionsHistory(report.decisions_history);
    if(!$('pipeInput').value.trim())loadSample();
    if(mode!=='agentic_od')await runCleaner();
  }catch(err){
    notify(err.message);
  }
}

$('pipeSyncNow').onclick=async()=>{
  const btn=$('pipeSyncNow');
  btn.disabled=true;
  notify('Checking storage.data.gov.my via MCP…');
  try{
    const res=await api('pipeline/sync',{check_only:false,force:false});
    const st=res.result?.status||'checked';
    const msg=st==='synced'
      ?'Upstream update detected & cleaned ('+res.elapsed_ms+' ms)'
      :'Upstream verified up to date via HTTP HEAD ('+res.elapsed_ms+' ms)';
    notify(msg);
    await readPipeline(true);
  }catch(err){
    notify(err.message);
  }finally{btn.disabled=false}
};

$('pipeMode').onclick=e=>{
  const ds=e.target.dataset.ds;
  if(!ds||ds===mode)return;
  mode=ds;
  selected('pipeMode',e.target);
  loadSample();
  if(mode==='agentic_od'){
    $('pipeSummary').innerHTML='';
    $('pipeOutput').innerHTML=empty('Click Run Cleaner to adjudicate this dirty batch with the Neuro-Symbolic Agent via MCP.');
  }else{
    runCleaner();
  }
};
$('pipeSample').onclick=()=>{loadSample();if(mode!=='agentic_od')runCleaner()};
$('pipeRun').onclick=()=>runCleaner();
$('pipeRefresh').onclick=()=>readPipeline(true);
