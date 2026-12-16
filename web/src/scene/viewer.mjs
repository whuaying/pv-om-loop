/**
 * 三维查看器（不依赖 Vue）：three.js 本地 vendor 加载。
 *
 * mount(container, options) → api { update, dispose }
 * - options: { modelUrl, droneUrl, dark }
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
  scene.background = new THREE.Color(dark ? 0x0f172a : 0xcfe3ef)
  scene.fog = new THREE.Fog(scene.background, 1200, 2600)

  const camera = new THREE.PerspectiveCamera(55, width / height, 1, 4000)
  camera.position.set(-260, 240, 420)

  const controls = new OrbitControls(camera, renderer.domElement)
  controls.target.set(300, 0, -160)
  controls.enableDamping = true
  controls.maxPolarAngle = Math.PI / 2.05
  controls.minDistance = 60
  controls.maxDistance = 1600
  controls.update()

  scene.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 1.15))
  const sun = new THREE.DirectionalLight(0xffffff, 1.6)
  sun.position.set(-300, 500, 300)
  scene.add(sun)

  // 加载失败提示（保留画布与二维回退由调用方决定）
  function loadModel(url) {
    return new Promise((resolve, reject) => {
      new GLTFLoader().load(url, gltf => resolve(gltf.scene), undefined, reject)
    })
  }

  const site = await loadModel(options.modelUrl)
  scene.add(site)

  const droneTemplate = await loadModel(options.droneUrl)
  const drones = new Map()
  for (const id of ['U01', 'U02']) {
    const d = droneTemplate.clone(true)
    d.name = id
    d.scale.setScalar(6)
    d.visible = false
    scene.add(d)
    drones.set(id, d)
  }

  const routeGroup = new THREE.Group()
  scene.add(routeGroup)

  function drawRoutes(routes) {
    routeGroup.clear()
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

  /** 无人机位置：states = scene/geometry.js droneStates() 的输出 */
  function update(states) {
    for (const s of states || []) {
      const d = drones.get(s.droneId)
      if (!d) continue
      d.visible = true
      d.position.set(s.xyz[0], s.xyz[1], s.xyz[2])
      // 机头朝向：与移动方向一致的近似——直接面向下一采样点，演示足够
      if (s.active) d.rotation.y = Math.atan2(-(s.enu[1] - (s.prevN ?? s.enu[1])) || 0.0001, s.enu[0] - (s.prevE ?? s.enu[0]))
      s.prevE = s.enu[0]
      s.prevN = s.enu[1]
    }
  }

  let raf = 0
  let disposed = false
  function loop() {
    if (disposed) return
    raf = requestAnimationFrame(() => {
      if (disposed) return
      if (!document.hidden) {
        controls.update()
        renderer.render(scene, camera)
      }
      loop()
    })
  }
  loop()

  function onResize() {
    if (disposed) return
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
    resize: onResize,
    dispose() {
      disposed = true
      cancelAnimationFrame(raf)
      resizeObserver.disconnect()
      controls.dispose()
      renderer.dispose()
      routeGroup.clear()
      if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement)
    }
  }
}
