import * as T from './vendor/three.module.min.js';
import {OrbitControls} from './vendor/OrbitControls.js';
import {buildCity} from './architecture.js';

const V=T.Vector3;
const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
const palette=[0x00baa9,0x1267ff,0xff9a15,0xff3e5f];
const basic=(color,opacity=1)=>new T.MeshBasicMaterial({color,transparent:opacity<1,opacity,depthWrite:opacity===1});
const sphere=new T.SphereGeometry(.074,10,8);
function tube(parent,curve,width,color,alpha,steps=48){
  const mesh=new T.Mesh(new T.TubeGeometry(curve,steps,width,6,false),basic(color,alpha));
  parent.add(mesh);
  return mesh;
}
function clear(group){
  group.traverse(o=>{
    if(o.geometry && o.geometry!==sphere)o.geometry.dispose();
    o.material?.dispose();
  });
  group.clear();
}
function addTracks(scene,lines){
  lines.forEach((line,i)=>{
    const path=new T.CatmullRomCurve3(line.map(([x,z])=>new V(x+(i===1?.085:0),.19,z)),false,'catmullrom',.24);
    const color=[0x00bfa8,0x1973ff,0x8468fd][i];
    tube(scene,path,.146,color,.16,line.length*10);
    tube(scene,path,.055,color,1,line.length*10);
  });
  const ring=new T.Mesh(new T.RingGeometry(.996,1,128),basic(0x468ef8,.5));
  ring.scale.set(22,17,1);ring.rotation.x=-Math.PI/2;ring.position.y=.06;scene.add(ring);
}
function marker(group,name,{x,z}){
  const root=new T.Group();
  root.position.set(x,.18,z);group.add(root);
  const column=new T.Mesh(new T.CylinderGeometry(.149,.19,1,16),
    new T.MeshPhongMaterial({transparent:true,opacity:.82,shininess:95,depthWrite:false}));
  column.geometry.translate(0,.5,0);
  column.name=name;
  const cap=new T.Mesh(new T.SphereGeometry(.16,12,8),basic(0xffffff));
  const rim=new T.Mesh(new T.TorusGeometry(.165,.04,6,20),basic(0x0873ff));
  const pulse=new T.Mesh(new T.RingGeometry(.22,.27,32),basic(0xff365e,.8));
  rim.rotation.x=pulse.rotation.x=-Math.PI/2;
  const pad=new T.Mesh(new T.CylinderGeometry(.24,.24,.09,18),basic(0xffffff));
  pad.name=cap.name=name;
  root.add(column,cap,rim,pulse,pad);
  return {name,root,column,pad,cap,rim,pulse,height:.2,color:new T.Color(),value:0};
}
function arc(group,route,markers,top,pinned=false){
  const a=markers.get(route.origin),b=markers.get(route.destination);
  if(!a||!b||a===b)return;
  const from=a.root.position.clone(),to=b.root.position.clone();
  from.y=to.y=.48;
  const mid=from.clone().lerp(to,.5);
  const delta=to.clone().sub(from);
  mid.y=2.7+Math.sqrt(delta.length())*1.65;
  mid.addScaledVector(new V(-delta.z,0,delta.x),.12);
  const path=new T.QuadraticBezierCurve3(from,mid,to);
  const weight=Math.sqrt(route.ridership/top);
  const color=pinned?0xff4057:weight>.84?0x1356fb:0x00aecb;
  const radius=pinned?.065:.014+.02*weight;
  tube(group,path,radius*3.1,color,.13);
  tube(group,path,radius,color,.96);
  const particles=Array.from({length:Math.ceil(2+weight*4)},()=>{
    const p=new T.Mesh(sphere,basic(pinned?0xffae29:0xffffff));
    p.scale.setScalar(pinned?1.65:1);
    group.add(p);return p;
  });
  return t=>particles.forEach((p,i)=>path.getPointAt((i/particles.length+t*(.17+weight*.1))%1,p.position));
}

export function createTwin(canvas,tooltip,onSelect){
  const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:false,powerPreference:'high-performance'});
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate=false;
  renderer.shadowMap.needsUpdate=true;
  const scene=new T.Scene();
  const camera=new T.PerspectiveCamera(38,1,.15,180);
  const cityCenter=new V(0,4.45,0),cityOffset=new V(5.4,16.6,27.5);
  camera.position.copy(cityCenter).add(cityOffset);
  const controls=new OrbitControls(camera,canvas);
  controls.target.copy(cityCenter);
  controls.enableDamping=true;controls.dampingFactor=.085;
  controls.minDistance=4;controls.maxDistance=67;
  controls.minPolarAngle=.06;controls.maxPolarAngle=Math.PI*.473;
  controls.autoRotateSpeed=.62;
  const sites=new T.Group(),arcs=new T.Group();
  scene.add(sites,arcs);buildCity(scene);
  let trips,flights=[],loaded=false,focus='',hover='',flight=null,active=false,orbit=false,peak=1;
  const markers=new Map(),pickables=[];
  const ray=new T.Raycaster(),pointer=new T.Vector2();
  const labels=[];
  let inside=false,down,dirty=false,point;
  function resize(){
    const {clientWidth:w,clientHeight:h}=canvas;
    if(!w||!h)return;
    renderer.setPixelRatio(Math.min(devicePixelRatio,1.75,Math.sqrt(3200000/(w*h))));
    renderer.setSize(w,h,false);
    camera.aspect=w/h;
    camera.fov=camera.aspect<.85?53:38;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(canvas);
  function load(data){
    trips=data;focus='';hover='';inside=false;tooltip.hidden=true;
    peak=Math.max(1,...data.hourly_frames.map(f=>Math.max(0,...Object.values(f.stations))));
    clear(sites);markers.clear();pickables.length=0;
    labels.splice(0).forEach(l=>l.remove());
    if(!loaded){addTracks(scene,data.lines);loaded=true}
    for(const [name,coords] of Object.entries(data.coordinates)){
      const m=marker(sites,name,coords);
      markers.set(name,m);pickables.push(m.column,m.cap,m.pad);
    }
    for(let i=0;i<5;i++){
      const label=document.createElement('button');label.className='pin';
      label.hidden=true;label.onclick=()=>onSelect(label.textContent);
      canvas.parentElement.append(label);labels.push(label);
    }
  }
  function setFrame(frame,station,routes,pinned,flagged){
    focus=station;
    const max=Math.max(1,...Object.values(frame.stations));
    for(const m of markers.values()){
      m.value=frame.stations[m.name]||0;
      const weight=m.value/peak;
      m.height=.24+3.55*Math.sqrt(weight);
      m.alert=flagged&&m.value/max>.73;
      m.color.setHex(palette[m.alert?3:weight>.69?2:weight>.18?1:0]);
      m.rim.material.color.copy(m.color);
    }
    clear(arcs);
    const flows=pinned?[pinned,...routes.filter(r=>r!==pinned)]:routes;
    flights=flows.slice(0,9).map(r=>arc(arcs,r,markers,Math.max(1,routes[0]?.ridership||0,r.ridership),r===pinned)).filter(Boolean);
    const names=[station,'KL Sentral','Batu Caves','Kajang','Subang Jaya',...Object.keys(frame.stations).sort((a,b)=>frame.stations[b]-frame.stations[a])];
    const shown=[...new Set(names)].filter(n=>markers.has(n));
    labels.forEach((label,i)=>{label.textContent=shown[i]||'';label.classList.toggle('selected',shown[i]===station)});
    dirty=true;
  }
  function move(token){
    let target=cityCenter.clone(),offset=cityOffset.clone();
    if(token==='Corridors'){target.set(-2,.6,0);offset.set(1,38,9)}
    if(markers.has(token)){
      target=markers.get(token).root.position.clone();target.y=1.5;
      offset.set(4.7,6.4,10);
    }
    if(token?.origin && markers.has(token.origin) && markers.has(token.destination)){
      const a=markers.get(token.origin).root.position,b=markers.get(token.destination).root.position;
      target.copy(a).lerp(b,.5);target.y=1.8;
      const distance=Math.max(12,Math.min(65,2.1*a.distanceTo(b)+6));
      offset.set(0,.95,.72).setLength(distance);
    }
    flight={target,position:target.clone().add(offset)};
  }
  controls.addEventListener('start',()=>{flight=null});
  controls.addEventListener('change',()=>{dirty=true});
  function pointerAt(e){
    const rect=canvas.getBoundingClientRect();
    pointer.set(2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height);
    point={x:e.clientX,y:e.clientY};dirty=inside=true;
  }
  function pick(){
    ray.setFromCamera(pointer,camera);
    hover=ray.intersectObjects(pickables,false)[0]?.object.name||'';
    canvas.style.cursor=hover?'pointer':'grab';
    dirty=false;
  }
  canvas.addEventListener('pointermove',pointerAt);
  canvas.addEventListener('pointerleave',()=>{inside=false;hover='';tooltip.hidden=true});
  canvas.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY]});
  canvas.addEventListener('pointerup',e=>{
    if(!down||e.button!==0||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5)return;
    pointerAt(e);pick();if(hover)onSelect(hover);
  });
  const projected=new V();
  function positionLabels(){
    const w=canvas.clientWidth,h=canvas.clientHeight;
    const seen=[];
    for(const el of labels){
      const m=markers.get(el.textContent);
      el.hidden=true;
      if(!m)continue;
      m.cap.getWorldPosition(projected).project(camera);
      const x=(projected.x+1)*w/2,y=(1-projected.y)*h/2-12;
      if(projected.z>1||x<50||x>w-50||y<80||y>h-90||seen.some(p=>Math.abs(x-p.x)<110&&Math.abs(y-p.y)<32))continue;
      seen.push({x,y});el.hidden=false;
      el.style.transform='translate('+Math.round(x)+'px,'+Math.round(y)+'px) translate(-50%,-100%)';
    }
    const m=markers.get(hover);
    tooltip.hidden=!m;
    if(!m)return;
    tooltip.textContent=m.name+'\n'+m.value.toLocaleString('en-GB')+' hourly · '+trips.station_totals[hover].toLocaleString('en-GB')+' daily';
    tooltip.style.left=Math.max(6,Math.min(innerWidth-230,point.x+16))+'px';
    tooltip.style.top=Math.max(6,point.y-76)+'px';
  }
  let last=0;
  function render(ms){
    if(!active||document.hidden)return;
    const t=reduced?0:ms*.001,dt=Math.min(.08,(ms-last)*.001);
    last=ms;
    const k=reduced?1:1-Math.exp(-6.4*dt);
    if(flight){
      controls.target.lerp(flight.target,k);
      camera.position.lerp(flight.position,k);
      if(camera.position.distanceTo(flight.position)<.02)flight=null;
    }
    controls.autoRotate=orbit&&!flight;
    controls.update(dt);
    if(inside&&dirty)pick();
    for(const m of markers.values()){
      const hot=m.name===hover||m.name===focus;
      const col=m.column;
      col.scale.y+=(m.height-col.scale.y)*k;
      col.scale.x=col.scale.z=hot?1.55:1;
      col.material.color.lerp(m.color,k);
      col.material.emissive.copy(m.color).multiplyScalar(hot?.6:.19);
      m.rim.position.y=m.cap.position.y=col.scale.y;
      m.pulse.visible=m.alert||hot;
      const phase=(t*.73)%1;
      m.pulse.scale.setScalar(1.3+phase*2.3);
      m.pulse.material.opacity=1-phase;
      m.pulse.material.color.setHex(m.alert?0xff365e:0x055aff);
    }
    flights.forEach(f=>f(t));
    renderer.render(scene,camera);
    positionLabels();
  }
  return {load,setFrame,move,orbit:enabled=>{orbit=enabled},
    visible:show=>{active=show;if(show)resize();renderer.setAnimationLoop(show?render:null)}};
}
