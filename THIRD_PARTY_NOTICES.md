# 第三方组件与许可声明

本仓库原创代码与文档按根目录 `LICENSE`（MIT）发布。下列第三方组件随仓库源码、构建产物或离线 HTML 一并分发，其许可归各自作者所有。

## 前端主站（`web/`，经 npm 安装，运行时打包进 `web/dist`）

| 组件 | 版本 | 许可 |
|---|---|---|
| Vue 3 / Vue Router / Pinia | 3.5.26 / 4.6.4 / 3.0.4 | MIT |
| Element Plus / @element-plus/icons-vue | 2.13.1 / 2.3.2 | MIT |
| ECharts | 5.6.0 | Apache-2.0 |
| js-cookie | 3.0.5 | MIT |
| nprogress / @vueuse/core | 0.2.0 / 14.1.0 | MIT |
| sortablejs | ^1.15.6 | MIT |
| Vite / @vitejs/plugin-vue / sass-embedded | 6.4.1 / 5.2.4 / 1.97.2 | MIT |
| unplugin-auto-import / unplugin-vue-setup-extend-plus / vite-plugin-svg-icons | 0.18.6 / 1.0.1 / 2.0.1 | MIT |

完整依赖树与版本以 `web/package-lock.json` 为准。

## 仿真包与离线三维工作台（`pv_inspection_sim/`、`deliverables/`）

| 组件 | 版本 | 许可 | 用途 |
|---|---|---|---|
| Three.js | 0.170.0 | MIT | 内联打包于 `pv_inspection_sim/airground/vendor/three_bundle.min.js` 及两份离线工作台 HTML |
| esbuild | — | MIT | 构建期打包 Three.js（输出物随仓库分发） |
| numpy / scipy / rasterio / shapely / pyproj | 见 `pv_inspection_sim/requirements.txt` | BSD-3-Clause 系 | 栅格、几何与数值计算 |
| Pillow | 12.2.0 | HPND | 图像读写 |
| opencv-python | 5.0.0.93 | Apache-2.0 | 图像分割（`environment/real_site.py`） |
| playwright-core | 1.56.1 | Apache-2.0 | 仅浏览器自动化审计（`audit/browser`），不进入运行时产物 |
| keyring | CI/EXE 构建时安装 | MIT | Windows TokenDance Key 存入 Windows Credential Manager；服务端无系统 keyring 时须以 Fernet 加密存储 |
| cryptography | 可选服务器依赖 | Apache-2.0 / BSD-3-Clause | 仅用于配置 `PVOM_TOKENDANCE_ENCRYPTION_KEY` 时加密服务端 API Key；未配置安全存储时拒绝保存 |

## 仅用于离线生成（不随仓库运行）

| 工具 | 版本 | 许可 | 说明 |
|---|---|---|---|
| Blender | 5.3.1 | GPLv3 | 仅作为离线建模/渲染引擎，输出的 PNG/GLB 资产不继承 GPL；仓库不含 Blender 可执行文件 |

## 第三方数据服务署名（V4.8 可选接入）

- **Open-Meteo / ECMWF IFS / CAMS**：ECMWF 开放数据与 CAMS 大气监测数据经 Open-Meteo 转发，许可 CC BY 4.0；界面与接口返回中保留来源与归属说明。Open-Meteo 免费公共 API 面向非商业用途、有频率限制，商业部署应订阅或改用持证服务商。
- **和风天气 / 天地图 / 高德天气**：仅在部署方配置各自 API Key 后按需调用，使用须遵守各服务商许可与署名要求；未配置 Key 时仅使用仓库内置离线样例（非实时），不发起网络请求。
- **Copernicus Data Space / Sentinel-2**：CDSE 为可选遥感通道；Sentinel-2 L2A 数据由 ESA Copernicus 提供，开放访问条款下使用，派生地图/影像应保留 Copernicus/ESA 署名。OAuth 与 S3 凭据不进入仓库、接口响应或日志；配额、限速与商业使用边界以 CDSE 当时条款为准。
- **生态环境部碳足迹因子、内蒙古电力代理购电价格表**：仅作为官方资料来源登记与人工复核对象，版权归原发布机构；资料表记录来源 URL、生效期、页面/文件哈希与复核状态，不改变原文件权属。

第三方数据来源与署名见 [DATA_SOURCES.md](DATA_SOURCES.md)。

## 可选外部光伏评估数据

以下数据不随仓库、生产前端或 Windows EXE 分发。用户如有权使用，可按 [DATA_SOURCES.md](DATA_SOURCES.md) 的本地导入流程登记原始文件和哈希；归一化文件仅保存在被 Git 忽略的本地目录。

- RaptorMaps InfraredSolarModules：仓库声明 MIT；数据 ZIP 的图像与标签仍需按作者说明和引用使用。
- DeepSolarEye：项目页声明 CC BY-NC-SA 2.0，仅用于已获授权的非商业研究和相同方式共享成果。
- TECNALIA FDD：Zenodo `10.5281/zenodo.18306410` 元数据显示 CC BY 4.0，使用时保留作者、DOI 和数据集来源。
- 留尼汪屋顶遮挡数据：Zenodo `10.5281/zenodo.7157425` 元数据显示 CC BY 4.0，使用时保留作者、DOI 和数据集来源。
- ELPV：REUSE 元数据将图片/标签标为 CC BY-NC-SA 4.0，代码标为 Apache-2.0；图片与标签只允许按其非商业、相同方式共享条件使用。
- DM-PV：当前 GitHub 仓库没有 SPDX license metadata；在作者明确授权前，系统拒绝自动下载和评估，Git-LFS 指针文件也不会被当作图片。
