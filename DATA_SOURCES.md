# 数据来源与署名

本仓库并存两套数据口径，使用或对外展示前请先确认所在场景的适用边界。

## 1. 主站演示模型（`backend/`、`web/`）

- 6 个示范方阵、120 MW 光伏模型、72 路组串、机巢、道路、围栏、运行遥测、告警、工单与收益，均为系统内置模拟或演示占位数据。
- 工程档案中的项目名称、地点与 1000 MW 总装机为用户提供的登记信息；风光容量拆分、真实方阵台账、现场测绘、气象与收益均未提供。
- 不得用于现场导航、成本结算或设备作业。

### 1.1 可选在线数据源（V4.8 接入，均可离线回退样例）

| 数据 | 来源 / 接口 | 许可 / 署名 | 边界 |
|---|---|---|---|
| 气象预报（ECMWF IFS） | Open-Meteo Forecast API 转发 ECMWF IFS（`PVOM_EC_*` / 参数设置可配） | ECMWF 开放数据 CC BY 4.0；Open-Meteo 转发 | 未配置网络或失败时显式回退模拟预报并标注，不静默当晴天 |
| 空气质量 / 沙尘辅助 | Open-Meteo Air Quality API（`backend/air_quality.py`，免 Key） | CAMS 哥白尼大气监测服务数据，经 Open-Meteo 转发，CC BY 4.0 | 约 11 km 区域模式，仅辅助；不替代站内沙尘传感器、积灰实测或 IV/电流证据；样例 `backend/fixtures/air_quality_sample.json` 非实时 |
| 国内 Key 服务（可选） | 和风天气实况、天地图地址反查、高德天气城市实况（`backend/cn_services.py`） | 各服务商许可条款/署名要求（和风开发版需 Key 与署名，商业使用需其许可；天地图/高德需 Key） | 和风需使用控制台“设置”分配的专属 API Host；天地图后端逆地理需使用服务端 Key，浏览器端 Key 仅适用于前端浏览器 SDK；未配置 `PVOM_QWEATHER_KEY` / `PVOM_TIANDITU_KEY` / `PVOM_AMAP_KEY` 时不联网并回退样例 `backend/fixtures/cn_services_sample.json`（非实时）；城市/格点天气不替代站内气象站，行政区划地址不替代测绘坐标 |
| Copernicus Data Space（可选） | CDSE OAuth token endpoint、STAC `stac.dataspace.copernicus.eu/v1/search`、S3 `eodata.dataspace.copernicus.eu/`（`backend/cdse.py`） | Copernicus 开放访问条款；使用 Sentinel-2 数据需保留 Copernicus/ESA 署名 | 仅作为现有 Element84/AWS 公开 COG 链路的可选辅助通道；OAuth/S3 凭据只存本机 `.env.local`，不进入响应或日志。OAuth 令牌与 STAC L2A 检索已在线核验；S3 对象下载鉴权、配额与限速需在后续下载链路联调确认；未配置或失败时不阻塞演示链路 |
| 站点默认坐标 | 007 公开遥感估算场界中心 `40.656908°N, 107.677878°E` | 项目自产估算 | 未测绘校准（`verified=false`），可在参数设置修改，不得用于现场导航/放样 |

### 1.2 官方参考资料表（`backend/reference_data.py`，`/api/reference-data`）

| 条目 | 来源 | 生效期 / 状态 | 边界 |
|---|---|---|---|
| 2024 年全国电力平均碳足迹因子 0.5777 kgCO₂e/kWh | 生态环境部（2025-10-24 发布，来源页面 SHA-256 已登记） | 2024 年度；**已核验**正文数值 | 全国平均口径；非省级/区域电网因子，非项目核证减排量。只有通过复核接口或降本增效页录入带凭证的 `verifiedGenerationKwh` / `generationEvidence` 后，才计算 `carbonAvoidedEstimateT` 电网平均替代排放估算；`carbonReductionT` 始终不自动当作核证减排量 |
| 内蒙古电力（集团）2026 年 12 月代理购电工商业用户电价表 | 内蒙古电力集团 2026-11-28 公告；察右中旗人民政府（2026-11-30）与察哈尔右翼前旗人民政府（2026-12-14）官网转载公告图 | 2026-12；**已核验（依据政府转载公告图人工核读）**，记录公告图 SHA-256；集团官网原始 PDF 直链下载受限，原 PDF 哈希暂缺 | 已录入单一制/两部制 10 档电度电价、分时电价、容需量电价、1.5 倍表与代理购电价格明细并做加减关系复算；清洗决策页可按电压等级、用电分类、峰平谷和 1.5 倍表选择并由用户显式填入，但代理购电价格不等于光伏上网电价或清洗结算电价，不得静默替代合同/结算单价；未选择时页面测算默认仍为演示假设 0.35 元/kWh |

转载来源页面：
- 察右中旗人民政府：https://www.cyzq.gov.cn/gdqyxx/2043237.html （公告图：https://www.cyzq.gov.cn/rmt/userfiles/ueditor/upload/image/20261130/1796025126708042383.jpg ，SHA-256 `c03c470446f8a647a2691cda721eef5836cc83727497297e49b5980858e1c616`）
- 察哈尔右翼前旗人民政府：https://www.cyqq.gov.cn/gdqyxx/2047347.html （公告图：https://www.cyqq.gov.cn/rmt/userfiles/ueditor/upload/image/20261214/1797215915911028988.jpg ，SHA-256 `e3b7950d42fc45474049afa896a7b323ab6d6bbee93ff3dfee019373cda250bb`）
- 乌海市发展和改革委员会同公告（2026-12-03）：http://fgw.wuhai.gov.cn/fgw/507589/507597/2513267/index.html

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

## 4. 外部光伏故障/污染评估数据（可选、本地输入）

仓库不随 EXE 或 Git 复制第三方原始图片、时序和压缩包。统一目录与导入命令是 `backend/evidence_datasets.py`：

```powershell
python -B -m backend.evidence_datasets list
python -B -m backend.evidence_datasets prepare raptor_infrared --download
python -B -m backend.evidence_datasets normalize raptor_infrared
python -B -m backend.evidence_datasets replay raptor_infrared --split test
```

导入流程为：登记来源和许可 → 将原始数据放入被 Git 忽略的 `data/evidence-datasets/<id>/` → 记录每个源文件大小/SHA-256 → 校验文件是否为真实媒体而非 Git-LFS 指针 → 归一化为 `data/normalized-evidence/<id>/samples.jsonl` → 按模块/采集批次/设备分组切分 train/validation/test → 输出只读标签回放或规则评估摘要。归一化样本保留 `dataset_id`、来源 URL、许可、原始文件哈希、模态、资产粒度、组 ID、时间和原始字段；派单接口不读取这些评估结果。

| 数据集 | 当前登记许可 | 自动下载 | 接入内容 | 约束 |
|---|---|---:|---|---|
| RaptorMaps InfraredSolarModules | MIT | 可以 | ZIP 中 `module_metadata.json` + 热红外裁片/12 类标签 | 24×40 裁片不是辐射温度；Soiling 类单独报告 |
| DM-PV | `NOASSERTION` | 禁止 | 仅在用户提供完整授权媒体和 annotation CSV 后导入 | Git-LFS 指针直接拒绝；未获作者许可不进入评估 |
| DeepSolarEye | CC BY-NC-SA 2.0 | 禁止 | 本地 CSV + RGB 图像；功率损失与采集批次 | 仅研究用途；按试验批次切分防止相邻帧泄漏 |
| TECNALIA FDD | CC BY 4.0 | 可在人工下载后导入 | 解压后的 MPP/IV/环境 CSV | 七块组件不能直接代表库布其整串阈值 |
| 留尼汪遮挡数据 | CC BY 4.0 | 建议人工下载大文件 | CSV 中 AC/DC/气象/遮挡标签 | 4 kW 屋顶站，只作遮挡反例和迁移评估 |
| ELPV | CC BY-NC-SA 4.0（图片/标签） | 禁止 | EL 图像 + 概率/组件类型 CSV | 研究用途；与 RGB/红外故障分类分库 |

主站 API：`GET /api/evidence-datasets`、`GET /api/evidence-datasets/status`、`GET /api/evidence-datasets/samples?dataset_id=...`；数据处理接口需要管理员或带 `pilot:replay` 权限的操作员：`POST /api/evidence-datasets/prepare`、`normalize`、`replay`、`evaluate-pilot`。所有响应标记 `benchmark_only` / `not_for_dispatch` 或对应限制；“积灰、遮挡、热点、二极管、隐裂”标签不能直接映射成主站 `fuse` / `dust` 根因。

TECNALIA 和留尼汪时序只在提供字段映射后进入保守的同组基线规则：辐照不足、缺电流/同组中位数或异常间隔均返回人工复核；低电流同时可能由积污、遮挡、传感器漂移或电气故障造成时，不自动生成清洗/检修工单。图像数据目前只做分组标签回放和类别计数，生产视觉模型需经过独立站点验证、许可证复核和人工证据验收后才能接入诊断。
