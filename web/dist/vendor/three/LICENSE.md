# vendor/three 三方组件说明

- 组件：three.js r170（MIT License，© 2010-2024 three.js authors）
- 来源：npm registry `three-0.170.0.tgz`，含 build/three.module.min.js 与
  examples/jsm 下的 OrbitControls / GLTFLoader / BufferGeometryUtils（裸导入 `three`
  已改写为相对路径，其余字节未改动）
- 引入方式：本地静态文件按需加载，不走 npm、不依赖外网（团队 B 组 viewer.mjs 合同）
- 许可全文见 https://github.com/mrdoob/three.js/blob/dev/LICENSE
