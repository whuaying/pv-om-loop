# 库布其光伏巡检 V4.9.1

本版基于 d839076，参见 [V4.9.1 更新与验收说明](docs/V4.9.1.md)。单文件版直接运行 PVOM-Demo-V4.9.1.exe，放在有写权限的目录，保留同级 data 目录。下方批处理入口适用于带运行库的目录版。

> **产品文档**：[《光巡智维 PV-OM Loop 产品说明书 V4.9》](docs/PRODUCT_OVERVIEW_V4.9.md) ｜ [V4.9 演示与验收](./V4.9演示与验收.md)

Windows x64 用户请完整解压，双击 **启动V4.9.bat**。使用包内运行库和独立数据库。首页点 **巡检指挥台** 进入 007，点 **快捷操作** 进入业务演示。详见 [演示与验收](./V4.9演示与验收.md)。

基线为 5811616，融合 c6c1664 的界面与导航。下文保留前序版本的接口资料和开发说明。V4.9 的入口、数据有效性和测试结论以本版验收记录为准。

## 本机分角色登录演示

使用 Python 3.10 或更高版本。Windows 双击 [start-role-demo.bat](start-role-demo.bat)，其他平台在仓库根目录运行 `python -B backend/role_demo.py`。浏览器会打开 `http://127.0.0.1:8020/login`，端口占用时以终端打印的地址为准。

1. 选择一张身份卡，账号和本轮临时密码会自动填入。点击「登录」，系统通过原登录接口验证身份。
2. 在总览点 A03 故障方阵，观察不同角色可使用的按钮。管理员可以打开「平台 → 用户管理」，查看虚拟账号和登录记录。
3. 点右上角头像，选择另一位演示人员，在登录页确认身份后再次登录。切换时退出原会话，保留本轮的告警、巡检任务和工单。点「退出登录」可回到空白表单。

| 演示人员 | 账号 | 角色 | 适合演示 |
| --- | --- | --- | --- |
| 林知夏 | `admin` | 管理员 | 查看平台用户、设置参数、模拟异常或重置场景 |
| 陈启航 | `operator` | 操作员 | 从 A03 派无人机复核、确认缺陷并处理工单。无平台管理和场景重置权限 |
| 苏晴 | `viewer` | 只读用户 | 查看同一方阵、任务进度、告警和报告。不能派发任务或变更工单 |

演示服务仅监听本机回环地址。启动时建立隔离的临时数据库，生成三个随机密码并预置一条 A03 组串异常。为方便夜间路演，模拟气象默认回放北京时间 2026 年 12 月 16 日 13 时。管理员可在「参数设置」中清空「固定回放时刻」以恢复实时模拟。可访问本机演示页的人均可切换到任一演示身份，包括管理员。请勿代理到公网或输入真实账号、密码和现场数据。结束时按 Ctrl+C，重新启动会生成新密码并重置模拟进度。

原来的 `start-demo.bat`、`start-lan-demo.bat` 和 `backend/server.py` 不启用身份卡和演示密码预填接口。

## TokenDance AI 证据研判（可选）

TokenDance 接入只生成只读诊断说明，不会确认缺陷、派发巡检、创建工单或控制设备。页面先显示当前 fuse/dust 服务端证据快照和 SHA-256，操作员显式勾选确认后才会发送。prompt 和模型回复不写数据库或审计日志；模型回复只临时返回当前页面。余额不足时，服务端为完成支付后的一次重试最多缓存请求 30 分钟。

1. EXE 固定归因 URL 为 `app://pvom-desktop`，授权回调固定使用 `http://127.0.0.1:8765/api/tokendance/callback`。授权时若本机 8765 端口被占用，启动授权会失败并提示释放端口；不会偷偷换 callback 地址。
2. Web 部署用 `PVOM_TOKENDANCE_APP_URL` 设置平台绑定的固定归因地址，用 `PVOM_TOKENDANCE_CALLBACK_URL` 设置部署站点的 HTTPS 回调。前端从服务端读取归因地址。Windows 源码版可通过 `启动V4.9.bat` 使用内置回环回调配置。
3. Windows EXE 使用 Windows Credential Manager（`keyring`）。云端/无 keyring 环境必须配置至少 32 字符的 `PVOM_TOKENDANCE_ENCRYPTION_KEY` 并安装 `cryptography`；没有安全存储就拒绝保存 Key，不会退回明文。EXE 入口固定监听 loopback `127.0.0.1:8765` 回调；8765 被占用时 EXE 仍可启动，但 TokenDance 授权不可用。
4. 模型调用由后端代理，每次带 `X-App-URL` 和 `Idempotency-Key`。流式模式关闭以支持安全支付恢复。余额不足时服务端短期缓存原始非流式请求，前端每 3 秒查询支付状态；只有平台返回 `paid` 才重试一次，充值 URL 不自动打开，支付宝只响应用户点击。

接口：`POST /api/tokendance/auth-url`、`GET /api/tokendance/callback`、`GET /api/tokendance/status`、`POST /api/tokendance/chat`、`GET /api/tokendance/balance`、`POST /api/tokendance/payment/session`、`POST /api/tokendance/payment/status`、`POST /api/tokendance/chat/retry`、`POST /api/tokendance/forget`、`POST /api/tokendance/redeem`。授权和 Key 删除需要管理员；带 `pilot:replay` 权限的操作员可以研判/充值/重试；viewer 只能查看连接状态。余额查询和支付状态查询要求登录，不公开匿名访问。密钥、OAuth code、verifier、prompt 和模型回复不会写入日志。

详细配置见 [.env.example](.env.example)。诊断复核与数据回放共用 TokenDance 面板。面板可查看最近一小时的最新用量记录，评委演示可使用独立的模拟充值流程。

## 工程档案与模型边界

- 项目：库布其防沙治沙和风电光伏一体化工程项目；地点：内蒙古自治区鄂尔多斯市杭锦旗吉日嘎朗图镇库布其沙漠；工程总装机容量：1000 MW（按项目方提供信息登记）。
- 风电/光伏容量拆分、实际方阵/风机台账、道路与机巢位置、工程边界和实测运行数据尚未提供；系统不按总容量比例推导这些信息。
- 当前巡检业务仍运行在六个示范方阵、120 MW 光伏模型和模拟运行数据上。GIS 中的 ENU 坐标、道路、围栏和机巢均为演示布局，不能用于现场导航、成本结算或设备作业。
- 将此系统转为该工程现场系统前，需导入实际风光容量拆分、场界及坐标基准、方阵/设备编码、机巢与道路测绘资料、运维班组出发点、气象与运行数据接口，并校核用户权限及现场操作规程。

## V4.8 · 本轮多源数据免费 API 接入（feat/v48-integrations）

在合并 `origin/feat/weather`（ECMWF IFS via Open-Meteo、Sentinel-2 NDVI、GIS 坐标与导出、日级历史、遥感 NDVI 面板）并解决 9 个冲突文件后，本轮按顺序补齐可审计的多源数据能力：

| 能力 | 接口 / 模块 | 口径与边界 |
|---|---|---|
| 站点真实坐标可配置 | `backend/weather.py`、`backend/admin.py`（`weather.lat/lon/coordSource`） | 默认 `40.656908°N, 107.677878°E` 为 007 公开遥感估算场界中心（**未测绘校准**，`verified=false`），可在参数设置修改；气象序列与页面标注来源 |
| 空气质量 / 沙尘辅助 | `backend/air_quality.py`、`GET /api/air-quality` | Open-Meteo Air Quality（CAMS，CC BY 4.0），免 Key；含 PM10 / PM2.5 / 沙尘 / 欧洲 AQI 与风险分级，约 11 km 区域模式，仅辅助不替代站内传感器/IV 证据；无网络回退内置样例并标注非实时。`PVOM_AQ_MODE=auto|sample|off`，`PVOM_AQ_URL` 可换企业网关 |
| 辐照分量（DNI/DHI） | `backend/weather.py`、`GET /api/weather/series` | Open-Meteo ECMWF IFS 同一请求追加 `direct_normal_irradiance`、`diffuse_radiation`、`direct_radiation`（免 Key，CC BY 4.0）；当前实况与逐时序列输出 `dni` / `dhi`；模拟源按云量近似拆分，仅演示。不调用和风收费的太阳辐射、台风、海洋接口 |
| NASA POWER 历史基线 | `backend/power_baseline.py`、`GET /api/power-baseline` | NASA POWER 2015–2024 月度气候态（免 Key）：GHI、晴空 GHI、气温、风速、降水；缓存 30 天，失败回退内置离线快照并标注；仅作历史基线对照，非站内实测。`PVOM_POWER_MODE` 取 `auto` / `sample` / `off`，`PVOM_POWER_URL` 可换企业网关；该域名 IPv6 易挂起，适配器固定 IPv4 |
| 电价与碳因子官方资料表 | `backend/reference_data.py`、`GET /api/reference-data`、`POST /api/reference-data/review`（管理员） | 记录来源 URL、生效期、文件 SHA-256、适用电压等级、人工复核状态与边界。碳因子 0.5777 kgCO₂e/kWh（生态环境部 2024 年全国电力平均，已核验正文并登记页面哈希）；内蒙古电力 2026-12 代理购电价格表已按察右中旗、察哈尔右翼前旗政府官网转载公告图人工核读，录入单一制/两部制共 10 档电度电价、分时电价、容需量电价、1.5 倍表与代理购电价格明细并登记公告图 SHA-256（集团官网原始 PDF 直链下载仍受限，`originalSourceSha256` 暂缺），通过加减关系复算校验；仅作购电侧目录参考，**不得直接作为光伏上网电价或清洗结算电价**。清洗决策页提供电压等级、用电分类、峰平谷与 1.5 倍表选择，需人工点击“填入有效电价”，不静默覆盖测算假设。总览 KPI 不写死碳减排量；仅在录入带凭证的核验电量后计算 `carbonAvoidedEstimateT` 电网平均替代排放估算，`carbonReductionT` 仍保持 `null`，不冒充核证减排量 |
| 国内需 Key 服务（可选） | `backend/cn_services.py`、`GET /api/cn-services` | 和风天气（实况）、天地图（地址反查）、高德天气（城市实况）；环境变量 `PVOM_QWEATHER_KEY` / `PVOM_TIANDITU_KEY` / `PVOM_AMAP_KEY`（可配 `*_BASE` 与企业网关），和风需在控制台“设置”取专属 API Host 填入 `PVOM_QWEATHER_BASE`；天地图后端逆地理需使用**服务端 Key**，浏览器端 Key 只能用于前端浏览器 SDK；`PVOM_AMAP_ADCODE` 默认 150600；未配置 Key 时不联网，直接回退内置样例并标注“非实时”；`PVOM_CN_MODE=auto|sample|off`。仅在页面显式“刷新”且已配置 Key 时才尝试在线；空气质量与国内服务摘要均返回最近更新、缓存、过期和错误状态 |
| Copernicus Data Space（可选） | `backend/cdse.py`、`GET /api/cdse/health` | 零第三方依赖的 OAuth `client_credentials` 适配器，提供短时 Bearer 令牌缓存、CDSE STAC Sentinel-2 L2A 检索与健康摘要；OAuth 令牌与 STAC 检索已在线核验，S3 凭据保留给后续对象存储下载链路。环境变量 `PVOM_CDSE_OAUTH_CLIENT_ID` / `PVOM_CDSE_OAUTH_SECRET` / `PVOM_CDSE_S3_ACCESS_KEY` / `PVOM_CDSE_S3_SECRET_KEY`，写入被 Git 忽略的 `.env.local`；未配置、断网或坏报文时不阻塞现有 Element84/AWS 公开 COG 链路。S3 对象下载鉴权、配额限速仍需下载链路联调后固化 |
| 验证 | — | 后端 `python -B -m unittest discover -s backend` **155 项通过**；前端 `cd web; npm test` **49 项通过**；`npm run check` 与 `npm run build` 成功（`web/dist` 已更新）；巡检仿真包 **84 项通过**；`py_compile` 与 `git diff --check` 通过 |

**数据边界：** 空气质量与国内 Key 服务均为辅助参考；电价未复核、碳减排量未核证前不进入经营结论；站点坐标为公开遥感估算，不能用于现场导航或施工放样。

## V4.6 · 两套子系统与口径总表

仓库现由两套**解耦并存、通过只读入口连接**的子系统组成：

| 子系统 | 位置 | 当前口径 | 入口 / 命令 |
|---|---|---|---|
| 主站演示系统（V4.5.2） | `backend/`、`web/` | 6 个示范方阵、120 MW 光伏演示模型、72 路组串；模拟运行数据 | `start-demo.bat` → `http://127.0.0.1:8000` |
| 巡检仿真包（005/007） | `pv_inspection_sim/`、`deliverables/` | 005：六方阵合成基线；007：公开遥感估算 12.445 km²、11 个自然方阵 / 42 子簇，边界 `unverified_boundary` | 主站启动后访问 `/sim/real-station`、`/sim/baseline`，或见 `pv_inspection_sim/README.md` |

口径与边界速查：

- **1000 MW**：项目方登记的工程总装机，不是演示模型容量。
- **120 MW / 6 方阵**：主站业务演示模型，不代表现场。
- **12.445 km² / 11 方阵**：007 基于 Sentinel-2 10 m 影像 + Copernicus DEM 30 m 自动提取的真实电站估算布局，边界未经官方测绘确认，仅用于方阵级三维重构与空地协同仿真。
- 007 热红外视图全程为 `SIMULATED THERMAL` 模拟着色；电参量、热斑温度为确定性仿真；CAPEX/OPEX 为可配置工程示意单价，非企业报价。
- 规划 API 已接入主站业务库：主站 `/api/planner/*` 使用 SQLite 持久化、主站鉴权与审计；`pv_inspection_sim/integration/api.py` 的 8765 内存 Mock 仅保留作离线仿真用途，详见下节。

## V4.7 · 规划 API 主站联调与 3D 工作台瘦身

- **规划 API 接入主站业务库**：`/api/planner/*` 已挂载到主站（默认 `http://127.0.0.1:8000`），环境与规划结果写入主站 SQLite 的 `planner_environments` / `planner_results` 表，服务重启后仍可查询；沿用主站角色权限（`viewer` 只读，`operator` 及以上可写）与审计日志（`planner_environment` / `planner_plan` / `planner_replan`）。`GET /api/planner/results` 提供结果摘要列表；独立内存 Mock（`python -B -m pv_inspection_sim serve-api`，8765 端口）仍保留用于离线仿真。
- **联调示例**：`pv_inspection_sim/integration/examples/` 内置 100 m × 80 m 图像参考合成环境。主站启动后可执行：

  ```powershell
  python -B pv_inspection_sim/integration/demo_client.py --base-url http://127.0.0.1:8000 --output-dir outputs/planner-client
  ```

  依次跑通 health → environment → plan → result → replan → optimize-fleet 全链路并输出 JSON。
- **3D 工作台体积**：生成器 `pv_inspection_sim/airground/console.py` 与两份交付 HTML 改为内嵌图片 WebP、GLB gzip 后浏览器端用原生 `DecompressionStream` 解压、JSON 紧凑打包。007 工作台 30.00 MB → 8.22 MB，005 工作台 19.05 MB → 4.38 MB，仍为单文件离线可打开；修改后 007 浏览器审计 20/20 通过，005 基线冒烟通过。
- **联调边界**：主站不会自动把规划结果写入 `/api/missions` 任务单，`integration/adapter.py` 仍为显式资产映射 helper；规划环境中的 `IMG-*` / `PV-CAND-*` 资产与主站 6 个演示方阵没有自动绑定。
- **历史提示**：本次优化只改变当前版本文件；旧提交中的 30 MB / 19 MB HTML 仍留在 Git 历史中，全新克隆仍会下载历史对象。如需彻底清理需在团队协调后重写历史并强推，本次未执行。

第三方许可与数据署名见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[DATA_SOURCES.md](DATA_SOURCES.md)。

当前主线在 V4.4 可配置多源诊断上补齐“策略选择—覆盖验收—清洗工艺—多期对比—价值核验—弱网作业”：

- 巡检策略按相同应检范围比较人工、无人机与分区协同，标注不可行区域、质量不可比方案、最低可行预算和次优差额；地面里程按 `groundOrigin` 坐标原点计算。
- 多源诊断保留原始观测 ID、采集时间、范围、质量状态与重复凭据标记；同一原始证据被多个适配器引用时不重复计为独立来源。
- 航线任务记录应检面积；证据验收必须提交合格覆盖面积，低于 99.99% 不允许关闭覆盖验收。当前仍为人工录入/模拟面积，不声称已由真实相机足迹自动推算。
- 清洗支持人工湿洗、机械湿洗、机器人干洗和等待降雨四种工艺，纳入 PM10、风速、降雨、用水与折旧维护口径；等待降雨只作为气象情景，不生成现场工单。预测、现场投入和核验收益分开记录。
- 分析报告增加历次巡检变化表；GIS 支持方阵多选高亮；价值页区分模拟预算、现场记录与核验结果；离线队列按用户和站点隔离，并带幂等 ID 与冲突标记。

验收命令（均使用临时数据库，不影响 `data/demo.db`）：

```powershell
python -B -m unittest discover -s backend   # 44 项后端测试
cd web; npm test                            # 21 项前端逻辑测试
python -B -m unittest discover -s pv_inspection_sim -t .   # 84 项仿真包测试（需先安装 pv_inspection_sim/requirements.txt）
python -B backend\check_v43.py              # 清洗、工单、覆盖与策略浏览器验收
python -B backend\check_fusion.py           # 多源诊断浏览器验收
python -B backend\check_web.py              # 21 条路由、权限与闭环巡演
```

或使用根目录一键脚本（见 `verify-all.ps1 -?` 注释）：

```powershell
pwsh -File .\verify-all.ps1 -SimPython "C:\path\to\python.exe"
```

演示话术与单人操作路径见 [demo-script.md](demo-script.md)。

## V4.4 · 可选数据源诊断

[多源诊断操作与接口](docs/V4.4.md) · [运行截图](docs/preview-web/fusion.png)

进入「诊断与工单 → AI 诊断」可切换来源、增加外部判读、比较结果并按告警归档。普通重置保留来源配置。

## V4.3 分区清洗与巡检对照

[新版操作与验收](docs/V4.3.md) · [巡检截图](docs/preview-web/v43.png)

清洗按批准范围生成分区工单，支持限水、返工、投入登记和人工核验。巡检按相同范围对比三种方案，区分计划、完成和凭据覆盖。默认使用模拟数据。
---

# V4.4 · 气象监测、EC 预报与遥感（已合入 V4.8）

[气象说明](docs/气象.md) · [V4.4 功能说明](docs/V4.4功能.md) · 巡检作业 → 气象监测 / 三维孪生

模拟气象站跟随真实时间（昼夜与季节按真实日期计算），总览显示天气速览。演示控制台可注入沙尘暴、大风、降水、高温、寒潮五种气象过程，触发蓝黄橙红预警告警、无人机/清洗作业暂缓与协同排程“天气待复核”。组串断路判据、积灰证据、复飞验证与数据接入回放均按辐照与组件温度归一化，低辐照时段仍可正确诊断。参数设置可将气象数据源切换为 ECMWF IFS（EC，经 Open-Meteo 转发，CC BY 4.0）；获取失败或过期时显式回退模拟预报并标注，禁止静默回退为晴天。夜间与低辐照不作放飞限制；夜间路演可把“固定回放时刻”设为白天。

---

# 库布齐光伏巡检 V4.2 · 新版前端

启动方式不变：双击 [start-v4.bat](start-v4.bat)（或 `start-demo.bat`）。服务优先托管 `web/dist` 中的新版前端；旧版原生前端保留在 `/legacy/`，`web/dist` 不存在时自动回退旧版。

![运行总览](docs/preview-web/overview1440.png)

[组串监测](docs/preview-web/monitor1440.png) · [分析报告](docs/preview-web/report1440.png)

- 布局沿用 [RuoYi-Vue3（云枢）](https://github.com/WadeZh/RuoYi-Vue3)：左侧菜单、顶栏、页签，亮 / 暗主题，标准 / 大字 / 路演三种显示模式，窄屏自动收纳菜单。
- 21 个业务与平台路由可访问（总览、GIS、组串监测、巡检任务、AI 诊断、工单中心、移动运维、巡检决策、清洗决策、价值验收、调度测算、分析报告、设备台账、数据接入、系统集成、演示控制台，以及用户/角色/公告/参数/日志和个人中心），自动闭环巡演、离线队列与断网快照沿用。
- 新增平台管理（仅管理员可见）：登录页与会话登录、用户管理、角色权限、操作日志、通知公告、参数设置；个人中心可修改本人密码。参数设置中的复核时长与断路判据阈值即时生效。
- 账号：本机回环且未设置 `PVOM_ADMIN` 时免登录，等同管理员；设置 `PVOM_ADMIN` / `PVOM_OPERATOR` / `PVOM_VIEWER` 后进入登录页。环境变量账号为内置账号，其余账号在“用户管理”中创建并保存在数据库。
- 演示提醒：本机 `start-v4.bat` 免登录，不要现场登录；用 `start-lan-demo.bat` 给手机演示时，启动窗口打印的临时管理员密码要提前抄下。连续输错 5 次密码会锁 5 分钟。
- 会话：改角色、停用、删除账号、管理员重置密码后，该账号已登录的会话立即按最新状态生效或失效；本人改密后当前会话保留，其他设备上的旧会话立即失效。
- 演示话术里的页面位置见 [demo-script.md](demo-script.md) 顶部的“界面位置”对照表（左列是旧版叫法，右列是新版菜单路径）。
- 前端开发：`cd web` 后执行 `npm install` 与 `npm run dev`（5173 端口，`/api` 代理到 8000）。改完后执行 `npm run build` 生成 `web/dist`，该目录已纳入版本管理，演示机无需 Node。页面与组件约定见 [web/README.md](web/README.md)。

---

# 库布齐光伏巡检 V4.1 · 协同演示版

[积灰清洗经济决策说明](docs/清洗决策.md) · [页面实测截图](docs/cleaning-v41.png)

双击 [start-v4.bat](start-v4.bat)，使用独立 data/v4-demo.db，不迁移 V3 自定义配置。此前导出的台账可在设备台账预览后导入。[reset-v4.bat](reset-v4.bat) 保留台账并清空演示业务。请用启动窗口打印的实际地址。

在“分析决策”进入智能巡检决策，先点模拟低电流和模拟积灰，再选一台或两台设备，预演后确认模拟派发。等待任务完成，进入诊断与工单。积灰需两区都完成才生成一次诊断。清洗决策随组串电流刷新。降本增效驾驶舱独立使用六区预算假设，未读入真实账单。原调度测算的规划沙盘仍独立运行。

[页面截图](docs/v4-decision.png) · [接口与测试](docs/V4.md)

---

以下保留 V3 基线操作说明，V4 请使用上方启动与重置入口。

# 沙戈荒光伏智能巡检闭环演示系统 V3.2.1

**首次体验新版请双击 [start-v3.bat](start-v3.bat)**，使用独立的 `data/v3-demo.db`，原演示库不变。已有旧服务时，请使用新窗口打印的地址。

新增 [升级说明与验收方法](docs/V3.md)。从“分析决策 → 调度测算”切换道路与机巢状态，在“数据接入”加载示例或导入 JSON。主流程继续使用模拟设备和模拟影像。

面向中国西北沙戈荒地区复杂地形、沙漠软基地、光伏场区面积大、人工巡检周期长等场景的**可运行模拟 Demo**。当前版本不连接真实逆变器、无人机或机器人，主流程中的遥测、AI 结果、设备任务和工单均由内置模拟器生成；场站名称、KKS 编码与接口地址均为脱敏占位。

一次完整的闭环业务：

```text
异常注入 / SCADA 告警 → 组串诊断 → GIS 定位 → 无人机复核 → AI + IV 诊断
→ 缺陷确认 → PMS/EAM 工单 → 移动端处置与导航 → 复飞验证 → 关闭报告 → 外部系统同步
```

## V3.2 设备台账

[设备台账界面](docs/preview-v31/asset-book.png) · [映射使用说明](docs/设备台账.md)

先关闭仍在使用相同数据库的旧服务，再启动新版。选择“系统管理 → 设备台账”，也可点击总览的“模拟台账，现场映射待确认”。默认演示对象 A03-S11 采用样例通道 MPPT03。编辑或导入 CSV、JSON 后先预览，再确认保存。演示重置和自动巡演保留映射。已关闭记录与历史消息保留当时编号。

## V3.2 界面预览

![运行总览](docs/preview-v31/overview1440standard.png)

[夜间总览](docs/preview-v31/overview1440night.png) · [移动工单](docs/preview-v31/mobile390standard.png) · [调度测算](docs/preview-v31/lab1440standard.png) · [GIS](docs/preview-v31/gis1440standard.png)

总览通过 /api/state 获取站点参数、方阵和组串、告警、工单、损失及事件时间。截图来自临时库的双告警演示。新实例没有活动告警时显示空状态。调度测算初始容量取自站点，可单独修改测算假设。

右上角可切换标准、大字、路演和夜间模式。路演模式隐藏最近动态。进入“系统管理 → 演示控制台”启动自动巡演。窄屏、大字和路演模式使用菜单按钮。工单处理中如需模拟复飞失败，打开“更多”。复查 UI 可运行 python backend/check_ui31.py，需要 Chrome 和 Python Playwright。脚本使用独立数据库，重新生成本节截图并检验页面宽度、导航、打印和数据更新。

## 一、启动方式

### Windows 一键启动

沿用原演示库可双击：

```text
start-demo.bat
```

启动后浏览器会自动打开 `http://127.0.0.1:8000`。若 8000 端口被占用，系统会自动尝试 8001—8029，具体地址以命令行窗口输出为准。

### Windows 单文件 exe（免装 Python）

从 GitHub Releases 下载 `PVOM-Demo-V4.9.exe`，放到一个可写文件夹后双击即可。浏览器会自动打开本机地址；窗口保持打开即服务运行中，关闭窗口或按 `Ctrl+C` 停止。首次启动在同目录自动创建 `data\demo.db`，演练库写入 `runs\`，不会污染系统其他位置。程序会短暂解包静态资源到同目录的 `_MEI*` 临时文件夹，正常运行退出后自动清理。

如需自行构建（Windows，Python 3.10+）：

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean pvom_exe.spec
```

产物在 `dist\PVOM-Demo-V4.9.exe`。若本机杀毒软件在写入阶段占用新生成的文件，可先把 `--distpath` 指到其他目录重试。

### 命令行启动

```powershell
cd pv-om-demo
python backend\server.py
```

要求：Python 3.10 及以上；**无需 pip install 第三方依赖**。

### 局域网/真机访问

双击 `start-lan-demo.bat`，服务将监听 `0.0.0.0`。手机与电脑连接同一受信任网络后，使用控制台输出的局域网 IP 访问。如果未设置 PVOM_ADMIN，控制台会打印临时 admin 密码。仅限隔离演示网络，结束后请关闭服务。

### 重置演示数据

- 页面内进入“演示控制台 → 重置数据”；
- 用 V3 启动的服务双击 `reset-v3.bat`，默认服务双击 `reset-demo.bat`。两者均保留台账。误改编号可在设备台账中预览并恢复单串或全部样例。
- 新版独立库请在页面中重置。重置会覆盖上一次重置前快照，请提前另存重要数据。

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
- **调度测算**：独立规划沙盘，人工/无人机/混合三种方案单轮成本、首投、回收期与排程对照；可切换道路通行状态、停用机巢和软基步行，评估复杂地形下的改派。
- **数据接入**：导入带时间戳的 JSON 遥测、逐点回放、按规则对比同组电流中位数与清洁参考，外部模型结果单独展示。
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
| POST | `/api/sim/reset` | 重置数据库和演示状态（不删除规划 API 的持久化表） |
| POST | `/api/sim/weather` | 注入 / 清除气象过程（沙尘暴、大风、降水、高温、寒潮） |
| GET | `/api/weather/series`、`/api/history/daily`、`/api/remote/ndvi` | 气象序列、历史日汇总与离线遥感 NDVI 数据 |
| GET | `/api/air-quality` | 空气质量/沙尘辅助（Open-Meteo Air Quality，`?refresh=1` 强制刷新；失败回退样例并标注） |
| GET | `/api/power-baseline` | NASA POWER 2015–2024 月度气候态历史基线（`?refresh=1` 强制联网；失败回退离线快照并标注） |
| GET | `/api/reference-data` | 电价与碳因子官方资料表（来源、生效期、哈希、复核状态、适用边界） |
| POST | `/api/reference-data/review` | 人工复核/更正资料条目（仅 admin/local；未录入电价不得复核通过；碳电量基线必须附凭证） |
| GET | `/api/cn-services` | 国内可选 Key 服务汇总（和风天气/天地图/高德天气；`?refresh=1` 且已配置 Key 时才联网） |
| GET | `/api/cdse/health` | CDSE OAuth/S3 配置与令牌健康摘要（`?refresh=1` 时在线换取令牌；不回显密钥） |
| GET | `/api/planner/health`、`/api/planner/schema`、`/api/planner/results` | 规划 API 健康检查（`storage: "sqlite"`）、v1.0 契约与结果摘要列表 |
| GET / POST | `/api/planner/environment`、`GET /api/planner/environment/{id}` | 登记/读取规划环境（写入 `planner_environments`） |
| POST | `/api/planner/plan`、`/api/planner/replan`、`/api/planner/optimize-fleet` | 规划、重规划（版本递增）与机队对比 |
| GET | `/api/planner/result/{plan_id}` | 读取规划结果（写入 `planner_results`，重启后仍可查询） |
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
| POST | `/api/webhooks/telemetry` | 接收带时间戳的遥测批次（单资产，最多 5000 点） |
| GET | `/api/weather/series` | 气象实况、EC 预报、预警与作业窗口 |
| GET | `/api/history/daily` | 日级运行历史（发电/实时 PR/气象日汇总/告警统计） |
| GET | `/api/remote/ndvi` | 卫星遥感 NDVI 筛查缓存（离线处理后可用） |
| POST | `/api/sim/weather` | 注入 / 清除气象过程（沙尘暴、大风、降水、高温、寒潮） |
| GET | `/api/feed` | 获取最近一批遥测诊断结果 |
| POST | `/api/replay` | 对历史遥测只做计算，不产生工单 |
| GET | `/api/gateway/events` | 拉取待外部确认的网关消息（需配置通道） |
| POST | `/api/gateway/ack` | 外部系统按幂等键确认消息 |
| GET / POST | `/api/auth/info`、`/api/auth/login`、`/api/auth/logout`、`/api/auth/password` | 登录态、登录、退出、修改本人密码 |
| GET / POST | `/api/system/users`、`/roles`、`/logs`、`/notices`、`/configs` | 平台管理：用户、角色矩阵、操作日志、通知公告、参数 |

平台管理接口的字段见 [web/README.md](web/README.md)。`/api/planner/*` 沿用 v1.0 契约原始 JSON 响应（不套主站 `{code,data}`），错误为 `{"error": "..."}`；`viewer` 可读、`operator` 及以上可写。

工单动作：

```text
dispatch → accept → arrive → process → complete → close
```

`complete` 后系统自动创建复飞验证任务；验证通过后才允许 `close`。提交完成时传入 `{"verifyOutcome":"fail"}` 可演示复飞不通过、工单退回返工的分支。

同一异常未关闭前重复注入会被幂等忽略；同一缺陷重复确认不会生成多张工单。缺陷确认、工单创建、派发、接单、到达、处理、复飞、关闭和通知都会生成集成同步日志与 Outbox 消息；工单中保留模拟的 EAM/PMS 外部单号，便于讲解真实系统的幂等关联、失败重试和状态回写。

## 五、数据与持久化

- 数据库：`data/demo.db`，SQLite。
- 首次启动自动写入 6 个方阵、72 路组串、机巢、KPI 和初始事件。
- 规划 API 的输入环境与规划结果分别持久化到 `planner_environments`、`planner_results` 表；`/api/sim/reset` 仅重置演示状态，不清空这两张表。
- 服务重启后保留最近一次操作状态；需要反复路演时建议演示前重置。
- `reset-demo.bat` 会自动探测 `8000—8029` 端口上的运行服务；仅重置与默认数据库或 PVOM_DB 匹配的免登录实例，未匹配时保留数据库。

## 六、自检脚本

服务启动后，可运行后端闭环 API 测试：

```powershell
python backend\smoke_test.py http://127.0.0.1:8000
```

该脚本会自动执行“重置 → 异常注入 → 巡检 → AI 缺陷 → 工单流转 → 复飞 → 关闭 → 报告校验”。

后端单元测试共 44 项（状态机、网关、平台鉴权、融合去重、里程原点、清洗约束、工程容量档案、静态托管、新工作台入口，以及规划 API 主站联调：SQLite 持久化/重启回读、契约错误、角色矩阵、无 GIS 依赖导入与 `demo_client.py` 全链路），使用临时数据库，不影响演示数据：

```powershell
python -B -m unittest discover -s backend
```

仿真包单元测试 84 项（需先 `pip install -r pv_inspection_sim/requirements.txt`）：

```powershell
python -B -m unittest discover -s pv_inspection_sim -t .
```

主站服务启动后，还可直接打开新合并的离线三维双光工作台（只读静态页面）：`/sim/real-station`（007 真实电站估算布局）与 `/sim/baseline`（005 六方阵基线）。GIS 页（`/inspection/gis`）的“三维双光巡检”视图已同源内嵌工作台（`?embed=1` 隐藏重复标题与底部长说明），支持全屏与新窗口打开；`/diagnosis/mobile` 页头也提供直达入口。

`test_gateway.py` 验证网关拉取、幂等确认、签名校验和未配置通道保持模拟；`test_admin.py` 验证会话登录、角色权限、用户管理约束、公告、参数与操作日志。

新版前端托管冒烟（需先 `npm run build`，使用临时数据库与进程内服务）：

```powershell
python -B backend\check_web.py
```

依次检查入口页与静态资源、history 路由回退、`/legacy/` 兼容、接口闭环、登录模式与角色权限；安装了 Python Playwright 时再逐页打开新版界面检查路由与页面报错。

旧版界面脚本 `check_ui31.py`、`check_v4.py`、`check_assets.py`、`check_browser.py`、`ui_smoke.mjs`、`capture_screens.mjs` 现在打开 `/legacy/`，其余用法不变。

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

复制 `.env.example` 后按需配置；后端启动时会零依赖读取仓库根目录 `.env` 与被 Git 忽略的 `.env.local`，`.env.local` 同名键优先；已有进程环境变量不被覆盖。

- `PVOM_HOST`：监听地址，默认 `127.0.0.1`；局域网演示设为 `0.0.0.0`。
- `PVOM_DB`：SQLite 路径，默认 `data/demo.db`。
- `PVOM_WEBHOOK_SECRET`：配置后校验 `X-Signature: sha256=<HMAC-SHA256(raw body)>`。
- `PVOM_WEBHOOK_TOKEN`：配置后也允许使用 `X-Demo-Token`。
- CDSE 可选凭据：`PVOM_CDSE_OAUTH_CLIENT_ID`、`PVOM_CDSE_OAUTH_SECRET`、`PVOM_CDSE_S3_ACCESS_KEY`、`PVOM_CDSE_S3_SECRET_KEY`；密钥只落本机 `.env.local`，不写入 Git、接口响应、日志或令牌缓存。
- 和风天气：`PVOM_QWEATHER_KEY` 为 API KEY；`PVOM_QWEATHER_BASE` 填控制台“设置”中的专属 API Host（旧公共 `devapi.qweather.com` 会返回 Invalid Host）。

本地回环默认免登录。设置 PVOM_ADMIN 后启用登录：浏览器进入登录页，使用会话令牌；脚本和旧版 `/legacy/` 界面仍可用 PVOM_ADMIN、PVOM_OPERATOR、PVOM_VIEWER 的 Basic 认证。PVOM_CAPTCHA=1 时登录页启用验证码。请求角色与路径记录在 audit 表，可在“平台管理 → 操作日志”查看。禁止直接暴露到公网，跨设备使用需要受信任网络和 HTTPS。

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
│  ├─ server.py          # 零依赖 Web 服务、SQLite、模拟引擎、状态机、网关与权限，同源托管 web/dist 与 /legacy/
│  ├─ admin.py           # 会话登录、用户、角色矩阵、操作日志、通知公告、参数设置
│  ├─ planner_store.py   # V4.7 规划 API 桥接：挂载 /api/planner/*，SQLite 持久化环境与结果
│  ├─ test_planner_bridge.py # 规划 API 主站联调、持久化与权限回归测试
│  ├─ pilot.py           # 遥测导入、诊断规则与历史回放（支持辐照归一化）
│  ├─ weather.py         # 模拟气象站、EC 预报接入、预警与作业门槛
│  ├─ history.py         # 历史日汇总与趋势数据
│  ├─ remote_sensing.py  # 离线 Sentinel-2 遥感 NDVI 缓存与展示
│  ├─ operations.py      # 清洗策略、复核与运维辅助计算
│  ├─ smoke_test.py      # API 闭环自检
│  ├─ check_web.py       # 新版前端托管冒烟（静态资源 / SPA 回退 / 登录模式 / 接口闭环）
│  ├─ test_server.py     # 幂等、状态机、返工、经济性测算和 Outbox 单元测试
│  ├─ test_gateway.py    # 网关拉取、幂等确认与签名校验
│  ├─ test_admin.py      # 会话鉴权、平台管理与静态托管测试
│  ├─ test_v45_guards.py # 重复凭据、地面里程原点、清洗工艺约束回归
│  ├─ check_v43.py       # V4.3/V4.5 清洗、工单、覆盖与策略浏览器验收
│  ├─ check_fusion.py    # V4.4/V4.5 多源诊断浏览器验收
│  ├─ check_browser.py   # 旧版界面 Playwright 页面巡检（/legacy/，需本机 Chrome）
│  ├─ ui_smoke.mjs       # 旧版界面 Chrome CDP 自动巡演自检
│  ├─ capture_screens.mjs# 生成旧版界面截图
│  └─ reset_client.py    # 多端口重置/离线清库
├─ web/                  # 新版前端：Vue 3 + Element Plus + Vite + Pinia
│  ├─ dist/              # 构建产物，由 backend/server.py 同源托管（已纳入版本管理）
│  ├─ src/views/         # 页面，路径与路由一一对应
│  ├─ src/store/         # 全站状态轮询、自动巡演、登录态、通知
│  ├─ src/components/Pv/ # 业务公共组件（页头 / 面板 / 指标卡 / 图表 / 工单操作）
│  ├─ public/pv-sw.js    # 离线外壳 Service Worker
│  └─ README.md          # 页面与组件约定、接口契约
├─ frontend/             # 旧版原生前端，挂在 /legacy/
│  ├─ index.html
│  ├─ styles.css
│  ├─ app.js             # 主流程视图
│  ├─ lab.js             # 调度测算与排程沙盘
│  ├─ pilot.js           # 数据接入与诊断回放
│  └─ sw.js              # 弱网缓存
├─ pv_inspection_sim/     # 独立仿真包：地形规划、遥感分割、空地协同、真实电站布局、v1.0 契约（已接入主站 SQLite）
├─ deliverables/          # 005 六方阵与 007 真实电站交付物（报告、离线 3D 双光工作台 HTML、截图、测试汇总）
├─ audit/browser/         # 离线工作台 Playwright 审计脚本（浏览器路径自动探测）
├─ .github/workflows/     # CI：后端 44 + 前端 21 + 仿真 84 项测试与生产构建
├─ verify-all.ps1         # 本地一键复核脚本
├─ THIRD_PARTY_NOTICES.md # 第三方组件许可
├─ DATA_SOURCES.md        # 数据来源、署名与边界
├─ docs/
│  ├─ V3.md              # 升级说明与验收方法
│  ├─ preview-web/       # 新版前端截图
│  └─ screenshots/       # 旧版界面截图
├─ data/                 # SQLite 数据库和测试截图，自动生成
├─ .gitignore
├─ .gitattributes
├─ .env.example
├─ LICENSE
├─ start-v3.bat
├─ start-demo.bat
├─ start-lan-demo.bat
├─ reset-demo.bat
├─ demo-script.md
└─ README.md
```

## 十、许可

MIT License，详见 `LICENSE`；第三方组件与数据署名见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、[DATA_SOURCES.md](DATA_SOURCES.md)。主站演示模型中的场站名称、设备编码、接口地址和坐标为演示占位数据；007 真实电站布局基于公开遥感自动提取的 `unverified_boundary` 估算边界，不代表官方测绘或现场实测结果。
