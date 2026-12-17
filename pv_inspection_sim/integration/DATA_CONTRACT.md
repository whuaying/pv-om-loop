# TMUCI ↔ V3.2 数据契约草案 v1.0

状态：独立模块契约提案，团队确认前不代表 V3.2 已实现或已联调。

## 通用约定

- JSON UTF-8；`schema_version` 必填。
- `station_id` 代表平台站点；`environment_id`、`plan_id`、`asset_id` 均稳定且唯一。仿真资产采用 `SIM-*` 或 `IMG-*` 命名空间，通过显式映射连接平台资产 ID。
- 内部坐标为局部 ENU 米制：`x_m=east`、`y_m=north`、`z_m=up`。`origin` 保存 WGS84 `lon_deg`、`lat_deg`、`height_m`；`vertical_datum` 必须明确。未知时为 `null/unknown`，不得推算绝对高度。
- 时间统一为相对仿真起点的 `timestamp_s`；平台绝对时间另用带时区 ISO-8601 字段。
- ENU 坐标不得写进标准 GeoJSON 经纬度数组。仅有图像参考时 `data_source=image_reference_synthetic`，原点为空，声明像素比例尺假设。

## Environment

必需：`schema_version`、`station_id`、`environment_id`、`scenario_id`、`data_source`、`coordinate_system`、`terrain`、`assets`、`roads`、`obstacles`、`no_fly_zones`、`bases`、`uavs`、`tasks`、`weather`、`assumptions`。

Terrain 记录 `resolution_m`、行列、ENU 原点、栅格方向、NoData、垂直基准、来源及质量告警。Asset 至少有 `asset_id`、`polygon_xy_m`、`data_source`；数组内部孔洞需单独表达或作为经确认的约束区，不得静默丢弃。Base 记录位置、可用状态、容量和周转参数。UAV 记录状态、基地、位置/能量、传感器及运动/能耗参数。

## Plan / mission

Plan 必需：`schema_version`、`station_id`、`environment_id`、`plan_id`、递增整数 `plan_version`、`plan_status`（`feasible/partial/infeasible`）、`strategy`、`missions`、`metrics`、`unassigned_tasks`、`violations`、`assumptions`。

Mission 含 `mission_id`、`uav_id`、`task_ids`、`asset_ids`、状态与按时间排序的 `waypoints`。Waypoint 必含 `x_m/y_m/z_m/timestamp_s/action/target_asset_id`（无目标可为 null）。UAV 状态建议 `idle/takeoff/transit/inspecting/returning/landing/charging/completed/unavailable`；任务状态建议 `pending/assigned/in_progress/completed/failed/unassigned`。

Metrics 必须区分计划估计和执行仿真统计，至少包含有效覆盖代理、总航程、makespan、估算能耗、架次、充换电、负载、违规数、已完成/未分配任务数及单位/来源。禁止将模型代理标记为真实检测率。

## Replan request

```json
{
  "schema_version":"1.0",
  "environment_id":"...",
  "plan":{"plan_id":"...","plan_version":1},
  "event":{"type":"uav_unavailable","timestamp_s":300,"uav_id":"UAV-01","completed_task_ids":["TASK-01"]}
}
```

每次重规划递增 `plan_version`，保留已完成任务，返回未完成任务的重新分配/不可行原因。当前算法假设事件发生在架次边界且飞机已回基地。

## REST 提案与实现现状（V4.7）

`pv_inspection_sim/integration/api.py` 以标准库提供契约实现：`GET /api/planner/health`；`POST/GET /api/planner/environment`；`POST /api/planner/plan`；`GET /api/planner/result/{id}`；`POST /api/planner/replan`；`POST /api/planner/optimize-fleet`。

- **主站联调（已实现）**：主站 `backend/server.py` 通过 `backend/planner_store.py` 将同一实现挂载于主站 `/api/planner/*`（默认 `http://127.0.0.1:8000`）。环境与规划结果存入主站 SQLite 的 `planner_environments` / `planner_results` 表，服务重启后可回读；沿用主站登录与角色权限（`viewer` 只读、`operator` 及以上可写），并写入主站审计日志（`planner_environment` / `planner_plan` / `planner_replan`）。主站 `GET /api/planner/health` 返回 `storage: "sqlite"`、表内数量与 `boundary: "simulation_only"`；额外提供 `GET /api/planner/results` 结果摘要列表。响应体为契约原始 JSON（不套主站 `{code,data}`），错误为 `{"error": "..."}`。
- **独立 Mock**：`python -B -m pv_inspection_sim serve-api`（默认 8765 端口，无鉴权，仅限本机）仍使用内存存储，供离线实验使用，不应暴露到非受信网络。
- **联调示例**：`examples/environment_request.json` 与 `examples/plan_request.json` 为 100 m × 80 m 的图像参考合成环境（`image_reference_synthetic`，`unverified_boundary`），可执行 `python -B pv_inspection_sim/integration/demo_client.py --base-url http://127.0.0.1:8000 --output-dir outputs/planner-client` 跑通登记环境 → 规划 → 重规划 → 机队对比全链路。
- **尚未联动**：主站不会自动把规划 mission 写入 `/api/missions` 或生成工单；`adapter.py` 的 `map_assets` / `plan_to_mission_requests` 仍为显式映射 helper，规划环境中的 `IMG-*` / `PV-CAND-*` 资产 ID 与主站 6 个演示方阵之间没有自动绑定，需要团队按现场资产编码确认映射。
