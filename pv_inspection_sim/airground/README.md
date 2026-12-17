# 空地协同巡检闭环（移动机巢 + 电参量筛选 + VTOL 粗扫）

> 全部为本工作区内的**合成任务级仿真**，不是现场测量、AI 检出率或企业收益。

## 运行

在仓库根目录执行（需先安装 `pv_inspection_sim/requirements.txt`）：

```powershell
python -B -m pv_inspection_sim airground --output-dir outputs/airground
```

导出：`scenario.json`、`plan_A/B/C/D/D_VTOL.json`、`plan_D_evidence_rework.json`、
`comparison.json/csv`、`cost_drivers.json`、`events.json`、`event_cases.json`、
`replay.html`（基线 D 回放）、`replay_evidence_rework.html`（首架次被评审驳回后复飞回放）。

可选参数：`--strategy S4`、`--blocked-road RD-H2`（可重复）、
`--unavailable-uav V01-U01`、`--unavailable-vehicle V01`、`--max-scan-age-days 5`。

## 对比口径（`compare_strategies`）

A 固定机巢全扫 · B 固定机巢筛选 · C 移动机巢全扫 · D 移动机巢筛选（主线）· D-VTOL。
筛选 = 逆变器/组串电流电压遥测（设计参考 + 同 MPPT 同侪中位数 + 持续性门控），
调度从不读取 `truth_only`；命中资产派无人机精准复核，未到期且无告警方阵显式 deferred，不冒充已覆盖。
VTOL 60 m 只做常规粗扫，不能替代多旋翼近距复核与地面线缆/汇流箱检查。

合成基线（12 方阵）：D 相对 C 架次 15→8、飞行 16.107→8.591 km；
相对 A makespan 6221→2529 s。仅物理量（km/h/kWh/架次），`currency: None`。

## 闭环接口

- `run_closed_loop(scenario, launch_mode="mobile", screened=True, use_vtol=...)`
  计划→执行回放→证据分级；planned/executed/accepted 分开计数，
  closure ∈ `ready_for_review` / `needs_review`（有 unassigned）/ `needs_refly`（有被拒证据）。
- `replan_closed_loop(scenario, plan, event)`：事件边界重规划。已完成冻结；
  未完成释放后从 depot 保守重派（结果中明示该假设）；`evidence_rejected` 生成 attempt+1 复飞。

## 测试

```powershell
python -B -m unittest discover -s pv_inspection_sim -t .
```

当前全包 **84 项**（含 005 六方阵基线 81 项与 007 真实电站 3 项）。覆盖调度、故障重规划、证据闭环、遥感对齐和离线巡检工作台导出。

## Blender 三维场景与巡检工作台

需要本机安装 Blender 5.x。执行以下命令可一并生成六候选方阵地形、GLB、鸟瞰与斜视预览、策略 D 数据和离线 HTML 工作台：

```powershell
python -B -m pv_inspection_sim blender-scene --data-dir pv_inspection_sim/data --output-dir outputs/blender_kubuqi --strategy S4
```

用浏览器打开 `outputs/blender_kubuqi/inspection_console.html`。鸟瞰地图随时间轴更新无人机、车辆、方阵任务和证据状态；三维视图显示 Blender 斜视预览；相机墙为每个参与任务的 UAV 提供同步模拟窗格，点选可放大。相机窗格来自 10 m 影像按仿真轨迹裁切，不含真实机载视频。具体输入来源和误差边界见 `KUBUQI_REFERENCE_PILOT.md`。

## 南北区统一控制台

启动主站后，访问 `/sim/kubuqi` 可在 UTM 等比例总览中切换 007 北区与 008 南区。共同空间尺度为 EPSG:32648、10 m Sentinel‑2A、30 m Copernicus GLO‑30 / EGM2008 和 30 m Blender 地形网格。每次只加载当前分区工作台，分区坐标原点、道路与策略参数分别维护。总控页可以直接从 `deliverables/009_kubuqi_north_south/index.html` 离线打开。

## 与团队仓库的关系

已随 V4.6 合入 `main`，与主站 `backend/web` 解耦共存：主站通过 `/sim/kubuqi` 提供南北区统一总览，通过 `/sim/real-station`、`/sim/kubuqi-south` 分别提供两个独立工作台。两区共用 EPSG:32648、10 m 影像、30 m 高程与 30 m Blender 地形网格；分区 ENU 原点、路网及任务配置保持独立。V4.7 起，`console.py` 生成的离线工作台内嵌图片改为 WebP、GLB 改为 gzip 压缩前端解压，规划 API（`integration/api.py`）挂到主站 `/api/planner/*` 并落 SQLite，独立 `serve-api` 仍为内存 Mock，字段映射见 `integration/DATA_CONTRACT.md`。
