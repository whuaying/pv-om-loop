# PV008 · 库布其南区光伏电站三维建模、地形约束调度与移动机巢双视角工作台

> **边界与仿真声明**：本交付物所有场区轮廓、分区边界、道路、电参量、热红外图像及车载相机视图均标记为 **`unverified_boundary` / 遥感估算 / 模拟相机 / `SIMULATED THERMAL` / `SIMULATED DOCK CAM`**，未主张企业权属、装机容量、实测路况或真实告警。

## 1. 数据来源、归因与自包含打包

**南北区共用尺度基准**：EPSG:32648 / 局部 ENU（米，东 +X、北 +Y、上 +Z），Sentinel‑2A 10 m 影像、Copernicus GLO‑30 30 m / EGM2008 高程，以及 30 m Blender 地形网格。两区各自保留局部坐标原点和调度参数，供总览地图按 UTM 坐标统一定位。

工程内已自带无损裁切栅格（`pv_inspection_sim/data/kubuqi_south/`），复现过程不依赖个人绝对路径或外部验证掩膜：

- **光学遥感底图**：`kubuqi_south_satellite.tif`（1056×1155，10 m，EPSG:32648，UTM `[723950, 4483710, 734510, 4495260]`，无损 DEFLATE predictor=2 裁切自 2026-11-28 Sentinel-2A RGB，`max_abs_diff = 0`）。
  - Attribution: *Contains modified Copernicus Sentinel data 2026*.
- **数字高程模型**：`kubuqi_south_dem_30m.tif`（389×356，30 m 双线性重投影至 EPSG:32648，含 60 m 缓冲 `[723890, 4483650, 734570, 4495320]`，100% 有限值，**零旧站 DEM 外推**）。
  - Attribution: *produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.*
  - **施工前 DSM 提示**：Copernicus GLO-30 反映 2010–2018 施工前地表高程，坡度约束与停车坡度门槛仅用于仿真参考，不代表竣工后场内实测路基坡度。
- **坐标对齐与几何验证**：
  - 统一本地 ENU（东 +X / 北 +Y / 上 +Z EGM2008，`10,560 m × 11,550 m`），最大对齐误差 **`3.59e-5 m`（`< 0.001 m`）**。
  - 5 个外轮廓多边形涵盖完整 13 个南区方阵（含东南翼与西北附属块）、50 个子簇，严格留空中央水塘（`0.0943 km²`）及内部沙丘空洞；全部方阵中心、子簇中心与汇流箱均位于有效光伏多边形内。
  - 候选道路 10 条 / 95 节点 / 104 边，**单连通分量（`connected_components = 1`）**；5 m 路线抽样中水塘、光伏阵列和主升压站缓冲区穿行均为 `0`，停车位落入板区/水塘为 `0`。

## 2. 坡度指标口径、硬约束与车队路径优化

- **明确区分四类坡度口径与物理/惩罚分离**：
  - `peak_longitudinal_slope_deg`（`max_slope_deg`）：沿 ENU 实际路段按地形格网分辨率（30 m）重采样的**实际最高纵坡**；**硬通行上限 `max_traversable_slope_deg`（默认 10.0°）严格校验该最高采样纵坡**，不以 P95 或边均坡替代，杜绝漏掉短陡坡。
  - `p95_longitudinal_slope_deg` / `mean_longitudinal_slope_deg`：30 m 采样纵坡的长度加权 P95 / 均值。
  - `stop_parking_slope_deg`（`max_parking_slope_used_deg`）：停靠点处的局地二维 DEM 地表坡度；由 `max_parking_slope_deg`（默认 4.0°）独立管控。
  - **物理行车时间与陡坡惩罚严格分离**：`travel_s` 仅为含纵坡降速（`> 1.2°` 每度降速 `8%`）的纯物理行驶时间；`slope_penalty_s` 为开启坡度选路时叠加在 `routing_cost_s` 上的可解释陡坡代价（`> 3.0°` 累计超坡积分 `0.22 s/(deg·m)` + `> 5.0°` 陡坡暴露 `0.80 s/m`），关闭坡度选路时 `slope_penalty_s = 0`。
  - **拒绝原因明确区分**：停车超坡报 `parking_slope_exceeded`，路段最高纵坡超硬上限报 `road_slope_exceeded`，封路截断报 `road_blocked` / `ground_blocked`。
- **可配置车队边际代价 + 有限局部搜索（`dispatch.enable_fleet_route_optimization`）**：
  - 预计算 `O(K²)` 停靠点路段矩阵，结合地检时长与多架次自适应拆分驻停时长，在严格优先保障 L1 紧急告警与复核时限（不丢 L1）的前提下，以车队总选路代价 + `0.14 ×` 最大完工时长为目标，经多起点边际插入 + 有界 2-opt/单点重排/跨车交换搜索（多项式复杂度，无穷举、无写死线路）。

## 3. 三维场景与移动机巢双视角离线工作台

- **Blender 5.3.1 重建**：30 m 双三次地形网格（135,520 四边形，100% +Z 法线）、5 点暗掩膜 + 道路/设施/水塘净距校验生成 **5,128 组** 南向 33° 支架（50 个合并子簇网格）、4 座示意升压设施（`HUB-CENTER` / `FAC-NW` / `FAC-SW` / `FAC-SOUTH`）、13 台箱变、50 台汇流箱；GLB **`20.61 MiB`（`21,605,876 B`）**，同北区采用一致地形网格间距。主工作台构建仅跑筛选策略 D（不每次加载重跑全场全扫）。
- **双击离线入口**：[`inspection_console.html`](./inspection_console.html)（`18.13 MB` 单文件，零外网依赖，支持 `?embed=1` 与后端 `/sim/kubuqi-south`）：
  - **按车辆独立移动机巢相机墙**：`V01` / `V02` 各自独立切换「车顶前视（`roof_front`）」与「起降台视角（`dock_pad`）」，复用同一 Three.js 场景、GLB 地形与主时间线，支持切车筛选、单击放大同步拖拽、暂停/回放、转向与起降舱盖动画。镜头模拟高度分别为车顶 `4.15 m`、起降台 `4.35 m`，画面随车辆位置和道路方向更新。
  - **设施净距与发车位置**：车辆从主升压站东南侧的候选开阔砂路接入点发车，避开先前与设施模型重叠的中心点。中央连接路与升压站缓冲区之间保留净距，当前 5 m 路线抽样未发现穿越。
  - **工作台截图**：[全局鸟瞰与双车相机墙](./console_dual_overview.png) · [车顶前视](./console_roof_front.png) · [起降台视角](./console_dock_pad.png)。
  - **完整保留既有能力**：2D 鸟瞰 / 3D 自由轨道 / Blender 渲染、机载 RGB 与 `SIMULATED THERMAL` 双光、`-60°/-90°` 云台切换、一键封路/驳回重飞/伪告警演示、外化配置 JSON 弹窗与 WebGL 不可用真实降级横幅（`?force_no_webgl=1`）。

## 4. 同一任务口径策略对照与 10 项边界压力测试

> 全部阈值与单价均外化在 [`kubuqi_south_config.json`](./kubuqi_south_config.json)（可调仿真参数，非实测限值或厂商报价）。详见 [`kubuqi_south_strategy_comparison.json`](./kubuqi_south_strategy_comparison.json)。

| 策略 / 场景 | 状态 | 原始通过 | 分片通过 | 地检 | 架次(拼) | 航程 (km) | 能耗 (Wh) | 车程 (km) | 物理行车 (s) | 工期 (s) | `>5°` 暴露 (m) | 年化成本 (CNY) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A 固定基地全扫** | partial | 19/21 | 61/63 | 26/26 | 59 (3) | 1,721.86 | 41,087.0 | 100.86 | 10,641.4 | 68,761.9 | 1,149.5 | 533,999 |
| **B 固定基地筛查（同口径基线）** | feasible | **10/10** | **15/15** | **12/12** | 12 (3) | 220.15 | 5,871.9 | 45.86 | 4,603.4 | 15,031.2 | 442.4 | 244,352 |
| **C 移动机巢全扫** | feasible | 21/22 | 59/60 | 26/26 | 56 (4) | 1,416.74 | 34,358.9 | 46.13 | 5,085.1 | 39,921.6 | 501.8 | 457,329 |
| **D 移动机巢筛查 + 30 m 坡度 + 车队优化** | **feasible** | **10/10** | **15/15** | **12/12** | **12 (3)** | **185.26** | **5,131.4** | **29.45** | **3,330.9** | **13,313.6** | **206.2** | **167,843** |
| **D 关坡度惩罚对照（同车队优化）** | feasible | 10/10 | 15/15 | 12/12 | 12 (3) | 185.26 | 5,131.4 | 31.56 | 3,335.4 | 10,175.4 | 384.7 | 168,419 |
| **D 贪心插入对照（同坡度代价）** | feasible | 10/10 | 15/15 | 12/12 | 12 (3) | 185.26 | 5,131.4 | 30.18 | 3,404.7 | 15,725.7 | 176.8 | 168,355 |
| **D-Single 单车对照** | feasible | 10/10 | 15/15 | 12/12 | 12 (3) | 185.26 | 5,131.4 | 37.05 | 4,161.6 | 20,807.0 | 295.3 | 141,937 |
| **D-Unbundled 无拼单对照** | feasible | 7/7 | 12/12 | 12/12 | 12 (0) | 166.93 | 4,742.1 | 29.45 | 3,330.9 | 12,843.4 | 206.2 | 165,775 |

- **同口径关键改善**：
  - **D vs 固定基地 B（同 10/10 + 12/12）**：航程 **-15.85%**、无人机能耗 **-12.61%**、车程 **-35.79%**（`-16.41 km`）、工期 **-11.43%**（`-1,717.6 s`）、`>5°` 暴露 **-53.39%**、CAPEX **-44.71%**、年化成本 **-31.31%**。
  - **坡度选路开 vs 关（同 10/10）**：车程减少 **`2.11 km`**（`29.45` vs `31.56 km`），`>5°` 暴露减少 **`46.4%`**（`206.2` vs `384.7 m`），`>3°` 暴露减少 `345.4 m`，累计超坡积分减少 `768.8 deg·m`。默认权重 `0.14` 的工期为 `13,313.6 s`，关坡度代价为 `10,175.4 s`，相差 `3,138.2 s`（`30.84%`）。这是当前道路和接入点下的任务分配与次序结果，体现工期与陡坡暴露的取舍。
  - **车队优化 vs 贪心插入（同 10/10）**：工期减少 **`15.34%`**（`13,313.6` vs `15,725.7 s`），车程减少 **`730 m`**，纯行车时间减少 **`73.8 s`**。
- **10 项边界压力测试**：
  1. 西廊封路 `RD-WEST-CORR`：`blocked_edge_violations = 0`，空中 **10/10**，地检 `10/12`（不可达项如实待复核 `needs_review`）。
  2. 全路网封锁：0 架次，全部任务准确报 `road_blocked`、地检 `0/12`。
  3. 硬最高纵坡限 `<= 6.0°`：实测最高 30 m 采样纵坡 **`5.425° <= 6.0°`**，空中 **10/10**、地检 `10/12`。
  4. 硬最高纵坡限 `<= 1.0°`：0 架次，全部任务准确报 `road_slope_exceeded`（与封路、停车限制严格区分）。
  5. 停车坡度限 `<= 1.864°`：自动触发 4 处更平缓停靠点换点，空中 **10/10**、地检 `4/12`。
  6. 停车坡度限 `<= 0.0°`：0 架次，全部任务准确报 `parking_slope_exceeded`。
  7. 小电池禁用拆分（420 Wh）：独立保护 `RECHECK-SBLK-NE-S1` 通过，仅超限 `ROUTINE-SBLK-NE-S1` 报电量不足。
  8. 紧截止时间：准确报 `deadline_missed_after_release`（不误报电量不足）。
  9. 单分片证据驳回（`__P1`）：父任务 `ROUTINE-SBLK-NE-S1` 未通过，`needs_refly`。
  10. 灾后全站大范围普扫（`post_disaster_sweep=True`，13 分区 L0 + L1/L2）：**两项 L1 紧急告警 100% 按期通过**（L0 普扫不再挤掉 L1），`21/22` 原始任务通过、`26/26` 地检完成、`0` 违约。

## 5. 可复现命令

```powershell
# 1) 重新构建南区 Blender 5.3 三维场景、GLB、三视角渲染与离线工作台（仅运行筛选策略 D/B，不重跑全场全扫）
python -s -m pv_inspection_sim blender-scene --site-config pv_inspection_sim/configs/kubuqi_south_config.json --output-dir outputs/kubuqi_south_scene

# 2) 生成同口径策略对照、10 项压力测试并打包 deliverables/008_kubuqi_south
python -s -m pv_inspection_sim.airground.south_deliverables outputs/kubuqi_south_scene deliverables/008_kubuqi_south

# 3) 运行全部仿真单测（运行结果见本次验收记录）
python -s -m unittest discover -s pv_inspection_sim -t .

# 4) 运行全部后端单测（47 项，含 /sim/kubuqi-south 与 ?embed=1）
Push-Location backend; python -s -m unittest discover -s . -p "test_*.py"; Pop-Location

# 5) 运行 Playwright 离线浏览器与机巢双视角功能审计（17 项）
node audit/browser/audit_kubuqi_south.cjs deliverables/008_kubuqi_south/inspection_console.html outputs/kubuqi_south_scene/playwright_audit
```

## 6. 已知限制

1. **遥感估算与施工前高程**：场区边界、分区、道路与设施由 10 m Sentinel-2A 估算提取，Copernicus GLO-30 为 2010–2018 施工前 DSM，真实场站落地前需接入测绘红线、竣工道路与现场坡度实测数据。
2. **模拟相机与轻量化 LOD**：10.56×11.55 km 大尺度场区使用 30 m 地形网格与 112 m×16 m 批量合并支架 LOD（5,128 组 / 50 子簇网格）；GLB 约 20.61 MiB，工作台切换分区时仅加载当前场景。机载热红外与机巢双视角均为同一三维场景实时渲染的模拟相机。
3. **无实测电参量与报价**：策略对比中的故障注入、电参量阈值、陡坡代价权重与 CAPEX/OPEX 单价表均为 `kubuqi_south_config.json` 外化可配置仿真参数。
