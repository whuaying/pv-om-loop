import { stationKit } from './stationKit.js'
import { buildField } from './field.js'

/**
 * 三维查看器（不依赖 Vue）：three.js 本地 vendor 加载。
 *
 * mount(container, options) → api { update, dispose }
 * - options: { modelUrl, site, dark }
 * - update(droneStates, routes)：droneStates 来自 scene/geometry.js（xyz=[E,U,−N]），
 *   routes 仅在首次传入时绘制航线虚线。
 * - WebGL 不可用或模型加载失败时抛错，由调用方回退二维。
 * 符合 TeamKit B 组 viewer.mjs 合同（mount / update / dispose，持久 canvas，按需加载本地库）。
 */

export function isWebGLSupported() {
  try {
    const canvas = document.createElement('canvas')
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
}

export async function mount(container, options = {}) {
  // 本地 vendor three.js（web/public/vendor，随构建复制到 dist，离线可用）
  const threeUrl = '/vendor/three/three.module.min.js'
  const THREE = await import(/* @vite-ignore */ threeUrl)
  const controlsUrl = '/vendor/three/addons/controls/OrbitControls.js'
  const { OrbitControls } = await import(/* @vite-ignore */ controlsUrl)
  const loaderUrl = '/vendor/three/addons/loaders/GLTFLoader.js'
  const { GLTFLoader } = await import(/* @vite-ignore */ loaderUrl)

  const width = container.clientWidth || 800
  const height = container.clientHeight || 480
  const dark = !!options.dark

  const renderer = new THREE.WebGLRenderer({ antialias: true })
  renderer.setSize(width, height)
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
  container.appendChild(renderer.domElement)
  renderer.domElement.style.display = 'block'
  renderer.domElement.style.maxWidth = '100%'

  const scene = new THREE.Scene()
  scene.background = new THREE.Color(dark?0x93a5b2:0xc6d6df)
  scene.fog = new THREE.FogExp2(scene.background,.0006)
  renderer.toneMapping=THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure=1.08
  renderer.shadowMap.enabled=true
  renderer.shadowMap.autoUpdate=false
  renderer.shadowMap.type=THREE.PCFSoftShadowMap
  const camera = new THREE.PerspectiveCamera(43, width / height, .08, 8000)
  const controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping=true
  controls.maxPolarAngle=Math.PI/2.12
  controls.minDistance=1.25
  controls.maxDistance=1400
  const sun=new THREE.DirectionalLight(0xffedd3,2.48)
  sun.castShadow=true
  sun.shadow.mapSize.set(2048,2048)
  Object.assign(sun.shadow.camera,{near:5,far:1650})
  sun.shadow.normalBias=.025
  sun.shadow.bias=-.000022
  scene.add(new THREE.HemisphereLight(0xc4e2ff,0xd8ae86,1.21),sun,sun.target)
  const kit=stationKit(THREE)
  let site,sand
  try {
    const [gltf,map,industrial]=await Promise.all([
      new GLTFLoader().loadAsync(options.modelUrl),
      new THREE.TextureLoader().loadAsync('/vendor/models/sand03.jpg'),
      new GLTFLoader().loadAsync('/vendor/models/industrial.glb')
    ])
    const yard=kit.industrial(industrial.scene)
    yard.position.set(320,0,-404)
    scene.add(yard)
    site=gltf.scene
    sand=map
  } catch(err){
    controls.dispose()
    renderer.dispose()
    renderer.domElement.remove()
    throw err
  }
  scene.add(site)
  const fields=options.site?.arrays || []
  const elevation=buildField(THREE,kit,scene,site,fields,sand)
  const labels=new THREE.Group()
  scene.add(labels)
  function badge(text,color,w=38) {
    const canvas=document.createElement('canvas')
    canvas.width=192; canvas.height=72
    const c=canvas.getContext('2d')
    c.fillStyle=color;c.beginPath();c.roundRect(2,2,188,68,18);c.fill()
    c.font='600 46px Segoe UI';c.fillStyle='white';c.textAlign='center';c.fillText(text,96,52)
    const map=new THREE.CanvasTexture(canvas);map.colorSpace=THREE.SRGBColorSpace
    const tag=new THREE.Sprite(new THREE.SpriteMaterial({map,depthTest:false,transparent:true}))
    tag.scale.set(w,w*.375,1);tag.renderOrder=5
    return tag
  }
  for(const a of fields){
    const [x,n]=a.center,tag=badge(a.id,'#102e40df',37)
    tag.position.set(x,elevation(x,n)+10,-n)
    labels.add(tag)
  }
  const fleet=new Map()
  for (const {id,dock:[x,n,z]} of options.site?.fleet||[]) {
    const second=id==='U02', bay=kit.dock(false,second), rig=kit.aircraft(second)
    const tag=badge(id,second?'#a34718':'#135899',32)
    labels.add(tag)
    bay.root.position.set(x,elevation(x,n),-n)
    scene.add(bay.root,rig.root)
    fleet.set(id,{bay,rig,tag,home:[x,z,-n],heading:second?Math.PI:.12})
  }
  let mode='all',dirty=true,resetCamera=true,animationTime=0
  controls.addEventListener('change',()=>{dirty=true})
  function setView(view){
    mode=view
    resetCamera=true
    dirty=true
  }
  function frame(flying){
    const all=mode==='all',follow=fleet.get(mode)
    labels.visible=all&&controls.getDistance()>115
    routeGroup.visible=all
    if(resetCamera){
      controls.enableDamping=false
      controls.update()
      controls.enableDamping=true
      controls.enablePan=!follow
      if(all){
        const distance=Math.max(596,370/(camera.aspect*Math.tan(camera.fov*Math.PI/360))+134)
        controls.target.set(300,0,-185)
        camera.position.copy(controls.target).add(new THREE.Vector3(-.175,.845,.55).normalize().multiplyScalar(distance))
      }else if(mode==='yard'){
        controls.target.set(320,2,-404)
        const distance=Math.max(187,284/camera.aspect)
        camera.position.copy(controls.target).add(new THREE.Vector3(-.32,.67,1).normalize().multiplyScalar(distance))
      }else if(follow){
        controls.target.copy(follow.rig.root.position)
        camera.position.copy(controls.target).add(new THREE.Vector3(1.66,1.06,1.7))
      }else{
        const [x,n]=(fields.find(a=>a.id==='A03')||fields[0]).center
        controls.target.set(x-7,elevation(x-7,n-45)+2.15,-n+45)
        camera.position.copy(controls.target).add(new THREE.Vector3(-6.6,1.69,5.3))
      }
    }else if(follow){
      const delta=follow.rig.root.position.clone().sub(controls.target)
      camera.position.add(delta)
      controls.target.add(delta)
    }
    controls.update()
    const range=controls.getDistance()
    labels.visible=all&&range>115
    const span=mode==='yard'&&range<340&&range>65?135:range>180?435:range>35?155:range>6?43:12
    if(resetCamera||flying||span!==sun.shadow.camera.right||sun.target.position.distanceTo(controls.target)>span*.24){
      sun.target.position.copy(controls.target)
      sun.position.copy(controls.target).add(new THREE.Vector3(-441,542,337))
      Object.assign(sun.shadow.camera,{left:-span,right:span,bottom:-span,top:span})
      sun.shadow.camera.updateProjectionMatrix()
      renderer.shadowMap.needsUpdate=true
      dirty=true
    }
    resetCamera=false
    if(dirty||flying){
      renderer.render(scene,camera)
      dirty=false
    }
  }

  const routeGroup = new THREE.Group()
  scene.add(routeGroup)

  function drawRoutes(routes) {
    routeGroup.children.forEach(line=>{line.geometry.dispose();line.material.dispose()})
    routeGroup.clear()
    dirty=true
    for (const r of routes || []) {
      const pts = r.points.map(p => new THREE.Vector3(p.enu[0], p.enu[2], -p.enu[1]))
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineDashedMaterial({
          color: r.droneId === 'U01' ? 0x3b82f6 : 0xc2632a,
          dashSize: 12,
          gapSize: 8
        })
      )
      line.computeLineDistances()
      routeGroup.add(line)
    }
  }

  let latest=[], raf=0, disposed=false, lastTime=performance.now()
  function update(states,time) {
    latest=states||[]
    animationTime=time
  }
  function loop(now){
    if(disposed)return
    raf=requestAnimationFrame(loop)
    if(document.hidden)return
    const dt=Math.min(.12,(now-lastTime)/1000)
    lastTime=now
    let flying=false
    for(const [id,drone] of fleet){
      const {rig,bay,tag,home}=drone
      const state=latest.find(s=>s.droneId===id&&s.active)
      const [x,y,z]=state?.xyz||home
      const agl=Math.max(0,y-home[1])
      const airborne=agl>.02
      const u=THREE.MathUtils.smoothstep(agl,0,6)
      const visualY=y+(bay.level+bay.root.position.y-home[1])*(1-u)
      const pos=rig.root.position
      if(pos.x!==x||pos.y!==visualY||pos.z!==z)dirty=true
      const dx=x-(state?.prevE??pos.x),dn=-z-(state?.prevN??-pos.z)
      const moving=airborne&&Math.hypot(dx,dn)>.0001
      if(moving)drone.yaw=Math.atan2(dn,dx)
      const turn=(drone.yaw??drone.heading)-drone.heading
      drone.heading+=Math.atan2(Math.sin(turn),Math.cos(turn))*(1-Math.exp(-8*dt))
      pos.set(x,visualY,z)
      tag.position.set(x,visualY+14,z)
      rig.root.scale.setScalar(mode==='all'?1+u*9:1)
      const t=state?.t??animationTime??now/1000
      rig.animate(t,drone.heading,airborne,moving?1:0,Math.sin(turn)*.14)
      flying ||= airborne
    }
    frame(flying)
  }
  raf=requestAnimationFrame(loop)

  function onResize() {
    if (disposed) return
    dirty=true
    if(mode==='all'||mode==='yard')resetCamera=true
    const w = container.clientWidth || width
    const h = container.clientHeight || height
    renderer.setSize(w, h)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
  }
  const resizeObserver = new ResizeObserver(onResize)
  resizeObserver.observe(container)

  return {
    update,
    drawRoutes,
    setView,
    resize: onResize,
    dispose() {
      disposed = true
      cancelAnimationFrame(raf)
      resizeObserver.disconnect()
      controls.dispose()
      scene.traverse(o=>{o.geometry?.dispose();o.material?.map?.dispose();o.material?.dispose();if(o.isInstancedMesh)o.dispose()})
      renderer.dispose()
      routeGroup.clear()
      if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement)
    }
  }
}
