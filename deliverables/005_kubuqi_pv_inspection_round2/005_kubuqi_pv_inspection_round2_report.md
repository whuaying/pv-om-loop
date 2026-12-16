# 库布其六方阵光伏智能巡检第二轮改造执行报告

**任务编号**：`005_kubuqi_pv_inspection_round2`  
**日期**：2026-12-16  
**执行环境**：Windows 11 · Python 3.12.16 (`pv-inspection-stage3`) · Blender 5.3.1 · Edge 144.0.3719.104 · Playwright Core 1.56.1 · Three.js 0.170.0 (离线内联)  
**边界状态**：`unverified_boundary`（未修改团队总站仓库 `pv-om-loop`，仅冻结 v1.0 契约；所有代码均在本地独立工作区 `D:\LDfiles\saidao_4\kubuqi_round2\work` 实现并验证，不污染原基线及云盘）

---

## 1. 验收总览（M1–M4 全部门禁通过）

| 里程碑 | 核心目标 | 门禁实测结果 | 状态 |
|---|---|---|---|
| **M1 统一 ENU 坐标与真实感 3D 场区** | 单一 `EPSG:32648` 仿射变换消除 1.2–1.8 km 南北偏移与 15 m 半像元误差；Blender 5.3.1 生成 4 m 双三次连续沙丘与实例化 33° 光伏阵并导出轻量 GLB | ENU 最大对准误差 `0.000035 m` (`< 0.001 m`)；地形 `33,750 / 33,750` 面法线 **100% 朝向 +Z**；1,639 组南向 33° 支架 + 36 汇流箱 + 6 箱变；`kubuqi_6array_inspection.glb` 体积 8.97 MB；三视角 PNG 渲染完成 | **PASS** |
| **M2 路网连通、移动机巢、四级告警与空间拼单** | Planar Snap & Split 补齐 6 处交叉口、`fixed_base` 绑回 `N001`、主/支路分级与绕行、一车双机交错放飞与换电队列、第 0 关清洗 + L0–L3 四级分级、组串簇粒度、同区共享/跨区 L2+L3 拼单、悬停与车时全口径成本核算 | `connected_components == 1`；`fixed_base = N001 [450, 0]`；单测验证 60%→L1 / 20%→L2 / 10%→`pending_l3_pool` (0 单飞) / AGC·云团共模·沙尘过滤；D 策略航程较 R1 降 **46.52%**、架次降 **25.0%**、车程降 **27.71%**、工期降 **27.37%**，`multi_task_sorties = 1`；输出 A/B/C/D/D-VTOL/D-Single/D-Unbundled 完整指标 JSON | **PASS** |
| **M3 Three.js 实时三维机载双光工作台（含 V2.0 一键异常与外化配置）** | 以离线 Three.js WebGL 实时 3D 双光相机取代 22×12 卫星裁切，支持 `-90° / -60°` 云台切换、RGB / `SIMULATED THERMAL` Ironbow 着色、2D 鸟瞰 / 3D 自由轨道切换，并内置 V2.0 一键异常演示与外化 JSON 配置查看 | **81 / 81** 单元测试全过（含 71 项基线 + 10 项 Round 2/V2.0 新测试）；**59 / 59** Playwright 浏览器检查全过，覆盖 `1366×768` / `1440×900` / `1920×1080` 首屏可见性、实时 3D GLB 加载（116 网格）、RGB/热红外像素切换、`-60°/-90°` 俯仰切换、3 项异常一键演示与配置弹窗、ENU 对准误差 `0.000 m`、离线零外网请求、零运行时错误 | **PASS** |
| **M4 v1.0 契约冻结与不可变事件溯源** | 强制 `schema_version: "1.0"`、补齐移动机巢/尝试/驳回/重排字段、修复在途重排抹除历史起飞记录的问题、本地 API 支持空地移动机巢场景 | `validate_airground_plan` 与 `PlannerAPI` 全量通过；复飞案例中事件前起飞记录由旧版 `2→1` 修正为 **`2→2`（零篡改）**，新增 `sortie_interrupted` 事件与 `interrupted_sorties` 记录 | **PASS** |

---

## 2. M1：统一坐标系与真实感三维光伏场区建模

### 2.1 单一数据源与坐标对齐 (`geo_enu.py` + `kubuqi_site.py`)
- **废弃旧 GeoJSON 与南向 Y 翻转**：新建 `pv_inspection_sim/airground/geo_enu.py`，直接从 `kubuqi_satellite.tif`、`candidate_mask.tif` 与 `dem.tif` 读取统一 `EPSG:32648` `rasterio.Affine` 变换，以六方阵西南角 `(725940.0, 4503820.0)` 为局部 ENU 原点，全链路（规划器、地形网格、Blender 场景、Three.js 相机、2D 鸟瞰）统一采用 **东 +X ∈ [0, 900] m、北 +Y ∈ [0, 600] m、上 +Z (EGM2008)**。
- **消除 15 m 半像元基准差**：对 30 m Copernicus DEM 采用显式像元中心坐标 `transform * (col + 0.5, row + 0.5)` + `scipy.ndimage.map_coordinates(..., order=3)` 双三次重采样，生成 30 m 规划网格（21×31，南到北行序）与 4 m 连续沙丘三维网格（151×226，33,750 四边形面）。
- **组串簇空间映射**：6 个 300 m 候选方阵细分为 **36 个 150 m × 100 m 组串子簇**（每格 `CL01..CL06`，每簇对应 2 条组串），在 `scenario.json`、Blender 网格 `extras` 及 Three.js 热红外热点层间保持精确 `asset_id / cluster_id / string_id` 映射。
- **门禁实测**：`max_polygon_affine_error_m = 0.0 m`，`max_imagery_crop_error_m = 0.0 m`，`max_dem_pixel_center_error_m = 3.51e-05 m`（`<< 0.001 m`）；6 格暗像元占比与源掩膜逐格吻合（R11-C14: 0.9978, R11-C15: 0.9822, R11-C16: 0.5878, R12-C14: 0.9644, R12-C15: 0.7033, R12-C16: 0.8822）。

### 2.2 Blender 5.3.1 真实感三维建模与渲染 (`pbr_textures.py` + `create_scene.py`)
- **中文环境安全**：全部着色器检索均使用 `node.type == "BSDF_PRINCIPLED"`，在中文 Blender 5.3.1 后台（`--factory-startup --python-exit-code 1`）稳定运行。
- **暗像元掩膜驱动 PBR 材质混合**：基于像元级 Sentinel-2 暗像元掩膜混合库布其金黄色风成沙纹 PBR（含切线空间法线与粗糙度贴图）和压实碎石路基/运维主支路 PBR。
- **随形实例化 3D 光伏支架与电气设备**：
  - 依据暗像元掩膜共实例化 **1,639 组** 南向 33° 倾角、2 排竖装（22 m × 4.4 m）、8 m 行距的单晶硅深蓝光伏支架（含细网格单晶硅电池片/主栅/铝合金边框微纹理），每组配备 3 根深入沙丘地形 `-1.25 m` 的镀锌钢桩基与主梁（无悬空、无穿模），并在 `R12-C15` / `R11-C16` 保留真实的裸露沙丘空隙。
  - 布置 **36 台直流汇流箱**（每组串簇 1 台）与 **6 台 35 kV 箱式变电站**（每候选方阵 1 台）。
  - 采用库布其纬度（~40.65°N）东南向太阳光照与晴朗荒漠天空，导出三张验证渲染图（`m1_render_top.png`、`m1_render_oblique.png`、`m1_render_closeup.png`）并将 36 簇合并导出为轻量 WebGL 就绪 GLB（`8.97 MB`，地形 33,750 面法线 **100% 朝向 +Z**）。

---

## 3. M2：路网拓扑、四级告警分级、空间拼单与全口径成本对照

### 3.1 路网与移动机巢升级
- **Planar Snap & Split**：自动求交并打断 `SIM-H1..H3` 与 `SIM-V1..V4` 的 6 处缺失交叉口，路网连通分量由 `3` 降为 **`1`**（20 节点）。
- **固定基地节点修复**：`fixed_base` 明确投影并绑定至 **`N001` (`[450.0, 0.0]`)**，修正旧版误绑 `N018 [750, 300]` 的缺陷。
- **主/支路速度分级与动态绕行**：主干道（`SIM-H1/H2/H3/V1/V4`）限速 `9.0 m/s`，内部沙地支路（`SIM-V2/V3`）限速 `4.5 m/s`，采用按通行时间加权的 Dijkstra 最短路（自动避开低速沙地支路）；`SIM-H2` 封路事件下车辆动态改道并完成全部 5/5 空中任务，不可达地检显式标记为 `unassigned` (`needs_review`)。
- **一车双机交错放飞与换电队列**：支持单台移动机巢车双机 30 s 交错并行起飞（在 `D-Unbundled` 实测 `V02-U01` 与 `V02-U02` 同车并发）及 `180 s` 车载双通道电池换充队列。

### 3.2 第 0 关清洗、L0–L3 四级告警引擎与空间拼单
- **第 0 关气象与工况清洗**：实装 AGC/AVC 限电拦截、多逆变器/组串云团共模压降统计识别（及显式标记）拦截、极端大风/沙尘暴（`≥15 m/s`）熔断并触发灾后 L0 普查建议。
- **四级告警闭环**：
  - **L1 紧急红**（降幅 `>50%` / 开路归零 / 拉弧 / 过温）：优先级 100，`≤2 h` 应急响应；
  - **L2 中度黄**（`15%–50%` 持续压降或 `≥12%` 压降热斑）：优先级 80，`24–48 h` 组串簇靶向复核并触发 L3 拼单；
  - **L3 观察蓝**（`5%–15%` 缓慢衰减）：强制进入 `pending_l3_pool`（`solo_flight_prohibited=True`，**0 单独起飞**），仅在邻近 L2/L1/L0 架次续航余量内顺路捎带；
  - **L0 常态绿**：周期到期（≥5 天）或灾后全场体检。
- **组串簇靶向与空间拼单效果**：
  - `R11-C16`（3 个告警簇）与 `R12-C16`（2 个告警簇）仅飞靶向子簇路径，摆脱每架次 3,600 m 盲扫；
  - `R12-C15` 通过 `allow_shared_evidence_merge=True` 合并 L2 复核与 L0 周期补扫，并跨区顺路捎带邻近 `R11-C15-CL04` 的 L3 观察点，形成 `same_cell_and_l3_rideshare` 三合一拼单架次（`multi_task_sorties = 1`）。

### 3.3 新旧 D 策略指标对比（Round 1 vs Round 2）

| 指标 | Round 1 原版 D | Round 2 新版 D | 变化幅度 / 说明 |
|---|---:|---:|---|
| 路网连通分量 / 固定基地节点 | 3 / `N018 [750,300]` | **1 / `N001 [450,0]`** | 6 处路口全连通，基地节点纠偏 |
| 计划/证据通过空中任务数 | 4 / 4 | **5 / 5** | 含跨区拼单完成的 L3 任务（零单飞） |
| 飞行架次 / 多任务拼单架次 | 4 / 0 | **3 / 1** | **-25.0%** 架次，同区合并 + 跨区 L2+L3 拼单 |
| 无人机总航程 (m) | 17,593.215 | **9,409.153** | **-46.52%**（组串簇靶向 + 空间拼单） |
| 飞行总时长 (s) | 报表 1,787.884（漏计 135 s 悬停；实飞 1,922.884） | **1,112.338（含全部 150 s 悬停）** | 较实飞 **-42.15%**，悬停全额计入 |
| 仿真飞行能耗 (Wh) | 537.177 | **307.831** | **-42.69%** |
| 车辆行驶距离 (m) | 2,490.0 | **1,800.0** | **-27.71%**（主干道时权最优） |
| 车时拆解（行车 / 展收 / 驻停等待） | 仅计行车，无拆解 | **200.0 s / 540.0 s / 1,343.5 s** | 全口径 `vehicle_total_time_s = 2,083.5 s` |
| 总工期 Makespan (s) | 2,003.370 | **1,455.132** | **-27.37%** |
| 复飞重排事件前起飞数 | 2 → 1（篡改历史） | **2 → 2（不可变保留）** | 补记 `sortie_interrupted` |

### 3.4 Round 2 全策略同口径对照（统一 ENU、全口径悬停与车时、可配置 CAPEX/OPEX 参考表）

> 注：下表货币指标基于 `DEFAULT_UNIT_COST_TABLE`（可配置工程示意单价，非企业实测报价；无单价调用 `cost_drivers` 时仍保持 `currency = null`）。

| 策略 | 状态 | 通过任务 | 架次(拼单) | 航程 (km) | 飞时 (s, 含悬停) | 车程 (km) | 车总时 (s) | 工期 (s) | CAPEX (CNY) | 单次 OPEX (CNY) | 年化总成本 (CNY) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A 固定基地全扫** | feasible | 10/10 | 6 (3) | 28.431 | 3,035.9 (150) | 3.105 | 2,631.7 | 2,631.7 | 311,200 | 188.29 | 103,507 |
| **B 固定基地筛查** | feasible | 5/5 | 3 (1) | 10.752 | 1,246.6 (150) | 1.605 | 1,288.3 | 1,288.3 | 311,200 | 92.68 | 92,033 |
| **C 移动机巢全扫** | feasible | 10/10 | 6 (3) | 27.354 | 2,928.2 (150) | 1.800 | 4,208.2 | 2,204.0 | 201,200 | 180.01 | 73,913 |
| **D 移动机巢筛查（双车拼单）** | feasible | **5/5** | **3 (1)** | **9.409** | **1,112.3 (150)** | 1.800 | 2,083.5 | **1,455.1** | **201,200** | **90.89** | **63,219** |
| **D-Unbundled（无拼单对照）** | feasible | 4/4 | 4 (0) | 10.866 | 1,250.2 (135) | 1.800 | 1,956.9 | 1,328.6 | 201,200 | 92.72 | 63,438 |
| **D-Single（单车低成本）** | feasible | **5/5** | **3 (1)** | **9.409** | **1,112.3 (150)** | **1.605** | 2,061.8 | 2,061.8 | **100,600** | **89.82** | **36,934** |

- **拼单净收益（D vs D-Unbundled）**：在**多完成 1 项跨区 L3 巡检任务（5 vs 4）**的前提下，仍减少 **1 架次（-25%）**、减少航程 **1,457.2 m（-13.4%）**、减少飞行时长 **137.9 s** 与能耗 **70.6 Wh**。
- **移动机巢 vs 固定基地（同覆盖 5/5，D / D-Single vs B）**：航程降低 **12.5%**；复用现有运维皮卡后 CAPEX 降低 **35.3%（双车）至 67.7%（单车）**，年化总成本降低 **31.3%（双车）至 59.9%（单车）**，且单车 34 分钟内完成全部 5 项空中任务与 6 项地检，满足 L1 ≤2 h 与 L2 24–48 h SLA。

---

## 4. M3 与 M4：Three.js 三维双光工作台与 v1.0 契约验证

- **离线三维双光工作台 (`m3_console_3d_dual.html`)**：
  - 内联打包 Three.js 0.170.0 + `GLTFLoader` + `OrbitControls` 与 M1 GLB 模型（`19.98 MB` 单文件，双击 `file://` 离线直接运行，零外网请求）。
  - 实时将 Three.js 透视相机绑定至每架在飞无人机的 ENU `(x, y, z, yaw)`，支持 **`-60° 仿地斜视` / `-90° 垂直俯视`** 实时切换与 **`双光对比` / `RGB 可见光` / `热红外 Thermal`** 着色切换；热红外模式基于自定义 FLIR Ironbow GLSL 着色器在告警方阵组串簇（如 `R12-C15-CL03` 实测峰值 `72.7°C`）渲染局域热斑，并带清晰 **`SIMULATED THERMAL`** 水印与 22°C–78°C 色标条。
  - 主态势区支持 **`2D 鸟瞰` / `3D 自由轨道` / `Blender 渲染`** 三视图切换；顶栏内置 **V2.0 一键异常演示切换栏**（正常基线 D、异常1 `SIM-H2` 封路绕行、异常2 证据驳回不可变重飞、异常3 第 0 关 AGC/云团伪告警拦截）及 **`外化配置 JSON`** 实时查看弹窗。
- **规则与参数全外化（对齐 V2.0 创新性复用标准）**：
  - 新增 `config_loader.py`、`kubuqi_site_config.json` 与 `other_plant_override_example.json`，CLI 支持 `--site-config` 零代码换场区运行（实跑单车+严阈值配置，较固定基地 B 降低 69.4% CAPEX 与 62.0% 年化总成本）。
- **测试与浏览器核验汇总**：
  - **Python 单元测试**：`81 / 81` 全部通过（耗时 ~8.0 s），含全部 71 项基线单测与 10 项 Round 2 / V2.0 专项单测（ENU < 1 mm、单连通分量、`N001` 绑定、主/支路速度路由、L1/L2/L3 阈值、L3 零单飞、Stage-0 清洗、空间拼单降架次降航程、全口径成本、M4 不可变事件溯源与外部 JSON 配置驱动）。
  - **CLI 复跑**：`airground-kubuqi`（默认配置与 `--site-config other_plant_override_example.json`）、`airground`（12 方阵）、`blender-scene` 全部退出码 `0`。
  - **Playwright 自动化核验**：`59 / 59` 全部通过（Edge 144.0.3719.104，离线模式，0 报错，0 外网请求），覆盖 `1366×768`、`1440×900`、`1920×1080` 三种桌面分辨率首屏可见性、所有架次起降半开区间边界与回拖、弹窗同步缩放/键盘/Esc、Three.js GLB 加载与实时 RGB/Thermal/俯仰切换，以及全部 3 项一键异常演示与外化配置弹窗。

---

## 5. 交付物清单（已直接写入本地挂载云盘）

- 报告与 V2.0 评审对齐文档：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2_report.md`（及输出目录内副本）
  - `02_from_antigravity/006_ead_hackathon_rubric_v2_alignment_report.md`（及输出目录内副本）
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/01_数据来源开源授权与赛期新增说明.md`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/02_第三方一键部署与复现指南.md`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/03_五维评审对齐卡与评委答辩准备.md`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/environment_dependencies.txt`
- 外化配置文件：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/kubuqi_site_config.json`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/other_plant_override_example.json`
- M1 渲染图与清单：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m1_render_top.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m1_render_oblique.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m1_render_closeup.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/scene_manifest.json`
- M2 策略与全口径成本指标：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m2_strategy_cost_comparison.json`
- M3 离线三维双光工作台与实拍截图（基线 + 异常演示）：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_console_3d_dual.html`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_screenshot_400s_rgb_thermal.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_orbit_400s.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_modal_thermal_400s.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_screenshot_anomaly_roadblock.png`
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/m3_screenshot_anomaly_stage0.png`
- 测试与 Playwright 核验汇总：
  - `02_from_antigravity/005_kubuqi_pv_inspection_round2/test_and_playwright_summary.json`

## 6. 遗留边界与后续联调前置条件

1. **边界与路网实测待补**：六方阵红线、道路通行等级、停靠点及逆变器/组串拓扑仍为仿真假设（已全程保留 `unverified_boundary` 标签），正式落地需替换企业实测控制点、组串台账与可通行路网。
2. **经济单价待企业校准**：`DEFAULT_UNIT_COST_TABLE` 为可配置工程参考值，正式投标/选型需填入场站真实设备报价与人力班次单价。
3. **总站合入保持 HOLD**：本轮已冻结 `schema_version: "1.0"` 契约与不可变事件流并通过本地 `PlannerAPI` 验证，待 Gemini 与团队复核 M1–M4 交付物后再推进与 `pv-om-loop` 总站仓库的适配器联调。
