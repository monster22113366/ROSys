# ROSys · Robot Observation System 2.0

ROSys 提供用于嵌入式工程的离线观测工作台。可运行的 Demo 包含 Normal、Stress、Fault 三组实验、一套非四足刚体配置，以及用于验证工具接入的隔离 ARM C/C++ 工程。

```bash
bash scripts/start-v2
```

在本机打开命令打印的工作台地址。默认端口 8769，首次启动生成 Demo。也可使用 `ROSYS_V2_PORT=8779 bash scripts/start-v2 --new` 初始化新的验收实例。启动、依赖和重建命令见 [QUICKSTART](docs/v2/QUICKSTART.md)。

| 模块 | 数据与工作区 |
|---|---|
| O01 实时遥测 | V1 原始记录、按时间戳重放、实时与历史信号、报告、ZIP |
| O02 静态内存 | ARM ELF/MAP 借助芯片与 LD 说明，圆环、地址布局、模块与符号、构建对比 |
| O03 空间可视化 | Three.js 场景、MuJoCo 姿态重建、实时与回放、模型配置 |
| O04 动态性能 | 单核互斥执行、CPU 利用率、函数性能、动态内存、实时性与对比 |
| O05 工程工作台 | 多工程、扫描、计划审批、代码生成与 ARM 链接、历史、终端、MCP |

CLI 保持 `rosys memory`、`rosys motion`、`rosys profile` 和 `rosys workbench`。历史操作说明存放于 `docs/OPERATIONS.md`，本轮以 v2 文档为准。

- [人工验收手册](docs/v2/UI_ACCEPTANCE.md)
- [架构和数据契约](docs/v2/ARCHITECTURE_AND_CONTRACTS.md)
- [Demo 数据与预期值](docs/v2/DEMO_DATA_GUIDE.md)
- [工程部署和回滚](docs/v2/DEPLOYMENT_AND_ROLLBACK.md)
- [缺陷关闭记录](docs/v2/DEFECT_CLOSURE.md)
- [离线回归报告](docs/v2/REGRESSION_REPORT.md)
- [最终验收状态](docs/v2/FINAL_ACCEPTANCE.md)

Demo 使用 Synthetic 与 Static Analysis 数据。G3 由用户完成。真实 MCU 采集、传输、实机开销及正式发布处于后续授权范围。

## ROSys V2.1

启动离线工作台使用 `bash scripts/start-v21`，默认端口 8771。V2.1 独立验收、架构和整改追踪见 [docs/v21/ACCEPTANCE.md](docs/v21/ACCEPTANCE.md)、[docs/v21/ARCHITECTURE.md](docs/v21/ARCHITECTURE.md) 和 [docs/v21/G3_MATRIX.md](docs/v21/G3_MATRIX.md)。

## ROSys V2.2

使用 `bash scripts/start-v22 --new` 启动独立 Mock 工作台，默认地址为 `http://127.0.0.1:8772/`。首次打开使用终端打印的本地启动链接。通用 CMake 工程接入、复验与证据路径见 [V2.2 验收手册](docs/v22/ROSys_V2.2_Acceptance_Manual.md)、[架构与接口](docs/v22/ARCHITECTURE.md)及 [G5 整改矩阵](docs/v22/ROSys_V2.2_G5_Remediation_Matrix.md)。

## ROSys V2.3

`bash scripts/start-v23 --new` 启动独立 Mock 工作台，默认地址为 `http://127.0.0.1:8773/`。使用本机终端打印的完整链接首次登录。工具包版本迁移、CMake 构建与 G6 剩余问题的复验方法见 [V2.3 验收手册](docs/v23/ROSys_V2.3_Acceptance_Manual.md)。
