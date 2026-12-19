// Shared by the Vue viewer and the single-file 007 replay. Metres, Y up, nose +X.
export function stationKit(T) {
  const V = (...a) => new T.Vector3(...a)
  const PI = Math.PI, sides = [-1, 1]
  const paint = (color, roughness=.51, metalness=.18, extra={}) =>
    new T.MeshStandardMaterial({color, roughness, metalness, ...extra})
  const white=paint(0xe8e6dd), steel=paint(0x9ca8b1,.33,.48), carbon=paint(0x252c33,.38,.31)
  const tyre=paint(0x161b20,.76,0), dark=paint(0x404951), orange=paint(0xf7671c,.4)
  const glass=paint(0x193648,.2,.32), lens=paint(0x116b99,.17,.4,{emissive:0x05253b})
  const green=paint(0x30ffbd,.4,0,{emissive:0x00cc79}), red=paint(0xff4326,.4,0,{emissive:0xf01b09})
  const add=(p,o,x=0,y=0,z=0)=>{p.add(o);o.position.set(x,y,z);return o}
  const group=(p,...a)=>add(p,new T.Group(),...a)
  function mesh(p,g,m,...a){
    const o=add(p,new T.Mesh(g,m),...a)
    o.castShadow=!m.transparent
    o.receiveShadow=true
    return o
  }
  // Project a subdivided cuboid onto a filleted shell, retaining broad flat faces.
  function box(p,m,x,y,z,w,h,d,r=0){
    const n=r?5:1, g=new T.BoxGeometry(w,h,d,n,n,n)
    if(r){
      const {position,normal}=g.attributes
      const ext=V(w,h,d).multiplyScalar(.5), q=V(), a=V()
      r=Math.min(r,w*.49,h*.49,d*.49)
      for(let i=0;i<position.count;i++){
        q.fromBufferAttribute(position,i)
        for(const k of ['x','y','z']){
          const u=q[k]/ext[k]
          a[k]=Math.sign(u)*(ext[k]-r)
          q[k]=Math.abs(u)>.85?q[k]:a[k]+Math.sign(u)*r*(Math.abs(u)>.45?.6:0)
        }
        q.sub(a).normalize()
        normal.setXYZ(i,...q.toArray())
        position.setXYZ(i,...q.multiplyScalar(r).add(a).toArray())
      }
    }
    return mesh(p,g,m,x,y,z)
  }
  function rod(p,m,a,b,r,n=16,r2=r){
    const A=V(...a), B=V(...b), v=B.clone().sub(A)
    const o=mesh(p,new T.CylinderGeometry(r2,r,v.length(),n),m,...A.lerp(B,.5).toArray())
    o.quaternion.setFromUnitVectors(V(0,1,0),v.normalize())
    return o
  }
  // One draw per finish for rigid assemblies. Moving pivots stay independent.
  function batch(parent){
    const byMat=new Map()
    for(const m of [...parent.children]){
      if(!m.isMesh || m.material.transparent || m.material.map)continue
      m.updateMatrix()
      const g=m.geometry.applyMatrix4(m.matrix)
      if(!byMat.has(m.material))byMat.set(m.material,{pos:[],norm:[],ix:[]})
      const {pos,norm,ix}=byMat.get(m.material), off=pos.length/3
      for(const i of g.index.array)ix.push(i+off)
      for(const v of g.attributes.position.array)pos.push(v)
      for(const v of g.attributes.normal.array)norm.push(v)
      g.dispose()
      parent.remove(m)
    }
    for(const [mat,{pos,norm,ix}] of byMat){
      const geo=new T.BufferGeometry()
      geo.setAttribute('position',new T.Float32BufferAttribute(pos,3))
      geo.setAttribute('normal',new T.Float32BufferAttribute(norm,3))
      geo.setIndex(ix)
      mesh(parent,geo,mat)
    }
  }
  function canvas(w,h,draw){
    const c=document.createElement('canvas')
    c.width=w;c.height=h;draw(c.getContext('2d'),w,h)
    const t=new T.CanvasTexture(c)
    t.colorSpace=T.SRGBColorSpace
    t.anisotropy=8
    t.wrapS=t.wrapT=T.RepeatWrapping
    return t
  }
  const cellMap=canvas(512,1024,(c,w,h)=>{
    c.fillStyle='#c1c6c4';c.fillRect(0,0,w,h)
    c.fillStyle='#171e2a';c.fillRect(5,5,w-10,h-10)
    c.fillStyle='#878f97';c.fillRect(9,10,w-18,h-20)
    for(let i=0;i<6;i++)for(let j=0;j<24;j++){
      const x=10+82*i,y=11+41.5*j+(j>=12?6:0)
      c.fillStyle=['#132c47','#172e4c','#152c4a','#172d46'][(i*7+j*11+i*j)%4]
      c.beginPath();c.roundRect(x,y,81,40.5,2);c.fill()
      c.fillStyle='#b6ceef47'
      for(let b=0;b<12;b++)c.fillRect(x+3+6.75*b,y,.72,40)
      c.fillStyle='#7ba0cb26'
      for(let b=0;b<10;b++)c.fillRect(x,y+4*b,81,.6)
    }
  })
  function glazing(cols,rows){
    const map=cellMap.clone();map.repeat.set(cols,rows);map.needsUpdate=true
    const mat=paint(0xffffff,.39,.12,{map,side:T.DoubleSide})
    mat.onBeforeCompile=shader=>{
      shader.fragmentShader=shader.fragmentShader.replace('#include <opaque_fragment>',`
        float edge=pow(1.-clamp(dot(normal,normalize(vViewPosition)),0.,1.),3.);
        outgoingLight += vec3(.18,.31,.47)*(.046+.64*edge)*min(1.,length(irradiance)*.65);
        #include <opaque_fragment>`)
    }
    return mat
  }
  const smear=canvas(256,256,c=>{
    c.translate(128,128)
    c.fillStyle='#0d161d26';c.beginPath();c.arc(0,0,125,0,2*PI);c.fill()
    for(let i=0;i<2;i++){
      c.save();c.rotate(i*PI)
      for(let j=0;j<98;j++){
        c.rotate(.014)
        c.fillStyle='rgba(12,19,26,'+(.15*Math.sin(j*PI/98)**2)+')'
        c.fillRect(9,-4,116,8)
        c.fillStyle='#ffc25c1f';c.fillRect(116,-4,8,8)
      }
      c.restore()
    }
  })
  function aircraft(second=false){
    const root=new T.Group(), body=group(root), accent=second?paint(0x0c90b0):orange
    const props=[]
    box(body,carbon,0,0,0,.39,.118,.216,.037)
    box(body,dark,.009,.04,0,.394,.071,.224,.027)
    box(body,white,.032,.079,0,.312,.068,.211,.029)
    box(body,carbon,.185,.04,0,.044,.066,.185,.018)
    box(body,accent,.081,.113,0,.026,.003,.163)
    box(body,dark,-.126,.09,0,.126,.042,.173,.015)
    for(let i=0;i<6;i++)box(body,tyre,-.166+i*.016,.112,0,.007,.002,.124)
    for(const s of sides){
      box(body,carbon,-.166,.012,s*.055,.107,.118,.101,.012)
      box(body,accent,-.222,.041,s*.055,.009,.021,.061)
      box(body,accent,-.106,.032,s*.115,.062,.022,.009)
      for(let k=0;k<6;k++)box(body,tyre,-.219,-.028+k*.009,s*.055,.007,.005,.081)
      rod(body,steel,[.201,.043,s*.063],[.21,.043,s*.063],.018)
      rod(body,lens,[.21,.043,s*.063],[.212,.043,s*.063],.013)
      rod(body,carbon,[-.108,.088,s*.069],[-.114,.139,s*.085],.006)
      rod(body,white,[-.114,.138,s*.085],[-.114,.155,s*.085],.025)
      rod(body,carbon,[-.195,-.262,s*.172],[.19,-.262,s*.172],.011)
      for(const f of sides){
        const x=.343*f,z=.287*s, q=k=>[x*k,.012+k*.054,z*k]
        rod(body,carbon,q(.23),q(1),.016)
        rod(body,dark,q(.24),q(.49),.024)
        rod(body,accent,q(.45),q(.482),.025)
        rod(body,steel,q(.51),q(.53),.019)
        rod(body,tyre,q(.87),q(1),.023)
        rod(body,carbon,[x,.032,z],[x,.087,z],.043,28,.039)
        rod(body,dark,[x,.087,z],[x,.118,z],.037,24)
        rod(body,steel,[x,.104,z],[x,.11,z],.038)
        rod(body,f>0?red:green,[x,.025,z],[x,.035,z],.031)
        rod(body,carbon,[x,.115,z],[x,.144,z],.021,16,.012)
        rod(body,steel,[x,.144,z],[x,.149,z],.008,6)
        const pivot=group(body,x,.128,z)
        const disc=mesh(pivot,new T.PlaneGeometry(.492,.492),new T.MeshBasicMaterial({map:smear,side:T.DoubleSide,transparent:true,depthWrite:false}))
        disc.rotation.x=-PI/2
        const blades=group(pivot)
        box(blades,carbon,0,0,0,.472,.005,.024,.002)
        for(const end of sides)box(blades,accent,end*.223,.003,0,.014,.002,.023)
        batch(blades)
        props.push({pivot,disc,blades,sign:s*f})
        const leg=k=>[f*(.08+.041*k),-.033-.229*k,s*(.078+.094*k)]
        rod(body,carbon,leg(0),leg(1),.009)
        rod(body,dark,leg(0),leg(.26),.016)
        rod(body,accent,leg(.26),leg(.3),.016)
        box(body,tyre,f*.121,-.26,s*.172,.053,.035,.034,.008)
      }
      box(body,dark,.104,-.102,s*.086,.041,.116,.014,.006)
    }
    rod(body,dark,[.105,-.09,0],[.105,-.048,0],.061)
    rod(body,accent,[.105,-.087,0],[.105,-.081,0],.062)
    const pod=group(body,.105,-.159,0)
    box(pod,dark,0,0,0,.108,.098,.156,.021)
    rod(pod,carbon,[0,0,-.095],[0,0,.095],.027)
    for(const s of sides){
      const z=s*.035,r=s>0?.033:.026
      rod(pod,tyre,[.046,0,z],[.069,0,z],r,28)
      rod(pod,s>0?steel:orange,[.061,0,z],[.065,0,z],r+.001,28)
      rod(pod,s>0?lens:glass,[.069,0,z],[.071,0,z],r*.79,24)
      rod(pod,white,[.071,.008,z+.007],[.072,.008,z+.007],.004)
    }
    batch(body);batch(pod)
    function animate(t,heading,airborne,speed,bank=0){
      root.rotation.y=heading
      body.rotation.z=airborne?-.085*speed:0
      body.rotation.x=airborne?bank:0
      pod.rotation.z=(airborne?-PI/3:-.12)-body.rotation.z
      props.forEach(({pivot,disc,blades,sign},i)=>{
        pivot.rotation.y=i*1.8+(airborne?t*sign*31:0)
        disc.visible=airborne;blades.visible=!airborne
      })
    }
    animate(0,0,false,0)
    return {root,animate}
  }
  function dock(mobile,second){
    const root=new T.Group(), h=mobile?1.56:.74, cap=second?paint(0x0189af):orange
    const covers=[]
    box(root,carbon,0,h-.105,0,2.1,.21,1.87,.05)
    box(root,dark,0,h+.013,0,1.88,.026,1.71)
    const ring=mesh(root,new T.RingGeometry(.55,.586,64),white,0,h+.03,0)
    ring.rotation.x=-PI/2
    box(root,white,0,h+.031,0,.091,.005,.51)
    for(const s of sides){
      box(root,white,0,h+.031,s*.24,.67,.005,.085)
      const cover=group(root,0,h,s*.918)
      covers.push({cover,s})
      box(cover,white,0,.34,-s*.448,2.07,.084,.908,.038)
      box(cover,white,0,.154,0,2.07,.34,.067,.028)
      box(cover,cap,0,.261,s*.034,2.01,.045,.005)
      for(const f of sides){
        box(cover,white,f*1.006,.166,-s*.45,.06,.32,.906,.026)
        box(root,green,f*.848,h+.036,s*.759,.114,.014,.032)
      }
      batch(cover)
    }
    if(mobile){
      box(root,carbon,1.14,.539,0,5.13,.3,1.76,.098)
      box(root,carbon,-1.464,.642,0,.159,.166,1.976,.05)
      box(root,dark,-1.457,.93,0,.024,.358,.767)
      box(root,steel,-1.476,.952,0,.025,.149,.453)
      box(root,carbon,-1.472,1.213,0,.039,.067,.402)
      box(root,white,1.24,.98,0,5.35,.74,1.97,.143)
      box(root,white,2.19,1.303,0,1.95,1.47,1.932,.169)
      box(root,glass,2.22,1.723,0,1.94,.626,1.944,.131)
      box(root,white,2.151,2.056,0,1.86,.125,1.95,.061)
      box(root,carbon,1.93,2.16,0,.196,.103,1.3,.036)
      box(root,orange,1.93,2.212,0,.17,.066,1.26,.031)
      box(root,carbon,3.916,.99,0,.046,.365,1.134)
      for(let i=0;i<4;i++)box(root,steel,3.94,.885+.07*i,0,.015,.018,1.01)
      for(const s of sides){
        box(root,cap,1.23,1.176,s*.985,5.03,.101,.009)
        box(root,carbon,2.18,1.74,s*.98,.098,.599,.015)
        box(root,white,1.39,1.744,s*.973,.105,.635,.021)
        box(root,carbon,3.02,1.556,s*1.045,.19,.142,.21,.042)
        box(root,white,3.912,1.122,s*.737,.057,.163,.304,.025)
        box(root,red,-1.447,.949,s*.815,.031,.179,.159)
        for(const x of [-.514,2.866]){
          const shaft=(m,a,b,r)=>rod(root,m,[x,.446,s*a],[x,.446,s*b],r,32)
          shaft(tyre,.73,1.071,.453);shaft(dark,1.071,1.079,.312)
          shaft(steel,1.079,1.087,.252);shaft(carbon,1.087,1.1,.109)
          for(let i=0;i<10;i++){
            const a=i*PI/5
            box(root,tyre,x+.178*Math.sin(a),.446+.178*Math.cos(a),s*1.09,.058,.075,.01).rotation.z=-a
          }
        }
      }
    }else{
      box(root,paint(0xb7b2a6),0,-.12,0,4.46,.34,4.38,.035)
      box(root,white,0,.321,0,2.05,.551,1.828,.073)
      for(const s of sides){
        box(root,carbon,s*1.027,.334,0,.011,.315,.989)
        for(let j=0;j<9;j++)box(root,dark,s*1.035,.21+.031*j,0,.023,.014,.964)
        for(const f of sides){
          const x=s*1.99,z=f*1.937
          rod(root,orange,[x,0,z],[x,.693,z],.058)
          rod(root,white,[x,.522,z],[x,.599,z],.059)
        }
      }
    }
    batch(root)
    function open(k){for(const {cover,s} of covers)cover.position.z=s*(.918+k*.88)}
    open(1)
    return {root,open,level:h+.312}
  }
  // Flatten the editable Blender hierarchy once, then draw one mesh per finish.
  function industrial(source){
    const yard=new T.Group(), parts=[]
    yard.name='IndustrialYardDetail'
    source.updateMatrixWorld(true)
    source.traverse(o=>{if(o.isMesh)parts.push(o)})
    for(const o of parts)yard.attach(o)
    batch(yard)
    const aggregate=canvas(256,256,(ctx,w,h)=>{
      const pixels=ctx.createImageData(w,h)
      let seed=51
      for(let i=0;i<pixels.data.length;i+=4){
        const gray=224+31*((seed=seed*16807%2147483647)/2147483647)
        pixels.data.set([gray,gray,gray,255],i)
      }
      ctx.putImageData(pixels,0,0)
    })
    for(const mesh of yard.children){
      const m=mesh.material
      if(!['KQ Apron','KQ Asphalt','KQ Ballast'].includes(m.name))continue
      const p=mesh.geometry.attributes.position, uv=[]
      for(let i=0;i<p.count;i++)uv.push(p.getX(i)/11,p.getZ(i)/11)
      mesh.geometry.setAttribute('uv',new T.Float32BufferAttribute(uv,2))
      m.map=aggregate
    }
    return yard
  }
  return {industrial,aircraft,dock,glazing,paint,canvas,box,rod,batch}
}
