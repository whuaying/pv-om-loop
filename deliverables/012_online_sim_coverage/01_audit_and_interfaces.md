# 012-A Stage 0 / P0.1 / P0.3 阶段记录

## Stage 0 仓库接口审计

本分支从 `origin/main` 最新提交 `cbf9d9bb17617b6457e763f3591f33177f62bcdf` 创建，分支为 `feat/012a-online-sim-coverage`。本地旧 `main` 为 `1ffb1f4`，落后远端 2 个提交。主仓库工作区在审计时干净。

V4.9 保留 6 个演示方阵、72 路组串、120 MW 业务示意和 1000 MW 项目归档口径。007/008 为 EPSG:32648 与局部 ENU 的遥感参考场景。009 提供 `/sim/kubuqi` 统一入口。010 已提供 `layers_007.json`、`layers_008.json`、EXP-17~22 结果、`/api/planner/*` 契约和重规划接口。现有接口保留 `task_id`、`plan_version`、ENU 航点、任务状态和重规划事件字段。

现有边界：规划结果尚未自动写入生产 `/api/missions`，模拟资产没有自动绑定 V4.9 电气台账，热红外和道路数据不代表现场测量。012-A 只增加旁路注册和观测覆盖模块，不侵入 V4.9 诊断、工单、清洗、价值或数据管理模块。

## P0.1 统一空间资产注册表

新增 `pv_inspection_sim/environment/asset_registry.py`。注册器统一记录 `asset_id`、资产类型、站点、来源类别、坐标框架、几何、来源引用与核验状态。支持 `EPSG:32648` 与声明的局部 `ENU-m` 平移转换。来源类别固定为 `engineering_archive`、`remote_sensing_estimated`、`synthetic_business_demo`、`enterprise_verified`。只有 `enterprise_verified` 且 `verified` 的资产才允许写入逆变器、组串等电气映射。配置替换通过 `replace_from_enterprise_ledger` 完成，禁止从影像或合成任务推导真实台账。

示例注册表见 `p0_1_registry_example.json`。其中 PV 候选方阵来自 010 图层引用，任务资产来自合成 EXP-19 输入，均明确标注来源和未核验状态。

## P0.3 相机视锥有效观测覆盖

新增 `pv_inspection_sim/environment/coverage.py`。相机模型接收水平/垂直 FOV、像素宽度、GSD、视角阈值和标定状态。相机位姿接收 ENU 位置、离面高度、偏航、相对天底俯仰和滚转。四条视线与面板表面相交形成地面视锥，使用凸多边形相交得到几何覆盖率。有效观测覆盖率进一步乘以 GSD、视角和遮挡质量因子。所有未标定参数输出 `simulation_assumption=true`。

输出字段为 `geometric_coverage`、`effective_observation_coverage`、`overlap_rate`、`missed_or_low_quality_zones` 和 `quality_factor`。当有效覆盖率低于 0.98 或漏检/低质量区超过 0.02 时，策略层应生成定向复拍任务。本阶段生成了 3 个可复现案例的 CSV、JSON 和 SVG 对比图。

## 测试与回归

- P0.1/P0.3 新增测试：4/4 通过。
- 仿真包全量测试：122/122 通过。
- `git diff --check`：通过。
- V4.9 回归：后端 162/162、前端逻辑 53/53、仿真包 122/122 通过；`verify-all.ps1 -Build` 最后一步前端生产构建失败，因为本机未安装 `vite`。本阶段没有安装 Node 依赖，避免违反只读主机审计约束。该失败是环境工具缺失，不是 P0.1/P0.3 测试失败。

## 回退

关闭 012-A 新模块即可继续使用现有 `pv_inspection_sim`、V4.9 和 007–011 入口。本阶段没有修改稳定场景、主站 API、数据库、飞控或在线规划执行。
