# ROSys 2.0 离线候选版

环境为 Linux x86-64、Python 3.12、CMake、GNU ARM Embedded（含 C/C++ 编译器和 binutils）、宿主 cc。浏览器需要 WebGL 以显示 O03。工作台前端已预构建，启动时无需 Node。交付 ZIP 内含当前平台的锁定 Python wheels。开发副本也可从原有只读依赖环境复制包到独立的 `.venv-v2`。

在解压后的 `ROSys_V2_Offline_Delivery` 或开发副本根目录运行以下命令。

```bash
bash scripts/start-v2
```

打开终端打印的本机地址（默认端口 8769），保留 #token 片段。打开后浏览器将令牌存入当前标签页的 sessionStorage。启动输出中的 AI 令牌专用于本机 MCP。不要把启动令牌纳入反馈附件。

首次启动生成并注册 `ROSys_Demo` 和 `ROSys_Integration_Test`。已有 Demo 数据保留在 `workbench_data/v2`。使用以下命令开一组新实验空间，旧记录保留：

```bash
ROSYS_V2_PORT=8779 bash scripts/start-v2 --new
```

`ROSYS_V2_PROJECTS` 指定注册目录，`ROSYS_V2_PORT` 更改端口，`ROSYS_V2_WHEELHOUSE` 指定匹配 requirements.lock 的离线 wheel 目录，`ROSYS_V2_PYTHON` 可指定已有的隔离 Python。首次运行需要 ARM 工具链，生成结果保留在 Demo 目录。手动只生成数据时运行以下命令。

```bash
bash scripts/setup-v2
.venv-v2/bin/python -m rosys.workbench.demo workbench_data/v2
.venv-v2/bin/python -m independent_tests.verify_v2 workbench_data/v2/ROSys_Demo
```

前端源码回归另需 Node 24.11.1、npm 和已缓存的 npm tarball。若交付目录内存在 `vendor/npm-cache`，用其恢复依赖。也可通过 `ROSYS_V2_NODE_BIN` 指定 Node 24.11.1 安装的 bin 目录。

```bash
ROSYS_V2_OFFLINE=1 ROSYS_V2_NPM_CACHE="$PWD/vendor/npm-cache" scripts/node-env npm ci --offline --no-audit --no-fund
bash scripts/regression-v2
```

Chromium 默认命令为 `google-chrome`，可用 `CHROME_BIN` 覆盖。测试需要本机回环端口。完整步骤、预期画面和数字见 [UI_ACCEPTANCE.md](UI_ACCEPTANCE.md)。
