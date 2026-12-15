# 库布齐光伏巡检｜四组并行开发包 v1

**17 日 15:00 前，四组各交付可替换模块。18 日 18:00 前，集成一条故障排查和一条积灰清洁闭环。** 以下排期暂按 2026 年 12 月、北京时间。先由团队确认时区。

本包是 V3.2.1 旁边独立运行的接口样例。不会连接主库，不会生成真实工单，不会调用卫星、气象或飞控服务。示例原点、地形、气象和航线均为合成数据，不能代表企业场址或用于飞行。未包含实际 GLB、卫片、EC 下载器或真实调度优化器。

## 每组第一步

把文件夹放在本地，打开 PowerShell，进入本目录。Python 3.10 及以上可跑，无需安装第三方包。JavaScript 示例另用 Node 或自己的前端工程。

~~~powershell
python -B check.py
node check-ui.mjs
python -B mock.py
~~~

浏览器打开 [场地上下文](http://127.0.0.1:8765/api/v1/context) 或 [默认排程](http://127.0.0.1:8765/api/v1/example)。结束按 Ctrl+C。另开同目录终端，试一次单机回放。启动窗口会打印实际地址，端口被占用时会自动顺延，以窗口为准。

~~~powershell
$request = Get-Content -Raw -Encoding UTF8 shared/request.json | ConvertFrom-Json
$request.available = @("U01")
$body = $request | ConvertTo-Json -Depth 12
$result = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/plans/preview -ContentType "application/json" -Body $body
$result.data.routes | Format-Table jobId,droneId,arrayId,startSec,endSec
~~~

期望单机依次从第 0、60、120 秒开始。默认双机从 0、0、60 秒开始。这里只检查并行关系，固定时长不能用于计算企业降本。端口默认 8765，被占用时自动顺延到 8766—8779 并打印实际地址，也可用环境变量 `TEAMKIT_PORT` 指定；地址与窗口打印不一致时以窗口为准。主程序的 8000 系列端口无需更改。

**不想起服务也可开工。** [场地与气象应答](examples/context.json) 和 [排程应答](examples/plan.json) 可直接导入本地工程，读取最外层 data。浏览器独立前端开发时用同源开发代理转发 /api/v1/ 至本机 8765（被占用则为窗口打印的端口），或把两个 JSON 放进自己工程的静态资源目录。不要从 file:// 跨域读取。样例服务只绑定本机，不用于公网和手机直连。

| 负责人 | 独占目录与首个入口 | 第一个可交付结果 |
|---|---|---|
| A 地形与调度 | [地形](terrain/provider.py)、[预演](terrain/planner.py) | 两架无人机、三个任务，单机不重叠，缺资源列出原因 |
| B Blender 与三维播放 | [场景清单](scene/provider.py)、[播放器](scene/player.mjs) | 同一计划在二维和三维位置一致，缺模型仍有二维 |
| C 卫星 GIS 与 UI | [遥感](gis/provider.py)、[关联](gis/layers.mjs) | 方阵点击联动，图层错序不串号，来源和日期可见 |
| D EC 天气 | [预报](weather/provider.py) | 同一时间轴上能区分可用、过期和缺测，能离线回放 |
| 集成负责人可由 A 兼任 | [站点](shared/site.json)、[请求](shared/request.json)、[模拟服务](mock.py)、主工程公共文件 | 冻结 ID 与接口，接入原任务、台账和工单 |
| 测试与路演 | [验收清单](03-集成验收与成本.md) | 两条闭环录屏、异常回放、成本参数与数据出处 |

**阅读顺序**　[01 各组开发任务](01-分工与开发.md) → [02 接口合同](02-接口合同.md) → [03 集成、验收与成本](03-集成验收与成本.md)。

## 代码合并规则

1. 集成负责人先把验证过的 V3.2.1 工作区保存为基线，再将本目录以 teamkit/ 放进同一仓库并提交。确认 git status、git log，不能假设当前 main 已经包含本地修改。各组从同一基线分别建 feat/terrain、feat/scene、feat/gis、feat/weather，测试用 test/integration。不要传运行数据库、账号、临时缓存和企业原始坐标。
2. 只改自己目录。四个 provider 的 build(site) 可直接沿用。建议保留 mock 实现，真实适配器另建文件，由组内 provider 选择。各组把自己的依赖列在自己目录。主服务不安装 Blender、栅格处理环境和 GRIB 解码环境。避免增加与目录同名的全局 Python 包。
3. 公共文件由集成负责人改。各组提合并时附正常样例、异常样例、运行命令、数据来源和回退方式。新增可选字段先让消费方容忍缺失，再合生产端。改字段名、单位、时间含义需要新版本。禁止四个人同时改 server.py 和 app.js。
4. examples/ 是冻结的合同样本。只有集成负责人运行 python -B export_examples.py 更新它，再跑 node check-ui.mjs。后者测试导出的 JSON，不自动读取 Python 新代码。check.py 针对默认 mock 固定回归，真实数据另做测试，不能用真实数据覆盖基准。
5. 每组单测先在自己分支通过，再按 A 的场地、D、C、A 的调度、B 的顺序切换适配器。其他模块继续用同版样例。实际数据与样例混用必须整页标注“混合演示”，不得用于现场作业。
