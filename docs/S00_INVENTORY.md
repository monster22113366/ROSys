# S00 现状清单与实施计划

日期：2026-12-03。只读摸底的结论。命令日志位于 `evidence/S00/`。

## 1. 工作区与并发边界

| 项 | 实际状态 | 处理 |
|---|---|---|
| ROSys Git | **不是 Git 仓库**（`git status` → fatal: not a git repository） | 任务书要求初始化前须授权，因此本轮**未执行 `git init`**，也未提交。改为保存只读基线副本 `snapshots/rosys_baseline_20261203/` 及 `snapshots/rosys_baseline_20261203.SHA256SUMS`（44 个文件），变更清单与它对比生成。 |
| dog_test 工作树 | HEAD `c9a21b4`，有 Codex 未提交修改（UART7 DMA、telemetry firmware 等 8 个修改文件、10 个未跟踪路径） | 不写、不构建、不运行其中脚本。只复制一次只读快照。 |
| 快照 | `snapshots/dog_test_20261203T071335Z/`（只读，195 个文件，`SHA256SUMS`）。ELF `9d1898cd…857d`，MAP `88bc31dd…dd77`（复制前后用 `cmp` 确认没有变化）。包含 USER_FILE、tools、tests、captures、Core、cmake、链接脚本、`GIT_HEAD.txt`/`GIT_STATUS.txt`/`GIT_DIFF.patch` | 所有 O02/O03/O04 验证都使用这个快照 |
| 机器人参数 | `dog_matlabsim/params/dog_params.m` 复制到 `snapshots/dog_matlabsim_params/`（带 SHA256） | O03 简化模型的几何及质量来源；其中估算值保留【估算】标注 |
| 硬件 | 本轮没有调用 OpenOCD，没有连接、烧录或复位 MCU | 硬件动作只做 mock |

## 2. 工具链（实测）

| 工具 | 版本 | 备注 |
|---|---|---|
| Python | 3.12.3（`.venv`） | 基线 venv 只有 pip；已执行 `pip install -e .` 安装 pyelftools 0.33 |
| Node | 系统 18.19.1；项目内 fnm 1.38.1 → **Node 24.11.1** | `scripts/node-env` 已引导 `.tools/`，项目内运行 |
| npm 锁 | 原先缺少 `package-lock.json`，`npm install` 后已生成 | A29 |
| Chrome | `/usr/bin/google-chrome` | 用于 file:// 离线验收 |
| ARM GCC | arm-none-eabi-gcc 13.2.1（含 binutils） | 夹具、四工具 oracle、O04 隔离交叉编译 |
| cmake/ninja | 系统已有 | O04 隔离构建 |
| 网络 | 通过本机代理可以访问 PyPI、npm 和 GitHub（npm 较慢） | 依赖可以安装并锁定 |

## 3. 现有 ROSys（O02）基线测试结果

| 检查 | 结果 | 证据 |
|---|---|---|
| `python -m unittest discover -v` | 13 项：12 通过，**1 跳过**（`test_offline_report_files`，缺少模板） | `evidence/S00/unittest_baseline.log` |
| `npm install` / `tsc --noEmit` | 退出码 0 / 0 | `npm_install.log`、`tsc_baseline.log` |
| `npm run build`（tsc+vite+embed） | 退出码 0，生成 `rosys/assets/report.html` 680887 B | `build_baseline.log` |
| 用快照运行生产 `memory analyze --out` | 退出码 0，生成四个文件；保留 99 行 MAP 未解释文本 | `/tmp/rosys_s00_out` |
| `tests/browser.mjs`（真实 Chrome） | **失败**：`document.body` 为 null（导航完成前就执行了 evaluate，属于 A32 测试工具缺陷）；单独用 `--dump-dom` 检查，页面能够正常渲染 | `browser_baseline.log` |
| A22 | `main.tsx` 当前使用 `select('地址布局')`，已与 Tab 一致，tsc 通过。按“已修复项只做验证”处理，S02 中用浏览器实测跳转 | 源码第 21 行 |

当前快照的统计值（与历史基准不同，因为是新构建）：FLASH Section 并集 77360 B，含 PT_LOAD 占用 77368 B；DTCM 并集 27424 B，预留 1536 B。

## 4. O01 数据契约（来自快照源码，不是推测）

- 线格式 V1：`A5 5A`、ver u8、gid u8、len u16、seq u32、ts_us u64、payload、CRC-16/CCITT-FALSE（`crc_hqx` 初值 0xFFFF，覆盖 ver..payload）。固定开销 20 B，载荷 ≤1024 B（`tools/telemetry/protocol.py`、`USER_FILE/App/telemetry_wire.h`）。
- `schema.json`：`version=1`。`fingerprint` = 去掉 fingerprint 字段后 canonical JSON 的 SHA-256。组和字段按轴展开为 `name.axis…` 列。`producer_order=single_fifo`。
- 解码器：`protocol.SchemaDecoder(schema).feed(bytes, final)`；会话规则：`session.Session(schema, meta)`。ROSys **复用 O01 自带的解码器**（从 profile 指定的路径加载），不重写协议。
- 实验目录：`raw.bin`、`schema.json`、`metadata.json`、`openocd.log`、`summary.md`、`data/<group>.csv`，以及同名 `.zip`。
- 4 份历史 capture（均为 static_*）：**`legs.zeroed=0`、`mode=0`、`q≡0`**。固件只在 `zeroed` 后调用 `update_feedback`，所以这些 q 和 p **不是实测值**。可用的实测量是 IMU roll/pitch、陀螺、加计和 motor_shs 原始转子位置/速度。capture 的 ELF SHA（`a9c8c0d0…`）与当前快照 ELF 不同。

## 5. 机器人模型事实（O03）

- 8 DOF：每条腿 2 台同轴髋电机，组成对称五连杆。`leg_kin.c`：γ=(qh+qk)/2，ψ=(qk−qh)/2，l=l1·cosψ+√(l2²−l1²sin²ψ)，x=l·sinγ，z=l·cosγ。腿系 +x 向前、+z 向下，角度从 +z 转向 +x 为正。
- l1=0.210 m，l2=0.250 m（实测）。髋位置 ±0.200 m（待实物确认）和 ±0.142 m（实测）。减速比 8。折叠零位 (−0.96761, 2.17241) rad。
- 腿序 LF、RF、LB、RB；关节序 hip、knee。motor 轴序 `LF_knee, LF_hip, …`（与 legs 不同，注意不要混淆）。左右为机械镜像，固件已把四条腿统一到相同腿系（x_sign 均为 +1）。
- IMU：roll 左侧抬起为正，pitch 机头向下为正。yaw 和机身位置**未测**。
- 只有 Go2/X30/DR02 第三方模型，**不适用**（禁止套用 12DOF）。ROSys 将生成带明确标注的简化 MJCF。

## 6. O04 相关事实

- `bsp_dwt_init()` 已能检查 TRCENA、NOCYCCNT、LSR/LAR 锁和停滞，并且**不清零 CYCCNT**。O04 SDK 复用这一检查结果，不再重置计数器。
- `app_ctrl_tick`（TIM6，500 Hz）已经按任务计时；`telemetry_clock_tick` 把 CYCCNT 扩展为 64 位。clock_hz=100 MHz，回绕周期约 42.9 s。
- 宿主测试方式：`tests/dwt/run.sh` 使用 cc 和 stub 头文件（O04 宿主测试沿用这种方式）。

## 7. 实施计划（S01–S07）

| 阶段 | 关键产出 | 验证 |
|---|---|---|
| S01 | `docs/upstream/REFERENCES.md`（后台代理逐仓库固定 tag/commit/license 并读取源码）；`docs/ARCHITECTURE.md`；ADR；Python/Node 依赖选型与锁定 | 引用均可追溯，BLOCKED 项如实记录 |
| S02 | 按 A01–A33 修复 O02；独立 oracle；固定快照真实对照；Chrome 离线实测 | unittest、verify_real、browser，全部用快照 |
| S03 | `rosys.motion`：capture 适配器、时间对齐/陈旧标记、简化 MJCF、mj_forward 姿态、FK 对照、回放；V3 用 mj_step 做合成单腿演示和可辨识性评估 | 已知姿态、单关节方向、FK、缺帧、回放确定性等测试；生成验证图 |
| S04 | `firmware/rosys_prof` C SDK；`rosys.profiler` 解析、统计、Perfetto 导出；Trace 视图；在 git clone 的隔离副本中交叉编译 | 宿主 cc 测试（回绕/嵌套/抢占/溢出/关闭）；arm-none-eabi 构建；O02 测量体积增量 |
| S05 | `rosys.workbench`：profile v1 + 迁移、实验状态机（mock）、数据管线、REST/WS、PTY 终端、AI 查询与受控动作；前端 dockview 工作台 | mock 全链路及权限、取消、超时、断线、慢 UI 测试 |
| S06 | 联合回归脚本 `scripts/regress.sh` | 所有模块入口、跨模块契约 |
| S07 | 交付文档、依赖锁、测试日志、变更清单、硬件验收计划 | — |

## 8. 待用户决定的事项

1. **ROSys 尚未初始化 Git**。是否授权执行 `git init -b main`（不会自动提交）？在授权前，变更清单以基线副本的 SHA256 对比方式提供。
