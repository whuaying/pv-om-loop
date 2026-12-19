# P2 南区同场景基线与联合调度实验

## 目的

比较南区同一遥感派生场景、同一告警任务集和同一机队参数下的两种调度臂：

- `baseline_greedy`：关闭 `enable_fleet_route_optimization`，保留 S4 单资产航带与基础贪心分配。
- `joint_fleet_route`：开启南区配置中的车队联合路线优化，使用相同的 S4 航带、筛查、天气、道路和电池约束。

runner 只构建一次南区场景，然后记录任务、地面任务和遥测的 SHA-256 指纹。两臂使用深拷贝和相同的冻结任务，不把筛查结果、资产数量或告警数量作为策略差异来源。

## 运行

从仓库根目录执行：

```powershell
python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark `
  --output-dir outputs/p2_south_joint_benchmark `
  --replan-repeats 5
```

用现场核验后的参数覆盖示例假设时，传入嵌套 JSON：

```powershell
python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark `
  --config pv_inspection_sim/configs/p2_south_benchmark_override.example.json
```

输出：

- `result.json`：完整机器可读结果、场景/任务指纹、参数假设和失败案例。
- `report.md`：两臂指标表、重规划耗时 P95、失败案例和缺失字段清单。

## 指标定义

- `task_completion_rate`：冻结任务中最终证据验收通过的任务比例。
- `assignment_rate`：冻结任务中被至少一个 sortie 分派的比例。
- `estimated_remaining_energy_wh_*`：按每架 sortie 的 `energy_verification.return_reserve_margin_wh` 汇总；没有实测电池曲线时只表示模型余量。
- `replan_p95_s`：固定车辆不可用事件集合在当前执行主机上的 wall-clock P95，不是线上 SLA。
- `failure_cases`：未分派、延后、证据拒收和负模型余能等可追溯案例。

## 数据与限制

南区几何来自 Sentinel-2A 10 m 影像分割候选资产，地形来自 Copernicus GLO-30 30 m DEM；边界为 `unverified_boundary`。官方测绘资产/道路、实装容量、制造商电池曲线、负载和风场、部署/回收实测时长、遥测真值标签均缺失。配置中的电池 Wh、reserve Wh、功率、速度、部署/回收时间、道路速度和调度权重是可覆盖的仿真假设，不应被解释为现场测量或飞行许可。

