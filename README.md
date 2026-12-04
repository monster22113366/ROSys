# ROSys · Robot Observation System

面向 STM32H723 四足机器人（dog_test，8DOF 同轴五连杆腿）的离线/本地观测工具集：

| 模块 | 内容 | 入口 |
|---|---|---|
| O01 | 实时数据观测（Codex 负责，ROSys 只读复用其解码器） | dog_test `tools/telemetry` |
| O02 | 静态内存分析：ELF/MAP/芯片容量对账、六视图单文件离线报告 | `rosys memory …` |
| O03 | 运动可视化：MuJoCo 位姿重建、目标/实际对照、回放、V3 合成物理演示 | `rosys motion …` |
| O04 | 动态性能分析：Cortex-M7 DWT C SDK + 主机统计 + Perfetto 导出 | `firmware/rosys_prof`、`rosys profile …` |
| O05 | 统一工作台：工程配置、实验控制（默认 mock）、数据管线、历史、终端、AI/MCP | `rosys workbench …` |

## 快速开始

```sh
.venv/bin/pip install --require-hashes -r requirements.lock && .venv/bin/pip install --no-deps -e .
scripts/node-env npm ci && scripts/node-env npm run build
.venv/bin/python scripts/evidence.py acceptance/regression.json evidence/S06/run   # 全部离线回归
.venv/bin/python -m rosys workbench serve --project configs/dog_test.workbench.json
```

## 状态（2026-12-03）

- 离线联合回归 34/34 通过（`docs/TEST_REPORT.md`，证据在 `evidence/S06/run/`）。
- 开发副本默认仍用 mock。修复 O02 MAP 漏报、O03 新版转子字段、O04 跨缺包调用；O05 的真实后端必须显式开启，尚未做实机验收。见 `docs/OPERATIONS.md` 与 `docs/HARDWARE_ACCEPTANCE_PLAN.md`。
- 所有验证基于 dog_test 只读快照 `snapshots/dog_test_20261203T071335Z/`（见 `SHA256SUMS`）。

## 文档

| 文档 | 内容 |
|---|---|
| `docs/OPERATIONS.md` | 安装、各模块命令、人工审核入口与最小复现 |
| `docs/ARCHITECTURE.md` | 模块边界、数据契约、语义、O05 接口 |
| `docs/ADR.md` | 架构决策记录 |
| `docs/upstream/REFERENCES.md`、`references.json` | 上游源码调研（固定 tag/commit/许可证） |
| `docs/O02_AUDIT_RESULT.md` | A01–A33 复核、修复与测试映射 |
| `docs/TEST_REPORT.md` | 测试结果（通过/失败/跳过/未执行） |
| `docs/CHANGES.md` | 相对原始基线的变更清单 |
| `docs/OPEN_ITEMS.md` | 未完成事项与需要用户决定的问题 |
| `docs/HARDWARE_ACCEPTANCE_PLAN.md` | O01 完成后的硬件验收计划 |
| `docs/S00_INVENTORY.md` | 起始现状清单 |

## 依赖（全部锁定）

Python：`requirements.lock`（pip-compile，带哈希）。pyelftools 0.33、mujoco 3.17.0、numpy 2.5.5、fastapi 0.165.0、uvicorn 0.54.0、mcp 2.3.0、perfetto 0.59.1（测试）。
Node：`package-lock.json`，Node 24.11.1（项目内 fnm）。React 19.1.1、Vite 7.1.7、ECharts 5.6.0、TanStack Table 8.21.3、three 0.187.0、dockview-react 8.9.1（含 overrides）、@xterm/xterm 6.0.0。
许可证：均为 MIT / Apache-2.0 / BSD / Unlicense，详见 `docs/upstream/REFERENCES.md`。离线报告与工作台不访问外网。
