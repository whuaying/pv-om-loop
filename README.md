# 沙戈荒光伏智能巡检闭环演示系统

面向中国西北沙戈荒地区复杂地形、沙漠软基地、光伏场区面积大、人工巡检周期长等场景的**可运行模拟 Demo**。当前版本不连接真实逆变器、无人机或机器人，所有遥测、AI 结果、设备任务和工单均由内置模拟器生成；场站名称、KKS 编码与接口地址均为脱敏占位。

一次完整的闭环业务：

```text
异常注入 / SCADA 告警 → 组串诊断 → GIS 定位 → 无人机复核 → AI + IV 诊断
→ 缺陷确认 → PMS/EAM 工单 → 移动端处置与导航 → 复飞验证 → 关闭报告 → 外部系统同步
```

## 界面预览

| 集控大屏 | GIS 数字孪生 |
|---|---|
| ![集控大屏](docs/screenshots/01-overview.png) | ![GIS 数字孪生](docs/screenshots/02-gis-twin.png) |
| **AI 缺陷诊断** | **系统集成中心** |
| ![AI 缺陷诊断](docs/screenshots/03-ai-diagnosis.png) | ![系统集成](docs/screenshots/04-integration-hub.png) |
| **移动端处置** | **闭环分析报告** |
| ![移动端运维](docs/screenshots/05-mobile-ops.png) | ![分析报告](docs/screenshots/06-report.png) |

## 一、启动方式

### Windows 一键启动

双击：

```text
start-demo.bat
```

启动后浏览器会自动打开 `http://127.0.0.1:8000`。若 8000 端口被占用，系统会自动尝试 8001—8029，具体地址以命令行窗口输出为准。

### 命令行启动

```powershell
cd pv-om-demo
python backend\server.py
```

要求：Python 3.10 及以上；**无需 pip install 第三方依赖**。

### 局域网/真机访问

双击 `start-lan-demo.bat`，服务将监听 `0.0.0.0`。手机与电脑连接同一受信任网络后，使用控制台输出的局域网 IP 访问。该模式没有登录鉴权，仅限隔离演示网络，结束后请关闭服务。

### 重置演示数据

- 页面内进入“演示控制台 → 重置数据”；
- 或双击 `reset-demo.bat`；
- 服务未运行时，也可直接删除 `data\demo.db`，下次启动自动重建。

## 二、推荐演示路径

1. 打开“集控大屏”，展示装机、PR、巡检周期、告警和方阵地图。
2. 进入“演示控制台”，点击“启动自动闭环演示”。
3. 系统自动完成：

```text
异常注入 → 组串电流诊断 → 无人机复核 → AI缺陷与IV曲线
→ 确认缺陷生成工单 → 派发/接单/到达/处理
→ 复飞验证 → 关闭工单 → 报告KPI更新
```

也可以在“工单中心”或“移动运维”页面手动点击每一步。

## 三、页面说明

- **集控大屏**：基地 KPI、方阵数字孪生、活动告警和事件流。
- **GIS 孪生**：方阵边界、缺陷热力、巡检航线、机巢/机器人、道路软基区、移动导航终点和 GeoJSON 导入。
- **可靠集成演示**：Outbox 消息箱、模拟接口故障、失败重试、幂等键、EAM 回调和可选 Webhook 签名。
- **组串监测**：同 MPPT 电流对比、离散率、趋势、组串明细表。
- **巡检任务**：无人机/机巢/机器人任务进度和装备编组。
- **AI 诊断**：模拟可见光、红外热斑、IV 曲线、置信度和处置建议。
- **工单中心**：待派发、待接单、处理中、待复核、已关闭看板及时间线。
- **移动运维**：手机端工单导航、路线距离/预计时间、处理步骤、照片、备件、处理后指标、通知中心和状态操作。
- **系统集成**：SCADA/IEC 104/Modbus、PMS、EAM 工单、无人机云、机器人平台、消息网关和 GIS 图层的模拟适配器、字段映射、Outbox 重试与同步日志。
- **分析报告**：闭环工单、恢复电量、事件记录、CSV 台账导出，可浏览器打印为 PDF。
- **演示控制台**：自动巡演、异常注入、重置和预留接口说明。

## 四、主要 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/state` | 获取全站状态 |
| GET | `/api/report` | 获取报告数据 |
| POST | `/api/sim/trigger` | 注入 `fuse` 或 `dust` 场景 |
| POST | `/api/sim/reset` | 重置数据库和演示状态 |
| POST | `/api/missions` | 创建无人机/机器人任务 |
| POST | `/api/defects/{id}/confirm` | 确认缺陷并生成工单 |
| POST | `/api/work-orders` | 手动创建工单 |
| POST | `/api/work-orders/{id}/transition` | 工单状态流转 |
| POST | `/api/integrations/{id}/sync` | 手动检查/同步指定集成通道 |
| POST | `/api/integrations/sync-all` | 全部集成通道连通性检查 |
| POST | `/api/integrations/{id}/failure` | 开启/关闭指定通道模拟故障 |
| POST | `/api/integrations/outbox/{id}/retry` | 重试失败的出站集成消息 |
| POST | `/api/gis/geojson` | 导入 GeoJSON FeatureCollection 图层 |
| POST | `/api/webhooks/scada-alarm` | 模拟接收外部 SCADA/PMS 告警 Webhook |
| POST | `/api/webhooks/eam-callback` | 模拟接收 EAM 工单状态回调 |

工单动作：

```text
dispatch → accept → arrive → process → complete → close
```

`complete` 后系统自动创建复飞验证任务；验证通过后才允许 `close`。提交完成时传入 `{"verifyOutcome":"fail"}` 可演示复飞不通过、工单退回返工的分支。

同一异常未关闭前重复注入会被幂等忽略；同一缺陷重复确认不会生成多张工单。缺陷确认、工单创建、派发、接单、到达、处理、复飞、关闭和通知都会生成集成同步日志与 Outbox 消息；工单中保留模拟的 EAM/PMS 外部单号，便于讲解真实系统的幂等关联、失败重试和状态回写。

## 五、数据与持久化

- 数据库：`data/demo.db`，SQLite。
- 首次启动自动写入 6 个方阵、72 路组串、机巢、KPI 和初始事件。
- 服务重启后保留最近一次操作状态；需要反复路演时建议演示前重置。
- `reset-demo.bat` 会自动探测 `8000—8029` 端口上的运行服务；服务未启动时删除本地数据库。

## 六、自检脚本

服务启动后，可运行后端闭环 API 测试：

```powershell
python backend\smoke_test.py http://127.0.0.1:8000
```

该脚本会自动执行“重置 → 异常注入 → 巡检 → AI 缺陷 → 工单流转 → 复飞 → 关闭 → 报告校验”。

后端状态机单元测试（使用临时数据库，不影响演示数据）：

```powershell
python backend\test_server.py
```

如需浏览器真实渲染和自动点击测试，先启动带调试端口的 Chrome，再执行：

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --headless=new --remote-debugging-port=9222 --user-data-dir="data\chrome-test" http://127.0.0.1:8000/
node backend\ui_smoke.mjs http://127.0.0.1:8000
```

需要重新生成 README 中的界面截图时（1440×900，2 倍像素密度）：

```powershell
node backend\capture_screens.mjs http://127.0.0.1:8000
```

脚本会先跑一遍完整闭环，再逐页截取到 `docs/screenshots/`。

## 七、环境变量与安全边界

复制 `.env.example` 后按需配置；当前启动脚本不会自动加载 `.env`，可在 PowerShell 中通过 `$env:PVOM_WEBHOOK_SECRET="..."` 设置。

- `PVOM_HOST`：监听地址，默认 `127.0.0.1`；局域网演示设为 `0.0.0.0`。
- `PVOM_DB`：SQLite 路径，默认 `data/demo.db`。
- `PVOM_WEBHOOK_SECRET`：配置后校验 `X-Signature: sha256=<HMAC-SHA256(raw body)>`。
- `PVOM_WEBHOOK_TOKEN`：配置后也允许使用 `X-Demo-Token`。

Webhook 签名和幂等仅为接入示例；平台页面本身尚未实现用户登录、角色权限和操作审计鉴权，不能直接暴露到公网。

## 八、后续真实接入边界

当前后端已预留统一状态和 API 边界，后续可替换：

- MQTT / Modbus / IEC 104 遥测接入；
- 逆变器、智能汇流箱、气象站和电表数据；
- 无人机机巢云 API 与机器人平台；
- 真实 CV/IV 诊断模型；
- 飞书、短信或企业工单系统通知；
- 真实 GIS 地图、权限体系和云端部署。

## 九、目录结构

```text
pv-om-demo/
├─ backend/
│  ├─ server.py          # 零依赖 Web 服务、SQLite、模拟引擎、状态机
│  ├─ smoke_test.py     # API 闭环自检
│  ├─ test_server.py    # 幂等、状态机、返工和 Outbox 单元测试
│  ├─ ui_smoke.mjs       # Chrome 浏览器自动巡演自检
│  ├─ capture_screens.mjs# 生成 README 界面截图
│  └─ reset_client.py   # 多端口重置/离线清库
├─ frontend/
│  ├─ index.html
│  ├─ styles.css
│  └─ app.js
├─ docs/screenshots/     # README 使用的界面截图
├─ data/                 # SQLite 数据库和测试截图，自动生成
├─ .gitignore
├─ .gitattributes
├─ .env.example
├─ LICENSE
├─ start-demo.bat
├─ start-lan-demo.bat
├─ reset-demo.bat
├─ demo-script.md
└─ README.md
```

## 十、许可

MIT License，详见 `LICENSE`。项目中的场站名称、设备编码、接口地址和坐标均为演示占位数据，不代表任何真实电站。
