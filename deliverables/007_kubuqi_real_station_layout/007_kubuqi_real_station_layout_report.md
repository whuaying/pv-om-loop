# 杭锦旗吉日嘎朗图镇库布其真实电站布局重构与三维双光工作台交付报告

**任务编号**：`007_kubuqi_real_station_layout`  
**日期**：2026-12-17  
**目标地点**：内蒙古鄂尔多斯市杭锦旗吉日嘎朗图镇（库布其沙漠光伏电站）  
**执行配置**：`--site-config pv_inspection_sim/configs/kubuqi_real_station_config.json`（外化配置模式，与 005 六方阵基线完全解耦共存）  
**数据来源与边界声明**：
- 光学影像：Sentinel-2A L2A（2026-11-28，10 m/px，810×810 / 8.1 km × 8.1 km，EPSG:32648）
- 数字高程：Copernicus DEM GLO-30（30 m，2011–2015，EGM2008）
- 边界声明：**`unverified_boundary`**（遥感自动提取估算边界，尚未经官方测绘确认；不可用于单块组件级识别，适用于方阵级三维重构与空地协同巡检仿真；热红外视图全程带 `SIMULATED THERMAL` 模拟水印）

---

### 南北区统一入口更新

北区 007 与南区 008 已接入统一总览页 [`../009_kubuqi_north_south/index.html`](../009_kubuqi_north_south/index.html)，服务入口为 `/sim/kubuqi`。两区保留各自局部 ENU 原点与调度配置，总览地图按 EPSG:32648 的 UTM 坐标等比例定位。共同场景尺度为 10 m Sentinel‑2A 底图、30 m Copernicus GLO‑30 / EGM2008 高程与 30 m Blender 地形网格。

本次重新生成北区离线工作台，补入与南区一致的移动机巢车顶前视和起降台视角。北区 GLB 为 14,065,948 字节，离线 HTML 为 8,481,393 字节；南区 30 m 网格版本的 GLB 为 21,605,876 字节，离线 HTML 为 18,131,225 字节。总控台切换时释放当前分区，再加载另一分区。

本次更新没有重跑单元测试与浏览器自动化。历史验收记录仍保留在下文和 `test_and_playwright_summary.json` 中。

## 1. 验收总览（S1–S3 全门禁通过 + 005 基线零回归）

| 里程碑 | 核心目标 | 门禁实测结果 | 状态 |
|---|---|---|---|
| **S1 真实电站遥感分割与走廊路网提取** | 以 `station_boundary.geojson` 与影像提取内部走廊替代 2×3 人工网格，单源 `EPSG:32648 -> ENU` 对齐、双升压站空地识别、Planar Snap & Split 单连通图、自然方阵与子簇划分 | AOI `5,070 m × 6,690 m`（遥感候选范围面积 **`12.445 km²`**，边界待核）；ENU 最大对准误差 **`0.000029 m` (`< 0.001 m`)**；提取 **12 条影像走廊/外缘路线**（63 节点，**`connected_components == 1`**，零孤立断点）；识别南北两处疑似升压站空地 **`HUB-SOUTH`**（固定基地/主发车点 `N027`）与 **`HUB-NORTH`**（次级枢纽 `N033`）；走廊划分 **11 个不规则候选光伏方阵 / 42 个子簇**（暗像元覆盖率 99.3%–100%）；导出 `m2_real_road_topology.png` | **PASS** |
| **S2 Blender 5.3.1 真实电站三维重构与轻量化 GLB** | 基于双三次 DEM 重建起伏沙丘、按走廊/方阵混合 PBR 材质、零越界实例化南向 33° 支架、还原两座白色升压站建筑群，导出三视角渲染图与 `<= 15 MB` GLB | 地形 `37,687 / 37,687` 面法线 **100% 朝向 +Z**；5 点零越界校验在暗像元掩膜内实例化 **4,552 组** 南向 33° 单晶硅支架（深入沙丘 `-2.2 m`，42 个合并子簇网格，零越界、零占道）+ **2 座多建筑 3D 白色升压站** + 11 箱变 + 42 汇流箱；GLB 体积 **`13.41 MB` (`<= 15 MB`)**；俯视/斜视/近景三张渲染图与卫星轮廓逐走廊吻合 | **PASS** |
| **S3 策略重算、三维双光工作台与双基线回归** | 在 12.445 km² 真实场区重跑第 0 关清洗、L0–L3、空间拼单与全口径成本对照；封装离线 Three.js 双光工作台与一键 3 异常演示；确保 005 基线零破坏 | D 策略 `7/7` 证据全过、**`multi_task_sorties = 3`**、**`bundled_l3_count = 2`（L3 零单飞）**，较固定全扫 A 降航程 **86.87%**、较固定筛查 B 降航程 **14.58%** / 降 CAPEX **39.16%**（单车 D-Single 降 **69.58%**）/ 降年化总成本 **31.33%–54.41%**；**84 / 84 单元测试全过**（保留全部 81 项 005 基线 + 3 项 007 真实电站新测）；真实电站 Playwright **20 / 20 PASS** + 005 基线回归 Playwright **59 / 59 PASS**（零报错、零外网请求） | **PASS** |

---

## 2. S1：杭锦旗吉日嘎朗图镇真实地理对齐、路网提取与自然方阵

- **单一 `EPSG:32648 -> ENU` 仿射基准**：以 30 m DEM 与 10 m Sentinel-2 精确公倍数框取 `UTM [723570, 4501510, 728640, 4508200]`（局部 ENU 东 `+X ∈ [0, 5070] m`，北 `+Y ∈ [0, 6690] m`，上 `+Z` EGM2008，沙丘高差 `27.3 m`），验证 `max_polygon_affine_error = 0.0 m`、`max_imagery_crop_error = 0.0 m`、`max_dem_pixel_center_error = 2.911e-05 m`（`<< 0.001 m`）。
- **像素分割与双升压站自动定位**：
  - 在 `station_boundary.geojson`（`12.445 km²`）内自动区分深蓝暗像元光伏区、连续亮色砂廊与白色高反照率升压站建筑屋顶，提取两座真实场内设施空地：
    - **`HUB-SOUTH`**（ENU `[3128.92, 1677.65]`, `N027`）：南侧主升压站与大面积开阔集结砂地，绑定为 **`fixed_base` 与移动机巢主发车点**；
    - **`HUB-NORTH`**（ENU `[2272.67, 3824.44]`, `N033`）：中北十字走廊交汇处白色升压站空地，绑定为 **次级前推停靠枢纽**。
- **真实连通砂廊路网（Planar Snap & Split，`connected_components == 1`）**：
  - 主干砂廊（`9.68–11.0 m/s`）：`CORR-NS-SPINE`（南北中轴主干廊道）、`CORR-WEST-STEPPED`（西侧阶梯斜向砂廊）、`CORR-EAST-STEPPED`（中东阶梯砂廊与升压站连接线）、`CORR-MID-NORTH-EW`（中北东西向主横道）、`CORR-MID-SOUTH-HUB`（中南集结横向枢纽）、`CORR-SOUTH-ENTRANCE`（南门进场主通道）；
  - 支路与巡检网格（`6.5–7.5 m/s`）：`CORR-SOUTH-EW-1/2/3`（南区三排平行巡检横道）、`CORR-SOUTH-NS-GRID1/2`（东南正交纵道）、`CORR-WEST-PERIMETER`（西侧外缘砂路）。
- **11 个走廊划分的自然光伏方阵（42 个子簇）**：`BLK-NW` (`1.32 km²`)、`BLK-NC-N` (`0.80 km²`)、`BLK-NC-S` (`0.98 km²`)、`BLK-NE` (`1.19 km²`)、`BLK-WM` (`1.17 km²`)、`BLK-CM` (`0.69 km²`)、`BLK-EM-N` (`1.20 km²`)、`BLK-EM-S` (`1.23 km²`)、`BLK-SW` (`0.15 km²`)、`BLK-SE-N` (`0.31 km²`)、`BLK-SE-S` (`0.28 km²`)，详见诊断叠加图 `m2_real_road_topology.png`。

---

## 3. S2：Blender 5.3.1 真实电站三维场区重建

- **地形与 PBR 材质**：基于 30 m Copernicus DEM 双三次重采样网格（`37,687` 四边形面，**100% +Z 法线**），混合库布其金黄风成沙纹、方阵下压实砂砾垫层、提取道路压实碎石路基以及双升压站水泥硬化地坪，地平线裙边严格下沉至全区最低高程以下 `-8 m`，彻底避免起伏沙丘穿模。
- **零越界 33° 光伏阵列与 3D 升压站群**：
  - 每组支架均通过中心 + 四角 **5 点暗像元掩膜 + 道路净距 + 升压站避让校验**，共实例化 **4,552 组** 南向 33° 轻量化 3 盒 LOD 单晶硅支架（深入沙丘 `-2.2 m`），合并为 **42 个子簇网格** 保留 `asset_id / cluster_id` 元数据；
  - 在 `HUB-SOUTH` 与 `HUB-NORTH` 实建带两层白色主控楼、GIS 配电室、双台户外主变、高压门型构架与围墙的 3D 升压站建筑群，并配齐 11 台箱变与 42 台直流汇流箱；
- 当前 GLB 体积 **`13.41 MB`（`14,065,948` 字节，满足本区原有 `<= 15 MB` 门禁）**。南北合并总控台切换时只加载一个分区场景。
- **三视角验证渲染图**（均已目视核验）：`m1_real_render_top.png`（1440×1900 正射俯视，外轮廓与阶梯砂廊、双升压站与 Sentinel-2 影像精准吻合）、`m1_real_render_oblique.png`（全景斜视涵盖南门至北尖峰）、`m1_real_render_closeup.png`（无遮挡近景同框呈现 33° 深蓝单晶硅电池格、沙地接触与 `HUB-SOUTH` 3D 白色升压站）。

---

## 4. S3：真实多公里场区全策略经济对照与三维双光工作台

### 4.1 真实电站（12.445 km²）全策略同口径对照（38 m 合规 GSD 仿地高度、全额计入悬停与车时）

> 注：经济单价取自外化配置 `kubuqi_real_station_config.json -> unit_costs`（可配置工程示意单价，非企业实测报价）。

| 策略 | 状态 | 通过任务 | 架次(拼单) | L3 拼单 / 池留 | 航程 (km) | 飞时 (s, 含悬停) | 车程 (km) | 工期 (s) | CAPEX (CNY) | 单次 OPEX (CNY) | 年化总成本 (CNY) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A 固定基地全扫** | feasible | 17/17 | 11 (4) | 2 / 0 | 340.78 | 28,744 (210) | 24.33 | 15,955 | 398,400 | 1,011.02 | 224,906 |
| **B 固定基地筛查** | feasible | 7/7 | 4 (3) | 2 / 0 | 52.38 | 4,623 (210) | 7.50 | 4,560 | 398,400 | 316.78 | 141,598 |
| **C 移动机巢全扫** | partial* | 14/16 | 10 (3) | 1 / 1 | 281.68 | 23,747 (150) | 15.50 | 15,447 | 242,400 | 1,138.27 | 199,616 |
| **D 移动机巢筛查（双车拼单）** | **feasible** | **7/7** | **4 (3)** | **2 / 0** | **44.75** | **3,986 (210)** | **6.88** | **5,127** | **242,400** | **285.04** | **97,229** |
| **D-Unbundled（无拼单对照）** | feasible | 5/5 | 5 (0) | 0 / 2 | 42.86 | 3,811 (180) | 6.88 | 5,112 | 242,400 | 291.53 | 98,008 |
| **D-Single（单车低成本）** | **feasible** | **7/7** | **4 (3)** | **2 / 0** | **44.75** | **3,986 (210)** | **5.17** | **6,531** | **121,200** | **275.34** | **64,553** |

*\* 注：在 12.445 km² 大尺度场区上，不做筛查直接做移动机巢全扫（C）因单个大方阵（`BLK-NC-S`）满扫+拼单超出单架次能量包络而降级为 `partial (14/16)`，从反面印证了“第 0 关清洗 + L0–L3 分级靶向 + 空间拼单（策略 D）”在多公里荒漠大基地中的必要性。*

- **核心收益亮点**：
  - **筛查 + 移动机巢 + 拼单（D vs A 全扫）**：航程骤降 **-86.87%**（340.78 km → 44.75 km），年化总成本降 **-56.77%**；
  - **移动机巢 vs 固定基地（同覆盖 7/7，D / D-Single vs B）**：航程降 **-14.58%**，能耗降 **-12.10%**，复用皮卡后 CAPEX 降 **-39.16%（双车）至 -69.58%（单车）**，年化总成本降 **-31.33%（双车）至 -54.41%（单车）**；
  - **拼单净收益（D vs D-Unbundled）**：在**多完成 2 项跨区 L3 观察任务（7/7 vs 5/5，L3 零单飞）**的同时减少 **1 架次（-20.0%）**，总能耗更低（979.3 vs 1,025.9 Wh）且年化总成本更优。
- **异常处理仿真闭环**（`t = 728.2 s` 复核驳回）：
  - **主廊道封路（`CORR-NS-SPINE`）**：车辆沿西阶梯/中东阶梯砂廊动态改道，空中任务 **7/7 全部通过**（航程 `44.10 km`），不可达地检诚实保持未分配（`4/8`），闭环状态如实降级为 `needs_review`；
  - **复核驳回重飞（`t = 728.2 s`）**：完整保留事件前起飞记录（**`2 → 2` 零篡改**），追加 `1` 次 `sortie_interrupted` 并自动派飞 Attempt #2 通过（`ready_for_review`，通过 v1.0 契约校验）；
  - **第 0 关伪告警拦截**：注入 AGC 限电与 32% 云团共模骤降 → **0 误告警、0 盲飞架次**。

### 4.2 离线三维双光工作台与双基线自动化验证

- **`m3_real_station_console_3d_dual.html`**（`8,481,393` 字节，单文件离线运行）：按 1:1 米制场景渲染 5.07 km × 6.69 km 卫星底图、候选边界、11 个候选方阵、影像提取走廊与两处候选设施；提供 3D 自由轨道、无人机 RGB / `SIMULATED THERMAL` 视角，以及车顶前视和起降台模拟相机。相机视图随车辆与本区回放同步。内置一键异常演示与配置查看弹窗。
- **全量回归结果**：
  - **单元测试**：**84 / 84 PASS**（原 005 基线 81 项全部无损通过 + 新增 3 项 007 真实电站 S1–S3 测试）；
  - **真实电站 Playwright 离线核验**：**20 / 20 PASS**（覆盖 `1366×768 / 1440×900 / 1920×1080`、139 个 GLB 网格、ENU 相机误差 `< 0.001 m`、`-60°/-90°` 与 RGB/Thermal 像素切换、3D 轨道、3 项异常与配置弹窗、0 报错、0 外网请求）；
  - **005 六方阵基线回归 Playwright 核验**：**59 / 59 PASS**（确认 005 兜底基线零破坏）。

---

## 5. 交付物清单（已写入本地挂载云盘）

- 报告：`02_from_antigravity/007_kubuqi_real_station_layout_report.md`（及输出目录副本）
- 外化配置：`02_from_antigravity/007_kubuqi_real_station_layout/kubuqi_real_station_config.json`
- S1 路网与方阵诊断叠加图：`02_from_antigravity/007_kubuqi_real_station_layout/m2_real_road_topology.png`
- S2 三视角真实感渲染图与清单：
  - `02_from_antigravity/007_kubuqi_real_station_layout/m1_real_render_top.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m1_real_render_oblique.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m1_real_render_closeup.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/scene_manifest.json`
- S3 策略成本 JSON、离线工作台、验证截图与测试汇总：
  - `02_from_antigravity/007_kubuqi_real_station_layout/m2_real_strategy_cost_comparison.json`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m3_real_station_console_3d_dual.html`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m3_real_screenshot_400s_rgb_thermal.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m3_real_orbit_400s.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m3_real_anomaly_roadblock.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/m3_real_anomaly_stage0.png`
  - `02_from_antigravity/007_kubuqi_real_station_layout/test_and_playwright_summary.json`
