import {$,api,current,dateLabel,labels,notify,offset,selected} from './shared.js';

const colors=['#1067f4','#00a78c','#844bf9','#ef871a','#0098bd','#c72b7d','#213784','#65832a','#d44e18','#634e90','#907418','#258857','#3772ab','#7b5761'];
let chart,seq=0,series=[],jump,focusedDay='';
const checked=id=>$(id).ariaPressed==='true';
const chosen=()=>[...$('modes').querySelectorAll('button[aria-pressed=true]')];

export function setFocusDate(date){
  if(!date)return;
  focusedDay=date;
  const start=$('start'),end=$('end');
  if(start?.value&&end?.value&&(date<start.value||date>end.value)){
    const max=end.max||date;
    const newEnd=date>max?max:offset(date,15)>max?max:offset(date,15);
    end.value=newEnd;
    start.value=offset(newEnd,-59)<start.min?start.min:offset(newEnd,-59);
  }
  if(current()==='analytics'&&chart)refreshChart();
}

export function setup(o,onDate){
  jump=onDate;
  for(const input of [$('start'),$('end')]){
    input.min=o.datasets.ridership_headline.start_date;input.max=o.latest_date;
    input.onchange=()=>{selected('presets',null);refreshChart()};
  }
  $('end').value=o.latest_date;
  $('start').value=offset(o.latest_date,-59);
  const priority=['rail_komuter','rail_mrt_kajang','rail_lrt_kj','bus_rkl'];
  const modes=[...new Set([...priority,...o.modes])].filter(m=>o.modes.includes(m));
  modes.forEach((mode,i)=>{
    const b=document.createElement('button');
    b.textContent=labels[mode]||mode.replaceAll('_',' ');
    b.dataset.mode=mode;b.ariaPressed=String(i<2);
    b.style.setProperty('--line',colors[i%colors.length]);
    b.onclick=()=>{
      if(chosen().length===1&&b.ariaPressed==='true')return;
      b.ariaPressed=String(b.ariaPressed!=='true');refreshChart();
    };
    $('modes').append(b);
  });
  $('presets').onclick=e=>{
    if(!e.target.dataset.days)return;
    selected('presets',e.target);
    $('start').value=offset($('end').value||$('end').max,1-Number(e.target.dataset.days));
    refreshChart();
  };
  for(const id of ['baseline','anomalies'])$(id).onclick=()=>{
    $(id).ariaPressed=String(!checked(id));if(chart)draw();
  };
}
export async function refreshChart(){
  if(!jump||current()!=='analytics')return;
  const start=$('start').value,end=$('end').value;
  const id=++seq;
  if(!start||!end||end<start||Date.parse(end)-Date.parse(start)>366*86400000){
    chart?.hideLoading();notify('Select a valid range up to 367 days.');return;
  }
  notify();
  if(!chart){
    chart=window.echarts.init($('trend'));
    new ResizeObserver(()=>{if($('trend').clientWidth)chart.resize()}).observe($('trend'));
    chart.on('click',p=>{if(p.componentType==='series'&&Array.isArray(p.value))jump(p.value[0])});
  }
  chart.resize();chart.showLoading({text:'',maskColor:'rgba(255,255,255,.32)'});
  try{
    const rows=await Promise.all(chosen().map(async button=>{
      const query=new URLSearchParams({start,end,mode:button.dataset.mode});
      const [line,alerts]=await Promise.all(['series','anomalies'].map(k=>api('ridership/'+k+'?'+query)));
      return {name:button.textContent,color:button.style.getPropertyValue('--line'),points:line.series,flags:alerts.anomalies};
    }));
    if(id!==seq)return;
    series=rows;draw();
  }catch(err){if(id===seq){chart.clear();notify(err.message)}}
  finally{if(id===seq)chart.hideLoading()}
}
function draw(){
  const lines=[];
  const dates=series[0]?.points.map(p=>p.date)||[];
  const mark=focusedDay&&dates.includes(focusedDay)?{
    symbol:['none','none'],silent:true,
    lineStyle:{color:'#0964e8',width:1.8,type:'dashed'},
    label:{formatter:'Selected · '+dateLabel(focusedDay),backgroundColor:'#0964e8',color:'#fff',padding:[4,8],borderRadius:8,fontSize:11},
    data:[{xAxis:focusedDay}],
  }:undefined;
  for(const [idx,{name,color,points,flags}] of series.entries()){
    lines.push({type:'line',name,color,smooth:.16,symbol:'circle',symbolSize:5,lineStyle:{width:2.6},
      emphasis:{focus:'series'},data:points.map(p=>[p.date,p.ridership]),
      markLine:idx===0?mark:undefined,
      areaStyle:{color:new window.echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:color+'32'},{offset:1,color:color+'02'}])}});
    if(checked('baseline'))lines.push({type:'line',name:name+' · 28D',symbol:'none',color,
      lineStyle:{width:1.6,type:'dashed',opacity:.62},data:points.map(p=>[p.date,p.baseline])});
    if(checked('anomalies'))lines.push({type:'effectScatter',name:name+' · Anomaly',color:'#ec3659',
      rippleEffect:{scale:2.7,period:3},symbolSize:9,z:5,tooltip:{show:false},
      data:flags.map(f=>[f.date,f.observed_value])});
  }
  chart.setOption({
    textStyle:{fontFamily:'system-ui',color:'#445679'},
    grid:{left:6,right:20,bottom:74,top:26,containLabel:true},
    xAxis:{type:'category',data:series[0]?.points.map(p=>p.date),axisLabel:{formatter:dateLabel,hideOverlap:true},
      axisTick:{show:false},axisLine:{lineStyle:{color:'#c8d6ea'}}},
    yAxis:{type:'value',splitLine:{lineStyle:{color:'#89a2bf33'}},axisLabel:{formatter:n=>n>=1000?n/1000+'k':n}},
    tooltip:{trigger:'axis',confine:true,renderMode:'richText',backgroundColor:'#142949',borderWidth:0,
      textStyle:{color:'#fff'},padding:14},
    dataZoom:[{type:'inside'},{type:'slider',height:28,bottom:10,fillerColor:'rgba(24,123,255,.16)',borderColor:'#abc5dd'}],
    series:lines
  },true);
}
