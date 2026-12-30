import * as T from './vendor/three.module.min.js';

const V = T.Vector3;
const porcelain = new T.MeshStandardMaterial({color:0xf2fbff,roughness:.44,metalness:.07});
const alloy = new T.MeshStandardMaterial({color:0x6295b8,roughness:.32,metalness:.24});
const glass = new T.MeshPhongMaterial({color:0x83baca,shininess:70,specular:0xf1ffff});
const ice = new T.MeshBasicMaterial({color:0xfaffff});
const box = new T.BoxGeometry();
const cylinder = new T.CylinderGeometry(1,1,1,24);
const dummy = new T.Object3D();

function batch(scene, geometry, material, items, cast=true) {
  if (!items.length) return;
  const mesh = new T.InstancedMesh(geometry,material,items.length);
  items.forEach(([x,y,z,w,h,d,color,angle=0],i)=>{
    dummy.position.set(x,y,z);
    dummy.scale.set(w,h,d);
    dummy.rotation.set(0,angle,0);
    dummy.updateMatrix();
    mesh.setMatrixAt(i,dummy.matrix);
    if(color) mesh.setColorAt(i,new T.Color(color));
  });
  mesh.castShadow=cast;
  mesh.receiveShadow=true;
  scene.add(mesh);
}

function landmarks(scene) {
  const bands=[], volumes=[], ribs=[], plinths=[];
  for(const x of [2.1,3.38]){
    const z=-2.1;
    plinths.push([x,.21,z,1.16,.42,1.12]);
    // Twin octagonal floor plates with narrowing steel setbacks.
    for(let i=0;i<6;i++){
      const r=[.53,.48,.41,.32,.22,.13][i], y=[.4,2.48,4.14,5.28,5.89,6.25][i];
      const h=[2.08,1.66,1.14,.61,.36,.24][i];
      for(const a of [0,Math.PI/4]){
        volumes.push([x,y+h/2,z,r,h,r,null,a]);
        for(let j=0;j<h-.02;j+=.115) bands.push([x,y+j,z,r+.023,.034,r+.023,null,a]);
      }
      for(let j=0;j<8;j++){
        const a=Math.PI*j/4;
        ribs.push([x+Math.sin(a)*r,y+h/2,z+Math.cos(a)*r,.023,h,.023]);
      }
    }
    ribs.push([x,6.88,z,.027,.92,.027],[x,6.54,z,.065,.22,.065]);
    bands.push([x,7.35,z,.045,.07,.045]);
  }
  const oct = new T.CylinderGeometry(1,1,1,8);
  batch(scene,oct,alloy,volumes);
  batch(scene,oct,porcelain,bands,false);
  batch(scene,box,porcelain,plinths);
  batch(scene,box,glass,[[2.74,3.15,-2.1,1.33,.24,.26]]);
  for(const sign of [-1,1]){
    const bar = new T.Mesh(box,porcelain);
    bar.position.set(2.74+sign*.24,2.79,-2.1);
    bar.scale.set(.06,.86,.09);
    bar.rotation.z=sign*.61;
    scene.add(bar);
  }
  batch(scene,box,ice,[[2.74,3.28,-2.1,1.33,.055,.3],[2.74,3.03,-2.1,1.33,.04,.3]]);
  // Menara Kuala Lumpur, flared observation pod and striped broadcast mast.
  ribs.push([.12,1.95,-1.45,.105,3.9,.105],[.12,5.14,-1.45,.027,1.5,.027]);
  for(const [y,r,h] of [[.12,.45,.24],[3.76,.32,.16],[3.92,.42,.1],[4.17,.47,.09],[4.33,.34,.14],[4.5,.2,.21]]){
    ribs.push([.12,y,-1.45,r,h,r]);
  }
  batch(scene,cylinder,porcelain,ribs);
  batch(scene,cylinder,alloy,[[.12,4.05,-1.45,.43,.19,.43],[.12,4.25,-1.45,.41,.08,.41]]);
  batch(scene,cylinder,new T.MeshBasicMaterial({color:0xff5754}),
    Array.from({length:5},(_,i)=>[.12,4.86+i*.24,-1.45,.034,.11,.034]));
  // Merdeka 118, faceted asymmetric crown with a cantilevered spire.
  const foot=[[0,-.65],[.52,-.38],[.63,.2],[.14,.62],[-.45,.44],[-.58,-.16]];
  const vertices=[],colors=[];
  const ring=(i,j)=>{
    const [x,z]=foot[i%6], s=[1,.87,.55][j];
    return [5.5+x*s-j*.09,[0,3.7+(i%2)*.83,[6.35,5.95,5.53,6,6.75,7.05][i%6]][j],-4.6+z*s];
  };
  function facet(a,b,c,color){
    vertices.push(...a,...b,...c);
    const rgb=new T.Color(color).toArray();
    colors.push(...rgb,...rgb,...rgb);
  }
  for(let i=0;i<6;i++){
    for(let j=0;j<2;j++){
      const a=ring(i,j),b=ring(i+1,j),c=ring(i+1,j+1),d=ring(i,j+1);
      facet(a,b,c,0x7db1da);
      facet(a,c,d,0xb6d8f1);
    }
    facet(ring(i,2),ring(i+1,2),[5.01,7.09,-4.69],0xc7e5ff);
  }
  const geo=new T.BufferGeometry();
  geo.setAttribute('position',new T.Float32BufferAttribute(vertices,3));
  geo.setAttribute('color',new T.Float32BufferAttribute(colors,3));
  geo.computeVertexNormals();
  const tower=new T.Mesh(geo,new T.MeshPhongMaterial({vertexColors:true,side:T.DoubleSide}));
  tower.castShadow=true;
  scene.add(tower,new T.LineSegments(new T.EdgesGeometry(geo,1),new T.LineBasicMaterial({color:0xeaffff})));
  batch(scene,cylinder,alloy,[[5.01,7.48,-4.69,.029,1.92,.029]]);
}

function streetPlan(){
  const canvas=document.createElement('canvas');
  canvas.width=canvas.height=2048;
  const ctx=canvas.getContext('2d');
  ctx.scale(32,32);
  ctx.translate(32,32);
  ctx.fillStyle='#deecf7';ctx.fillRect(-32,-32,64,64);
  for(let i=-32;i<32;i++){
    ctx.fillStyle=i%4?'#f6fbff':'#ffffff';
    const w=i%4?.065:.15;
    ctx.fillRect(i-w/2,-32,w,64);ctx.fillRect(-32,i-w/2,64,w);
    for(let j=-32;j<32;j++){
      if((i*i+7*j+53*i)%13===0){
        ctx.fillStyle='#b1e4db';ctx.fillRect(i+.12,j+.12,.76,.76);
      }
    }
  }
  for(const [color,width] of [['#fff',.58],['#83d4ed',.42],['#aeeafa',.28]]){
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();
    for(let z=-32;z<=32;z+=.08)ctx.lineTo(river(z),z);
    ctx.stroke();
  }
  const texture=new T.CanvasTexture(canvas);
  texture.colorSpace=T.SRGBColorSpace;
  texture.anisotropy=4;
  return texture;
}
function river(z){return -4.3+Math.sin(z*.53)*.55+Math.sin(z*.29)*1.15-z*.22}

export function buildCity(scene){
  scene.background=new T.Color(0xe4f1fd);
  scene.fog=new T.FogExp2(0xe6f1fe,.018);
  scene.add(new T.HemisphereLight(0xf4fcff,0xa6bcdf,1.63));
  const sun=new T.DirectionalLight(0xfffbec,2);
  sun.position.set(-12,23,9);
  sun.castShadow=true;
  Object.assign(sun.shadow.camera,{left:-19,right:19,top:19,bottom:-19,near:1,far:63});
  sun.shadow.mapSize.set(2048,2048);
  sun.shadow.normalBias=.016;sun.shadow.bias=-.00019;
  scene.add(sun);
  const floor=new T.Mesh(new T.PlaneGeometry(64,64),new T.MeshStandardMaterial({map:streetPlan(),roughness:.96}));
  floor.rotation.x=-Math.PI/2;floor.receiveShadow=true;
  scene.add(floor);
  const surround=new T.Mesh(new T.PlaneGeometry(400,400),porcelain);
  surround.rotation.x=-Math.PI/2;surround.position.y=-.05;scene.add(surround);
  const grid=new T.GridHelper(140,140,0x70abc8,0x89b9d6);
  grid.position.y=.01;grid.material.transparent=true;grid.material.opacity=.27;
  scene.add(grid);
  const buildings=[],roofs=[],windows=[],trees=[];
  let seed=516;
  const random=()=>((seed=seed*16807%2147483647)/2147483647);
  for(let i=-26;i<26;i++)for(let j=-21;j<21;j++){
    const x=i+.5,z=j+.5;
    if(Math.abs(x-river(z))<.62 || (x>-.5&&x<6&&z>-6&&z<0))continue;
    if((i*i+7*j+53*i)%13===0){
      for(let n=0;n<4;n++)trees.push([x+random()*.55-.28,.09,z+random()*.55-.28,.13,.18,.13]);
      continue;
    }
    const core=Math.exp(-Math.hypot(x-2,z+2)*.18);
    if(random()<.29)continue;
    const w=.32+random()*.46,d=.3+random()*.46;
    const h=.07+random()**2*(.35+core*3.45);
    buildings.push([x,h/2,z,w,h,d,random()>.38?0xe5f2ff:0xb3d5ef]);
    if(h>.55){
      roofs.push([x,h,z,w+.024,.046,d+.024],[x,h+.065,z,w*.55,.1,d*.55]);
      for(let y=.16;y<h-.05;y+=.19) windows.push([x,y,z,w+.009,.046,d+.009]);
    }
  }
  batch(scene,box,new T.MeshPhongMaterial({transparent:true,opacity:.89,shininess:52}),buildings);
  batch(scene,box,porcelain,roofs,false);
  batch(scene,box,glass,windows,false);
  batch(scene,new T.IcosahedronGeometry(1),new T.MeshLambertMaterial({color:0x75cdba}),trees,false);
  landmarks(scene);
}
