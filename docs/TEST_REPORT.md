# 测试报告（S02–S06）

最终联合回归：`acceptance/regression.json` → `evidence/S06/run/summary.json`，完成于 2026-12-03T11:06:34Z，**34 步：34 通过、0 失败、0 未执行**。每步日志含命令、退出码、耗时：`evidence/S06/run/<id>.log`。

## 结果分类

| 分类 | 项目 |
|---|---|
| **通过** | 见下表全部条目 |
| **失败** | 无（过程中发现并修复的问题见“过程中发现的缺陷”） |
| **跳过** | 无。Python 单元测试 0 skip（原基线 1 skip 已消除） |
| **未执行** | 全部真实硬件项目（`docs/HARDWARE_ACCEPTANCE_PLAN.md` H01–H13）；Windows/macOS 平台；Firefox/Safari 浏览器；拖拽分屏的鼠标交互自动化（布局通过 API 保存/恢复已测，拖拽本身由 dockview 提供，未自动化测试） |

## 通过项明细

| 模块 | 测试 | 规模 | 输入指纹 / 证据 |
|---|---|---|---|
| 环境 | Node 24.11.1、`npm ci`、两次构建 4 个模板哈希一致 | 7 步 | `package-lock.json`；`build-hash-1/2.log` |
| O02 | `tests.test_memory` | 42 项 OK | 真实 ARM 夹具（as/ld 现编）+ 恶意符号名 |
| O02 | TS 单元（与 Python golden 对照） | `npm test` 7 项（含 O03 时间轴 3 项） | `tests/golden/*.json` |
| O02 | 真实快照：生产 API vs 独立 oracle | 0 差异 | ELF `9d1898cd…857d`、MAP `88bc31dd…dd77` |
| O02 | Chrome file:// 离线：快照报告 / 恶意输入夹具 | 17 + 17 步 | 零额外请求、零异常、零 CSP 违规 |
| O03 | `tests.test_motion` | 11 项 OK | 含 1 小时 50 Hz 实时源内存有界、回放确定性、live≡replay |
| O03 | `motion verify` | FK 2000 组：固件 C vs Python 最大差 5.8e-8 m；MuJoCo vs Python 1.7e-16 m；闭链 2.8e-16 m | `evidence/S06/o03_verify.json` |
| O03 | Chrome：合成 / 真实 capture | 13 + 11 步 + 截图 | `evidence/S06/o03_syn.png`、`o03_real.png` |
| O03 | V3 演示 | 确定性（qpos 哈希一致），闭链软约束违反 < 1 mm，可辨识性判定“不足” | `evidence/S06/o03_sim/` |
| O04 | SDK 宿主测试 | 8 项 + 关闭态反汇编逐行一致、无 SDK 符号 | `tests/prof/run.sh` |
| O04 | `tests.test_profiler` | 10 项 OK | 真实 SDK 产生的场景流（含回绕、抢占、溢出 35 条） |
| O04 | Perfetto trace_processor v59.1 | error/data_loss = 0；切片 1984 = 完整调用 1984 | `o04-perfetto.log` |
| O04 | Chrome 报告 | 10 步 + 截图 | `evidence/S06/o04.png` |
| O04 | 隔离交叉编译（arm-none-eabi-gcc 13.2.1） | base / 关闭 / 开启：text 77248 / 77248 / 79756 B，bss 27312 / 27312 / 32864 B；关闭态代码字节哈希与 base 相同 | `evidence/S04/cross_build.txt`；O02 diff `evidence/S04/mem_*` |
| O05 | `tests.test_workbench` | 18 项 OK | mock 全流程、确认令牌、互斥、取消、超时、失败注入、真实后端拒绝、慢 UI、断线、ZIP 往返/zip-slip/篡改、终端生命周期与 cwd 限制、权限与角色、AI 提议需人工、MCP 工具集 |
| O05 | `workbench serve --host 0.0.0.0` 被拒绝 | 退出码 2 | |
| O05 | Chrome 端到端（真实 uvicorn + mock） | 15 步 + 截图 | `evidence/S06/o05.png` |
| 跨模块 | `tests.test_contracts` | 4 项 OK | O05 profile → O02 等价；4 份历史 capture → O03；O04 时钟同步；Store 识别 O04 报告 |
| 隔离 | 快照完整性 + dog_test 无 ROSys 输出 | `sha256sum -c` 通过 | `isolation-dog-test-untouched.log` |

## 过程中发现并修复的缺陷（均有回归测试）

1. 报告 HTML 转义失效（`<` 被写成 `<`），由 `test_report_escaping` 发现。
2. `--out` 为符号链接时写到链接目标（A20）。
3. `--gc-sections` 丢弃了恶意符号夹具，导致 XSS 测试从未真正执行；`KEEP` 后测试才生效。
4. 测试 oracle 的 nm 解析器遇到含空格的符号名时崩溃。
5. O03：未零位时把固件零初始化的 `p_ref` 当作目标绘制在髋部，已改为不显示。
6. O04：溢出后配对栈未重置导致后续深度错误，已改为清栈并标注不完整。
7. O05：测试脚本退出码被 trap 覆盖（143），已修复。

## 已知限制

- MuJoCo 模型为简化模型（非 CAD），质量与惯量为估算。
- O05 实时曲线为简单滚动视图（每信号 3000 点），不是 PlotJuggler 级别的工具。
- `os.rename` 发布报告目录存在“检查后空目录出现”的理论竞态（见 `docs/O02_AUDIT_RESULT.md`）。
- 工作台在 Chrome 中测试；未测试其他浏览器。
