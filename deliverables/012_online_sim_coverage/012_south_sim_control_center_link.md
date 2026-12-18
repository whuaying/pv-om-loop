# 012 南区仿真接入总控工作台

日期 2026-12-18

## 当前完成

- 新增 `/sim/online-kubuqi-south` 运行入口。它从 008 南区工作台原文件动态插入同源消息桥，原 008 文件未被修改。
- 在线场景从 `/sim/assets/kubush-pv-01-stageC.glb` 加载最新 Blender 履带式车模，移除旧四轮程序车模型并替换在各移动机巢视角中的车体。GLB 自带滑动舱盖动画按仿真部署/收车进度驱动，异常案例切换后仍保持该车模。
- 仿真 iframe 每 200 ms 检查状态，并在状态变化或至少每秒一次时向父工作台发送快照。消息包含仿真秒、回放场景、播放状态、车辆位置与状态、在飞无人机和任务进度。所有数据显式标记 `simulation_only`。
- 父页验证 `origin`、`source`、消息结构和 `sceneId=008` 后更新状态。共享仿真小时钟、车辆和飞行任务与画面来自同一个回放时钟。
- 新增 `/sim/online-south-control`，作为无需前端构建工具的本地总控验收页面。左侧显示南区鸟瞰、三维和相机工作台，右侧显示仿真时钟、车机状态、任务进度和机巢相机数量。
- Chrome 本地浏览器闭环已实测，启用软件 WebGL 后三维引擎和履带 GLB 就绪。模型包含 446 个网格和 2 路舱盖动画。切换道路封闭案例后 V01、V02 仍加载 `KUBUSH-PV-01_stageC`。点击 V02 起降台相机可看到履带底盘、滑动舱盖和同步机载无人机。首飞回放总控时钟同步到 `03:00`，在飞数为 1，浏览器未报告失败资源请求。详见 `south_sim_tracked_dock_camera_detail.png` 和 `south_sim_control_center_tracked_dock_smoke.png`。
- `web/src/views/gis/index.vue` 增加南区仿真标签，指向在线入口并显示回传摘要。007 北区稳定入口和南区 008 离线入口仍保留。

## 本地运行

在项目根目录启动主站后访问：

```text
http://127.0.0.1:8000/sim/online-south-control
```

GIS 源码入口为 `http://127.0.0.1:8000/inspection/gis?view=south`。前端源码已更新，当前机器没有 `web/node_modules`，本次没有安装 Vite 或其他依赖，也没有重建 `web/dist`。因此既有主站生产构建需在已有前端构建环境执行构建后，GIS 标签才会出现。独立总控 URL 由后端直接提供，可先用于本机链路验收。

## 验证

- `node web/scripts/run-tests.mjs`：54 项通过。
- `backend` 目录运行 `python -m unittest test_sim_entry`：10 项通过，涵盖在线页面、GLB 静态资源及稳定场景入口。
- `python -m py_compile backend/server.py`：通过。
- Chrome 同源嵌套工作台实测收到回传数据，软件 WebGL 初始化成功。
- 南区仿真消息只接受本地同源 iframe 发出的数据。该接口只传观测状态，不写入任务或设备控制 API。

## 范围与限制

- 无真实 UAV、移动机巢、相机或硬件 SDK 连接。
- 无人机 RGB/热成像、车顶前视和起降台视图都来自南区现有仿真页面。
- 最新履带模型应用在 012 在线入口。原 008 离线回放页面保持原样。
- 本轮让 GIS 源码支持接入，并提供不依赖前端重建的独立总控验收页。要让新增 GIS 标签进入主站静态前端，还需在具备已锁定前端依赖的构建环境生成并验证 `web/dist`。
- 未更改 main、007–011 仿真回放文件或 008 原始南区 HTML。
