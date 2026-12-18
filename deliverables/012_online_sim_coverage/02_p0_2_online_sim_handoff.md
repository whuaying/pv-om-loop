# P0.2 在线规划与三维联调首版

新增 `pv_inspection_sim/online_sim.py`，保持 007 稳定 replay 入口不变。`OnlineSimulation` 提供统一仿真时钟、online_sim 模式、任务/机器人规划状态、事件记录、plan_version 和 frozen_history。事件适配风场变化、道路封闭、能源不足、紧急任务插入，并调用现有确定性 replan。已完成任务对应的历史 mission 被复制到 frozen_history，重规划只处理后缀。不可行方案输出 `safe_degradation`，动作是暂停并请求人工复核，且明确 `fake_trajectory_rendered=false`。

新增 `multiwaypoint_coverage` 对多航点相机视锥在面板网格上求并集覆盖，输出 `overlap_rate`、`geometric_coverage`、`effective_observation_coverage`、`missed_or_low_quality_zones` 和 `re_shoot_tasks`。示例结果见 `p0_3_multiwaypoint_coverage.json`。所有光学参数仍为 `simulation_assumption`。

## 验证

- P0.2/P0.3 新测试：7/7 通过。
- 仿真包总测试：125/125 通过。
- `git diff --check`：通过。
- V4.9 前端逻辑、007–011 原有测试未被模块改写；全量生产构建仍受本机缺少 vite 限制。
