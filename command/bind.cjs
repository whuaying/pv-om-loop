module.exports=function bind(src,cases){
const b=require('zlib').gunzipSync(Buffer.from(src.split('GLB_GZ_B64=')[1].split('"')[1],'base64'));
const len=b.readUInt32LE(12),g=JSON.parse(b.subarray(20,20+len)),d=cases.baseline;
function get(i){let a=g.accessors[i],v=g.bufferViews[a.bufferView],k=a.type==='VEC3'?3:1;
 const size={5126:4,5123:2,5125:4,5121:1}[a.componentType],read={5126:'readFloatLE',5123:'readUInt16LE',5125:'readUInt32LE',5121:'readUInt8'}[a.componentType];
 return Array.from({length:a.count},(_,j)=>Array.from({length:k},(_,l)=>b[read](28+len+(v.byteOffset||0)+(a.byteOffset||0)+j*(v.byteStride||size*k)+l*size)))}
const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a],sub=(a,b)=>a.map((x,i)=>x-b[i]),area=([x,y],[a,b])=>x*b-y*a;
const dist=(p,a,b)=>{let [x,y]=sub(p,a),[u,v]=sub(b,a),t=Math.min(1,Math.max(0,(x*u+y*v)/(u*u+v*v||1)));return Math.hypot(x-t*u,y-t*v)};
function triangle(p,a,b,c){let ds=[[a,b],[b,c],[c,a]],r=ds.map(([u,v])=>area(sub(v,u),sub(p,u)));if(Math.abs(area(sub(b,a),sub(c,a)))>1e-6&&(r.every(x=>x>=0)||r.every(x=>x<=0)))return 0;return Math.min(...ds.map(([u,v])=>dist(p,u,v)))}
const triangles=[];
const parents=new Set(g.nodes.flatMap(n=>n.children||[]));
for(let [i,n] of g.nodes.entries()){
 if(n.mesh==null)continue;
 for(let primitive of g.meshes[n.mesh].primitives){
 if(g.materials[primitive.material].name!=='MonoSi_PV_Panel_PBR')continue;
 if(n.matrix||parents.has(i)||n.scale||primitive.mode&&primitive.mode!==4)throw Error('unsupported transform');
 const points=get(primitive.attributes.POSITION).map(p=>{const q=n.rotation||[0,0,0,1],u=cross(q,p),v=cross(q,u),r=p.map((x,i)=>x+2*(q[3]*u[i]+v[i])+(n.translation||[0,0,0])[i]);return [r[0],-r[2],r[1]]});
 let ix=get(primitive.indices).flat();for(let j=0;j<ix.length;j+=3)triangles.push({cluster:n.extras.cluster_id,p:ix.slice(j,j+3).map(i=>points[i])})
 }}
const results=d.hotspots.map(h=>{const p=[h.x_m,h.y_m];let min=Infinity,own=Infinity,cluster;
 for(let tri of triangles){const ds=triangle(p,...tri.p);if(ds<min){min=ds;cluster=tri.cluster}if(h.cluster_id===tri.cluster)own=Math.min(own,ds)}
 return {id:h.cluster_id,x:p[0],y:p[1],nearest_m:+min.toFixed(2),nearestCluster:cluster,ownCluster_m:+own.toFixed(2)}});
const flights=d.sorties.map(s=>{let w=s.waypoints,stop=d.stops.find(a=>a.stop_id===s.stop_id).position_m;
 const delta=p=>Math.hypot(p.x-stop[0],p.y-stop[1]);return {id:s.mission_id,points:w.length,originErrorXY_m:delta(w[0]),landingErrorXY_m:delta(w.at(-1)),ascending:w.every((a,i)=>!i||a.t>w[i-1].t),startDelta_s:w[0].t-s.start_time_s,endDelta_s:w.at(-1).t-s.end_s}});

// These are new *synthetic* points on the simulated panels. Preserve source centres.
for(const current of Object.values(cases)){
 for (const h of current.hotspots) {
  const original=[h.x_m,h.y_m]
  const options=[]
  for(const [i,tri] of triangles.entries()){
   if(tri.cluster!==h.cluster_id)continue
   const center=[0,1,2].map(k=>tri.p.reduce((s,p)=>s+p[k]/3,0))
   const delta=Math.hypot(center[0]-h.x_m,center[1]-h.y_m)
   if(delta<=h.radius_m)options.push({center,delta,i})
  }
  const chosen=options.sort((a,b)=>a.delta-b.delta)[0]
  if(!chosen||triangle(chosen.center,...triangles[chosen.i].p)!==0)throw Error(h.cluster_id)
  Object.assign(h,{original,synthetic:true,x_m:chosen.center[0],y_m:chosen.center[1],
    localUp:chosen.center[2],triangle:chosen.i,barycentric:[1/3,1/3,1/3]})
 }
}
if(flights.some(f=>!f.ascending||f.originErrorXY_m>.01||f.landingErrorXY_m>.01||Math.abs(f.endDelta_s)>.01||Math.abs(f.startDelta_s)>.01))throw Error('flight discontinuity')
return {geometry:'007 / simulated geometry only',triangles:triangles.length,original:results,synthetic:d.hotspots,flights}
}
