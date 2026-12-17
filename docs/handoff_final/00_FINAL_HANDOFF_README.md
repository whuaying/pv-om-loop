# 007–010 最终技术交接包

## 范围与版本

本包在 `feat/010-kubuqi-airground` 已验证提交 `22bde7b74e4b0a7e37d3bce57f1cf261cc57c475` 上增加交接文档。交接分支为 `feat/final-tech-handoff-010`。不修改 `main`、稳定场景、V1.0 数据契约和 010 算法代码。

| 版本 | 内容 | 证据边界 |
|---|---|---|
| 005 | 六方阵基准场景 | 合成环境 |
| 007 | 北区遥感参考场景，11 个候选方阵区、42 个候选簇 | Sentinel-2A 10 m、施工前 Copernicus GLO-30 30 m；边界待核 |
| 008 | 南区遥感参考场景，13 个候选方阵区、50 个候选簇，移动机巢双视角 | 中央水塘及路网为场景几何；边界与实地通行待核 |
| 009 | `/sim/kubuqi` 南北区统一入口及工作台切换 | 两区 ENU 和路网各自独立；不模拟跨区联合派工 |
| 010 | EXP-17 至 EXP-22 决策试验 | 只读场景输入、确定性仿真结果；不构成实机验证 |

007 的 450 MW 与 008 的 800 MW 是配置中的容量假设，不是业主核定容量。遥感范围、道路和停靠点均需企业红线、竣工测绘与现场核验。

## 一键验证

在仓库根目录、Windows PowerShell 与已安装项目依赖的环境运行：

```powershell
pwsh -NoProfile -File ./verify-all.ps1 -Build
python -B -m unittest discover -s pv_inspection_sim/experiments/decision_010 -t .
```

010 确定性复跑与报告校验示例：

```powershell
python -B -m pv_inspection_sim.experiments.decision_010 --run 17 18 19 20 21 22 --out outputs/010-replay
python -B -m pv_inspection_sim.experiments.decision_010.verify outputs/010-replay
python -B -m pv_inspection_sim.experiments.decision_010.report outputs/010-replay
node pv_inspection_sim/experiments/decision_010/audit_report.cjs outputs/010-replay
node pv_inspection_sim/experiments/decision_010/audit_009.cjs
```

复跑输出写入 `outputs/010-replay`，保留已提交的 `deliverables/010_kubuqi_airground/results/` 原始证据。审计脚本使用本机 Edge 与 Playwright。

007/008 工作台专项浏览器回归（从 `audit/browser/` 目录运行）：

```powershell
node audit_real_station.cjs ../../deliverables/007_kubuqi_real_station_layout ../../outputs/007-audit
node audit_kubuqi_south.cjs ../../deliverables/008_kubuqi_south/inspection_console.html ../../outputs/008-audit
```

输出目录仅保存本地审计报告，不纳入实验或提交。

## 南北区总控台

- 本地离线入口：`deliverables/009_kubuqi_north_south/index.html`。
- 项目服务入口：从根目录运行 `start-demo.bat`，再打开 `http://127.0.0.1:8000/sim/kubuqi`。
- 009 按需进入 007 或 008 工作台。页面以 `?embed=1` 打开嵌入式视图，例如 `/sim/real-station?embed=1` 或 `/sim/kubuqi-south?embed=1`。
- 北区：`deliverables/007_kubuqi_real_station_layout/m3_real_station_console_3d_dual.html`。
- 南区：`deliverables/008_kubuqi_south/inspection_console.html`。

V1.0 规划契约位于 `pv_inspection_sim/integration/DATA_CONTRACT.md`。规划接口已有主站存储与权限实现，但实验没有自动创建生产工单、绑定现场资产或发送 ROS2、MAVLink、CAN 指令。

## 交接文件

- `01_审计与架构.md` — 010 前置审计、架构及冻结范围。
- `02_试验设计与数学模型.md` — 模型、假设、指标与比较合同。
- `03_场景证据与接口.md` — 六层数据、来源可信度、接口预留及落地边界。
- `04_算法与试验结果.md` — EXP-17 至 EXP-21 方法和仿真结果。
- `05_固定与移动机巢对照.md` — EXP-22 服务合同及成本敏感性。
- `07_复跑与影子评估手册.md` — 复跑步骤与现场影子评估放行门槛。
- `08_008南区独立复核记录.md` — 008 场景独立复核与测试记录。
- `09_测试与校验汇总.json` — 007/008/010 证据路径、固定测试摘要与本次交接验证状态。

## 已知限制

- 30 m DSM 是施工前宏观地表模型，不表示竣工道路坡度或实机可通行性。
- 任务、气象、可信度、封控、车辆、相机、成本和缺陷条件含合成输入。
- 010 单资源试验隔离选址和能耗变量，不能替代 007/008 多机策略，也未验证真实通信、空域、载荷、功耗或自动降落。
- 经济结果依赖文档列出的工作量、设备和费用假设。人工 385.16 h 是南区同面积的反事实测算，不是现场记录，且与自动方案的同等服务条件未经验证。
- 进入受控现场试点前，先核验红线、道路、资产映射、气象、设备参数、失联与急停策略，并保留人工审批。
