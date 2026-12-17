# 数据来源与署名

本仓库并存两套数据口径，使用或对外展示前请先确认所在场景的适用边界。

## 1. 主站演示模型（`backend/`、`web/`）

- 6 个示范方阵、120 MW 光伏模型、72 路组串、机巢、道路、围栏、运行遥测、告警、工单与收益，均为系统内置模拟或演示占位数据。
- 工程档案中的项目名称、地点与 1000 MW 总装机为用户提供的登记信息；风光容量拆分、真实方阵台账、现场测绘、气象与收益均未提供。
- 不得用于现场导航、成本结算或设备作业。

## 2. 独立仿真包（`pv_inspection_sim/`、`deliverables/`）

| 数据 | 来源 | 许可 / 署名要求 | 边界 |
|---|---|---|---|
| 光学卫星底图 `kubuqi_satellite.tif`（10 m，EPSG:32648） | ESA Copernicus Sentinel-2 L2A（2026-11-28） | Copernicus Open Access；修改后的 Copernicus Sentinel 数据需署名 | 10 m 级宏观底图，不能替代 cm 级航测正射影像 |
| 高程 `dem.tif`（30 m，EGM2008） | Copernicus DEM GLO-30 | © DLR e.V. / Airbus Defence and Space GmbH，under COPERNICUS | 仅用于起伏与仿地飞行包络，不能用于施工放样 |
| 场区边界 `station_boundary.geojson` 与 11 个方阵 | 由公开遥感自动提取估算 | 项目自产，标记 `unverified_boundary` | 未经官方测绘确认，不可用于组件级定位或权属认定 |
| 道路、停靠点、电参量遥测、热斑温度 | 确定性仿真/合成数据 | 项目自产 | 不能表述为现场实测或 AI 检出率 |
| 三维双光工作台热红外层 | Three.js Ironbow 模拟着色 | 画面全程带 `SIMULATED THERMAL` 水印 | 不是真实红外热像仪实拍 |
| CAPEX / OPEX 单价 | `kubuqi_real_station_config.json -> unit_costs` | 可配置工程示意单价 | 非企业采购报价，仅用于同口径相对对比 |

更详细的逐项来源、构造方式与授权说明见 `deliverables/005_kubuqi_pv_inspection_round2/01_数据来源开源授权与赛期新增说明.md` 与 `deliverables/007_kubuqi_real_station_layout/007_kubuqi_real_station_layout_report.md`。

## 3. 现场落地前置条件

导入业主合法红线与设备台账、完成空域与飞行合规审批、替换真实影像与运行数据接口之前，本仓库所有场区布局、缺陷与收益均只能作为原型演示与算法验证材料。