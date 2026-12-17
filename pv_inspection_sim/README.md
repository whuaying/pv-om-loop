# pv_inspection_sim · 光伏空地协同巡检仿真包

本目录是与主站 `backend/` + `web/` **解耦并存**的离线仿真与三维可视化子包，已被主站以只读静态入口方式接入（见下文“与主站的关系”）。

> 全部为合成任务级仿真与公开遥感估算布局，不是现场测量、AI 检出率或企业收益。热红外视图全程带 `SIMULATED THERMAL` 水印。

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
