// Shared by the 007 standalone console and the command view extracted from it.
async function installInspectionDetail(model, sun) {
  const T = window.THREE;
  const assets = __DETAIL_ASSETS__;
  const loader = new T.TextureLoader();
  const level = Math.min(8, renderer3d.capabilities.getMaxAnisotropy());
  async function texture(url) {
    const tex = await loader.loadAsync(url);
    tex.wrapS = tex.wrapT = T.RepeatWrapping;
    tex.flipY = false;
    tex.anisotropy = level;
    return tex;
  }
  const [cell, tracks, gravel, rack] = await Promise.all([
    texture(assets.mono), texture(assets.aerial_sand), texture(assets.gravelly_sand),
    new window.THREE_GLTFLoader().parseAsync(
      Uint8Array.from(atob(assets.rack), c => c.charCodeAt(0)).buffer, '')
  ]);
  cell.colorSpace = T.SRGBColorSpace;
  const panels = [], centers = [];
  model.updateMatrixWorld(true);
  model.traverse(obj => {
    if (!obj.isMesh) return;
    const m = obj.material;
    obj.receiveShadow = true;
    obj.castShadow = m.name !== 'Kubuqi_Sand_Gravel_PBR';
    if (m.name === 'Kubuqi_Sand_Gravel_PBR') {
      // Sample in metres. The original baked road and site colours stay underneath.
      m.onBeforeCompile = shader => {
        shader.uniforms.tracks = {value:tracks};
        shader.uniforms.gravel = {value:gravel};
        shader.vertexShader = 'varying vec2 sandXY;\n' + shader.vertexShader.replace(
          '#include <begin_vertex>', '#include <begin_vertex>\nsandXY = (modelMatrix * vec4(position,1.)).xz;');
        shader.fragmentShader = 'varying vec2 sandXY; uniform sampler2D tracks, gravel;\n'
          + shader.fragmentShader.replace('#include <map_fragment>', `
            #include <map_fragment>
            float nearSand = 1.0 - smoothstep(130., 850., length(vViewPosition));
            vec2 uvSand = sandXY.yx;
            float path = texture2D(tracks, uvSand/23.).r;
            float grain = texture2D(gravel, sandXY/4.7).r;
            float patches = texture2D(gravel, mat2(.8,.6,-.6,.8)*sandXY/97.).r;
            float relief = .85*(path-.5) + .68*(grain-.5) + .68*(patches-.5);
            diffuseColor.rgb *= mix(vec3(1.), vec3(1.26,1.30,1.38)*(1.0+relief),nearSand);
          `);
      };
      m.customProgramCacheKey = () => '007-sand';
    }
    if (m.name !== 'MonoSi_PV_Panel_PBR') return;
    m.map = cell;
    m.roughnessMap = null;
    m.roughness = .34;
    m.metalness = .06;
    m.normalScale.set(.09,.09);
    // Sky reflection increases at grazing angles, modulated by the scene lighting.
    m.onBeforeCompile = shader => {
      shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
        float fresnel = pow(1.0-clamp(dot(normal, normalize(vViewPosition)),0.,1.), 4.);
        outgoingLight += vec3(.22,.39,.58) * (fresnel + .028)
                         * min(1., length(irradiance)*.55);
        #include <opaque_fragment>
      `);
    };
    m.customProgramCacheKey = () => '007-glass';
    panels.push(obj);
    const geo = obj.geometry;
    const vertex = i => new T.Vector3().fromBufferAttribute(geo.attributes.position,i).applyMatrix4(obj.matrixWorld);
    // The 007 GLB stores one pair of indexed triangles per tilted 60 m table.
    const ix = geo.index.array;
    for (let i=0; i<ix.length; i+=6) {
      const corners = [...new Set(ix.subarray(i,i+6))].map(vertex).sort((a,b)=>a.x-b.x);
      if (corners.length !== 4) continue;
      const west = corners[0].add(corners[1]).multiplyScalar(.5);
      const east = corners[2].add(corners[3]).multiplyScalar(.5);
      if (Math.abs(west.distanceTo(east)-60) > .1) continue;
      const center = west.clone().lerp(east,.5);
      const pose = new T.Matrix4().makeRotationZ(Math.atan2(east.y-west.y, east.x-west.x));
      centers.push({center, pose:pose.setPosition(center)});
    }
  });
  const source = rack.scene.children[0];
  const rails = new T.InstancedMesh(source.geometry, source.material, centers.length);
  rails.name = 'Local rack detail';
  rails.castShadow = rails.receiveShadow = true;
  rails.frustumCulled = false;
  scene3d.add(rails);
  const anchor = new T.Vector3(Infinity,0,0);
  scene3d.onBeforeRender = (renderer,scene,camera) => {
    // Keep the thermal shader on the original, audited mesh.
    rails.visible = scene.overrideMaterial == null;
    if (!rails.visible || anchor.distanceToSquared(camera.position) < 25) return;
    anchor.copy(camera.position);
    rails.count = 0;
    for (const {center,pose} of centers) {
      if (anchor.distanceToSquared(center) < 210*210) rails.setMatrixAt(rails.count++,pose);
    }
    rails.instanceMatrix.needsUpdate = true;
  };

  if (!orbitControls) return;
  orbitControls.minDistance = 3;
  orbitCamera.near = .15;
  orbitControls.zoomToCursor = true;
  const cast = new T.Raycaster();
  orbitCanvas.addEventListener('dblclick', event => {
    const command = typeof lastMode !== 'undefined';
    if (command && !['all','follow'].includes(lastMode)) return;
    const rect = orbitCanvas.getBoundingClientRect();
    cast.setFromCamera(new T.Vector2(2*(event.clientX-rect.left)/rect.width-1,
      1-2*(event.clientY-rect.top)/rect.height), orbitCamera);
    const hit = cast.intersectObjects(panels,false)[0];
    if (!hit) return;
    if (command) {
      cancelTour();
      view = lastMode = 'all';
      orbitControls.enabled = true;
    }
    orbitControls.target.copy(hit.point);
    orbitCamera.position.copy(hit.point).add(new T.Vector3(-8,5,10));
    orbitControls.update();
  });
}
