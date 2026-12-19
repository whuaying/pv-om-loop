// Build the local racks against the actual triangles of the supplied terrain.
export function buildField(T, kit, scene, site, fields, sand) {
  const {paint,glazing}=kit
  let terrain
  site.traverse(o=>{
    if(!o.isMesh)return
    const name=o.material.name
    if(name.startsWith('yard-')||['road','dock','panel'].includes(name))o.visible=false
    if(name==='sand')terrain=o
    o.receiveShadow=true
    o.castShadow=name!=='sand'
  })
  const {position}=terrain.geometry.attributes
  // The generator emits a rectilinear grid with a coarser outer apron.
  const xs=[],ns=[]
  for(let i=0;i<position.count;i++){
    if(position.getZ(i)===position.getZ(0))xs.push(position.getX(i))
    if(position.getX(i)===position.getX(0))ns.push(-position.getZ(i))
  }
  function height(x,n){
    const i=Math.max(1,xs.findIndex(v=>v>=x)), j=Math.max(1,ns.findIndex(v=>v>=n))
    const u=(x-xs[i-1])/(xs[i]-xs[i-1]),v=(n-ns[j-1])/(ns[j]-ns[j-1])
    const k=j*xs.length+i, y=i=>position.getY(i)
    return y(k-xs.length-1)*(1-Math.max(u,v))+y(k)*Math.min(u,v)+
      (u>v?y(k-xs.length)*(u-v):y(k-1)*(v-u))
  }
  sand.wrapS=sand.wrapT=T.RepeatWrapping
  sand.colorSpace=T.SRGBColorSpace
  sand.anisotropy=4
  terrain.material=paint(0xffffff,.95,0,{map:sand})
  terrain.material.onBeforeCompile=s=>{
    s.vertexShader='varying vec2 ground;\n'+s.vertexShader.replace('#include <begin_vertex>',
      '#include <begin_vertex>\nground=vec2(position.x,-position.z);')
    s.fragmentShader='varying vec2 ground;\n'+s.fragmentShader.replace('#include <map_fragment>',`
      vec2 p=ground;
      vec3 grain=texture2D(map,p/5.3).rgb;
      vec3 dune=texture2D(map,mat2(.8,-.6,.6,.8)*p/74.).rgb;
      vec3 region=texture2D(map,p/295.).rgb;
      vec3 sandColor=(.46*grain+.36*dune+.18*region)*vec3(1.04,.89,.72);
      sandColor*=.78+.49*region.r;
      vec2 dist=abs(mod(p-vec2(20.,20.)+vec2(100.,80.),vec2(200.,160.))-vec2(100.,80.));
      float d=min(dist.x,dist.y);
      float clip=1.-smoothstep(0.,2., max(abs(p.x-320.)-314.,abs(p.y-180.)-176.));
      float road=(1.-smoothstep(2.85,3.6,d+.42*(dune.r-.4)))*clip;
      float track=1.-smoothstep(.08,.33,abs(d-.93));
      float access=(1.-smoothstep(4.2,4.9,abs(p.x-320.)))*(1.-smoothstep(5.,6.,abs(p.y-344.)));
      road=max(road,access);
      float lane=1.-smoothstep(1.85,2.4,abs(p.y));
      lane*=1.-smoothstep(292.,300.,abs(p.x-300.));
      vec3 gravel=vec3(.38,.324,.25)*(.66+.57*grain.r+.32*dune.r-.15*track);
      diffuseColor.rgb=mix(sandColor,gravel,max(road,lane));
    `)
  }

  const steel=paint(0xa6afb1,.54,.27),rack=paint(0x4f5961,.52,.3)
  const instances=new Map(), obj=new T.Object3D()
  function part(geometry,mat,x,y,z,w,h,d,angle=0){
    if(!instances.has(geometry))instances.set(geometry,{mat,matrices:[]})
    obj.position.set(x,y,z);obj.scale.set(w,h,d);obj.rotation.set(angle,0,0)
    obj.updateMatrix();instances.get(geometry).matrices.push(obj.matrix.clone())
  }
  const surface=new T.PlaneGeometry(), back=new T.BoxGeometry(), post=new T.BoxGeometry()
  const shoe=new T.BoxGeometry(), footing=paint(0xb3a99a,.85,.01)
  const tilt=27*Math.PI/180, c=Math.cos(tilt), s=Math.sin(tilt)
  const width=15*1.15, depth=2.35, pv=glazing(6,2)
  for(const {center:[cx,cy],sizeM:[w,h]} of fields){
    for(let j=0;j<10;j++)for(let k=0;k<8;k++){
      const x=cx+(k-3.5)*w/8, n=cy+(j-4.5)*h/10
      const top=height(x,n)+2.23
      part(surface,pv,x,top,-n,width,depth,1,tilt-Math.PI/2)
      part(back,steel,x,top-.044*c,-n-.044*s,width+.035,.078,depth+.024,tilt)
      for(const t of [-1.67,-.57,.57,1.67])
        part(post,rack,x,top-.128*c-s*t,-n-.128*s+c*t,width,.105,.082,tilt)
      for(let i=-1.5;i<=1.5;i++){
        const a=x+4.4*i, bottom=height(a,n)
        part(post,rack,a,top-.238*c,-n-.238*s,.102,.119,4.49,tilt)
        part(shoe,footing,a,bottom+.08,-n,.378,.45,.378)
        const rise=top-.25/c-bottom
        part(post,rack,a,bottom+rise/2,-n,.126,rise,.138)
        for(const sign of [-1,1]){
          const dy=rise-.39-sign*.3, dz=sign*.67
          part(post,steel,a,bottom+.49+dy/2,-n+dz/2,.068,Math.hypot(dy,dz),.075,Math.atan2(dz,dy))
        }
      }
    }
  }
  // Clumps on shoulders, away from the work aisles. Reproducible across replays.
  let seed=271
  const rand=()=> (seed=seed*16807%2147483647)/2147483647
  const bush=new T.DodecahedronGeometry(.5), sage=paint(0x827c46,.98,0)
  for(let i=0;i<6200;i++){
    const x=rand()*1340-370,n=rand()*960-300
    if(Math.abs(x-320)<96&&Math.abs(n-404)<61)continue
    if(x>-6&&x<637&&n>-6&&n<402){
      if(n>343||Math.abs(((x+180)%200)-100)<80&&Math.abs(((n+140)%160)-80)<60)continue
      if(Math.abs((x+80)%200-100)<6||Math.abs((n+60)%160-80)<6)continue
    }
    const r=.33+rand()**3*1.6
    part(bush,sage,x,height(x,n)+r*.09,-n,r,.53*r,r*.79,rand()*.42)
  }
  for(const [geometry,{mat,matrices}] of instances){
    const m=new T.InstancedMesh(geometry,mat,matrices.length)
    matrices.forEach((a,i)=>m.setMatrixAt(i,a))
    m.receiveShadow=true;m.castShadow=geometry!==surface
    scene.add(m)
  }
  return height
}
