# pv_inspection_sim · 光伏空地协同巡检仿真包

本目录是与主站 `backend/` + `web/` **解耦并存**的离线仿真与三维可视化子包，已被主站以只读静态入口方式接入（见下文“与主站的关系”）。

> 全部为合成任务级仿真与公开遥感估算布局，不是现场测量、AI 检出率或企业收益。热红外视图全程带 `SIMULATED THERMAL` 水印。

## 算法现状、依据与可用边界

本项目是工程演示规划器，不宣称某个算法在所有场景“最优”或已达到实机准确度。当前算法按以下方式组合：

| 环节 | 当前实现 | 性质与限制 |
|---|---|---|
| 区域覆盖航带 | 多边形扫描线生成蛇形条带；S4 对条带顺序做多起点最近邻与有界 2-opt | 2-opt 是局部改进，不保证全局最优；条带宽度仍取自配置 FOV、海拔和重叠率 |
| 避障转场 | 规则栅格 A*、地形坡度软惩罚、边/障碍碰撞采样、视线拉直 | 图上可行不等于飞控可执行；目前未建模转弯半径、姿态动力学和定位不确定度 |
| UAV 指派与调度 | S2 按优先级的贪心分配；S4 路由感知贪心、多起点车辆路线和局部 relocate/swap | 启发式；资源、返航能量和模拟时窗按场景配置评估，不给全局最优保证 |
| 事件重规划 | 离散事件边界上重规划未完成任务 | 假定活动飞行器已返回基地；不复原真实在途状态 |
| 覆盖验收 | 相机视锥与确定性网格采样，分开计算几何覆盖和有效观察覆盖 | 相机、遮挡、GSD/角度阈值仍需标定；采样覆盖不是像素级测绘误差或缺陷召回率 |
| 012a MILP/ALNS | 独立的 8 个目标、2 个基地指派实验 | MILP 只解容量约束指派子问题；ALNS-like 实验比较不等价于正式多机路径调度器 |
| 空地车队 | 多起点贪心建路，加 2-opt、relocate、swap；显式模拟道路、机巢、时限和资源约束 | 路线时长/飞行时长仍含配置代理量；须用实测车速、部署/回收时长、航迹和电池数据校准 |

### 本次落地的改进

S4 航带顺序此前只从无人机当前位置做单次最近邻，再做有界 2-opt。现在增加蛇形路线、逆序及多个边缘起点生成候选，分别进行有界 2-opt，按完整转场加巡检段距离选最短候选。蛇形基线也参与比较，因此在同一成本口径下，新启发式不会返回比原蛇形顺序更长的方案。该性质只针对当前几何长度代理，不等价于能耗、风险或真实飞行时间最优。

### 文献依据

- Hart, P. E., Nilsson, N. J., & Raphael, B. (1968). “A Formal Basis for the Heuristic Determination of Minimum Cost Paths.” *IEEE Transactions on Systems Science and Cybernetics*, 4(2), 100–107. [DOI: 10.1109/TSSC.1968.300136](https://doi.org/10.1109/TSSC.1968.300136)。支持 A* 最短路径启发式的理论基础；这里仅在离散栅格和当前代价定义下使用。
- Galceran, E. & Carreras, M. (2013). “A survey on coverage path planning for robotics.” *Robotics and Autonomous Systems*, 61(12), 1258–1276. [DOI: 10.1016/j.robot.2013.09.004](https://doi.org/10.1016/j.robot.2013.09.004)。综述覆盖路径的分解、条带和评价方法，支持采用扫描线覆盖并明确覆盖度量口径。
- Cabreira, T., Brisolara, L. & Ferreira Jr., P. R. (2019). “Survey on Coverage Path Planning with Unmanned Aerial Vehicles.” *Drones*, 3(1), 4. [DOI: 10.3390/drones3010004](https://doi.org/10.3390/drones3010004)。UAV 覆盖规划综述，讨论几何、栅格、分解方法和任务评价；说明任务几何和评价指标必须结合具体场景。
- Xu, A., Viriyasuthee, C. & Rekleitis, I. (2011). “Optimal complete terrain coverage using an Unmanned Aerial Vehicle.” *2011 IEEE ICRA*, 2513–2519. [DOI: 10.1109/ICRA.2011.5979707](https://doi.org/10.1109/ICRA.2011.5979707)。展示特定建模条件下的完整地形覆盖优化；其“optimal”结论不自动适用于本项目不同的车辆、相机、风场和约束。
- Di Franco, C. & Buttazzo, G. (2015). “Energy-Aware Coverage Path Planning of UAVs.” *2015 IEEE International Conference on Autonomous Robot Systems and Competitions*, 111–117. [DOI: 10.1109/ICARSC.2015.17](https://doi.org/10.1109/ICARSC.2015.17)。支持在覆盖路径规划中显式计入能量约束；本项目的功率/电池参数仍属示意，需要实测校准。
- Ropke, S. & Pisinger, D. (2006). “An Adaptive Large Neighborhood Search Heuristic for the Pickup and Delivery Problem with Time Windows.” *Transportation Science*, 40(4), 455–472. [DOI: 10.1287/trsc.1050.0135](https://doi.org/10.1287/trsc.1050.0135)。在大量标准基准上验证 ALNS 用于带时窗取送问题；本项目 ALNS-like 小实验只作子问题对照，尚未实现这篇论文的算子自适应框架，也未覆盖完整航迹问题。

论文证明的是各自假设和基准条件下的方法性质与实验结果，不证明本项目数据准确，也不构成现场飞行许可。若要应用更强的动力学规划（如 Dubins/kinodynamic A*）、可靠能耗优化或遥感缺陷识别，需先取得平台转弯/爬升性能、校准相机及 GSD、风场、实飞能耗与带标签影像，再用独立实测集评估；不应把合成实验的改善描述成现场精度提升。

## 目录

| 路径 | 内容 |
|---|---|
| `core.py` / `__main__.py` | 地形感知多 UAV 规划、CLI（`generate/plan/simulate/airground/airground-kubuqi/blender-scene/serve-api` 等） |
| `environment/` | 遥感分割、边界栅格化、候选方阵提取（需 `opencv-python`） |
| `airground/` | 移动机巢 + 电参量筛选 + VTOL 粗扫闭环、证据分级、重规划、离线工作台导出（`console.py`）、真实电站布局（`real_station.py`） |
| `integration/` | v1.0 数据契约（`DATA_CONTRACT.md`）、校验、适配器、内存 REST Mock 与联调示例（`examples/`） |
| `blender/` | Blender 离线建模与 PBR 贴图脚本（仅重建 3D 场景时需要 Blender 5.x） |
| `configs/` | 六方阵基线配置、077 真实电站配置、换场站覆盖示例 |
| `data/` | 公开遥感栅格与边界输入（`raw/`、`processed/`） |
| `../deliverables/` | 005（六方阵）与 007（真实电站）报告、工作台 HTML、截图与测试汇总 |

## 安装依赖

主站仍零第三方依赖；本子包需要：

```powershell
python -m pip install -r pv_inspection_sim/requirements.txt
```

（也可使用 `environment-stage3.yml` 创建 conda 环境；版本以 `requirements.txt` 为准。）

## 运行

以下命令均在仓库根目录执行：

```powershell
# 84 项仿真包单元测试（含 007 真实电站 S1–S3 校验）
python -B -m unittest discover -s pv_inspection_sim -t .

# 六方阵空地协同闭环（基线回放 + 异常案例）
python -B -m pv_inspection_sim airground --output-dir outputs/airground

# 007 真实电站布局（11 个自然方阵 / 12.445 km² 遥感估算 AOI）
python -B -m pv_inspection_sim airground-kubuqi `
  --site-config pv_inspection_sim/configs/kubuqi_real_station_config.json `
  --output-dir outputs/real_station
```

需要重新生成 3D GLB 与离线工作台时（需 Blender 5.x）：`blender-scene` 子命令，详见 `airground/README.md`。

## 浏览器审计

`audit/browser/` 下的 Playwright 审计脚本直接读取两份交付 HTML，不再硬编码浏览器路径（按 `PV_BROWSER` → Edge → Chrome 回退）：

```powershell
cd audit/browser
npm ci
node audit_real_station.cjs ../../deliverables/007_kubuqi_real_station_layout <输出目录>
```

## 与主站的关系

- 主站服务（`start-demo.bat`）启动后，以下只读静态入口可直接打开离线工作台，无需把 8 MB / 4 MB 产物复制进 `web/dist`：
  - `http://127.0.0.1:8000/sim/kubuqi` → 南北区地理总览与分区工作台切换（共同 EPSG:32648 / 10 m 影像 / 30 m 地形网格）
  - `http://127.0.0.1:8000/sim/real-station` → 007 北区 3D 双光巡检工作台
  - `http://127.0.0.1:8000/sim/kubuqi` → 南北区总览与分区工作台切换（统一 EPSG:32648 / 10 m 影像 / 30 m 地形网格）
  - `http://127.0.0.1:8000/sim/baseline` → 005 六方阵 3D 双光工作台
- 主站 GIS 页（`/inspection/gis`）以“三维双光巡检”视图同源内嵌 `/sim/real-station?embed=1`（隐藏重复标题与底部长说明，支持全屏 / 刷新 / 新窗口打开）；移动端运维视图（`/diagnosis/mobile`）页头提供直达入口。
- 3D 工作台生成器 `airground/console.py` 内嵌图片使用 WebP、GLB 经 gzip 压缩并在浏览器端用 `DecompressionStream` 解压，单文件离线 HTML 体积约为原来的 1/4。
- **规划 API 已接入主站业务库**：主站 `http://127.0.0.1:8000/api/planner/*` 沿用主站鉴权与审计，并把环境/结果存入主站 SQLite（`planner_environments` / `planner_results`）。独立 `serve-api`（8765 端口，无鉴权，仅限本机）保留为内存 Mock 供离线实验。主站演示台账（6 方阵 / 120 MW）与 007 遥感估算布局仍不自动互通，字段映射见 `integration/DATA_CONTRACT.md`。
- 使用内置示例验证主站联调：

  ```powershell
  python -B pv_inspection_sim/integration/demo_client.py --base-url http://127.0.0.1:8000 --output-dir outputs/planner-client
  ```

## 边界

- 007 场区边界为公开遥感自动提取的 `unverified_boundary`，未经过官方测绘确认。
- 单价为可配置工程示意单价，非企业报价；电参量、热斑温度为确定性仿真。
- 数据来源与许可见根目录 `DATA_SOURCES.md`、`THIRD_PARTY_NOTICES.md`。
