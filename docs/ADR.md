# 架构决策记录（ADR）

每条：背景 → 决策 → 依据 → 后果。上游证据见 `docs/upstream/REFERENCES.md`（固定 tag/commit）。

## ADR-001 不初始化 Git，用只读基线副本追踪变更
- 背景：ROSys 不是 Git 仓库；任务书要求初始化前征求授权。
- 决策：未执行 `git init`；保存 `snapshots/rosys_baseline_20261203/`（44 个文件 + SHA256SUMS），变更清单据此生成（`docs/CHANGES.md`）。
- 后果：用户授权后可 `git init -b main` 并以基线为首个提交。

## ADR-002 被观测工程一律使用冻结快照
- 背景：Codex 正在修改 dog_test（S00 到 S06 期间其工作树又新增 7 个修改文件）。
- 决策：一次性只读复制 ELF/MAP/源码/captures 到 `snapshots/dog_test_20261203T071335Z/`（只读权限、SHA256SUMS、复制前后 `cmp`）；所有验证用快照。O04 固件集成在 `build/isolated/dog_test_o04`（`git clone --no-hardlinks` 于快照记录的 HEAD）中进行。
- 后果：结论绑定快照指纹；新构建须重新运行验收。

## ADR-003 O02 模型升级到 rosys.memory/2，拒绝 v1
- 决策：新增字段（capacity_status、feasibility、identity、diagnostics、symbol kind/locatable 等）；v1 报告明确报“不兼容，请重新分析”，不做静默迁移。
- 依据：v1 中的 unallocated / 归属语义有已确认缺陷（A10、A06），迁移会把错误口径带入新报告。

## ADR-004 单一契约文件，Python 与 TypeScript 各自解释
- 决策：`rosys/assets/contracts/memory.contract.json` + 两个约 50 行的解释器，代替 JSON Schema + ajv。
- 依据：离线 HTML 的 CSP 禁止 `eval`（ajv 默认生成函数）；手写校验器体积小；用同一组坏输入在两端测试。

## ADR-005 独立 oracle 不复用生产代码
- 决策：`tests/independent.py` 用 binutils（readelf/objdump/nm/size）+ 链接脚本 MEMORY + 逐字节位图；生产用 pyelftools + MAP + 区间运算。
- 依据：A30；pyelftools 的 `section_in_segment` 不处理 LMA（上游调研），所以生产保留自写 LMA 映射，oracle 用 objdump 对照。

## ADR-006 O03 使用固件运动学 + 生成的简化 MJCF，不使用 Go2/第三方模型
- 背景：机器人是 8DOF 同轴双电机对称五连杆；本机只有 Go2/X30/DR02 模型。
- 决策：从 `app_legs.c`、`leg_kin.c`、`dog_params.m` 生成标注为“非 CAD”的 MJCF；V1 用 `qpos + mj_forward`，闭链在运动学模式下解析闭合（MuJoCo `connect` 约束是软约束，`mj_forward` 不会闭合，见上游调研）。三方 FK 对照：固件 C（ctypes 编译快照源码）、Python 推导、MuJoCo 站点。
- 后果：几何以实测杆长为准；质量全部为估算，只用于 V3 演示。

## ADR-007 O03 V3 只交付合成演示与可辨识性评估
- 依据：历史 capture 全部 `zeroed=0`（关节角不可用），力矩只有命令值，力矩比未验证，质量为估算，根状态未测。`assess()` 逐项列出缺失条件，拒绝称之为复现。

## ADR-008 三维用 three.js 直接渲染，不用 meshcat
- 依据：meshcat 需要 ZMQ/tornado 服务进程并固定旧版 three，不适合单文件离线报告；只借用其“路径树 + set_transform”思想。位姿由 Python MuJoCo 计算，前端只摆放网格。

## ADR-009 曲线只做显示降采样
- 决策：原始信号全分辨率写入 motion.json；ECharts `sampling:'lttb'`（已在 5.6.0 源码中确认）只作用于绘制。位姿帧超过上限时均匀抽取并显式标记 `thinned`。来源：PlotJuggler“原始不可变、显示侧降采样”原则。

## ADR-010 O04：静态区间 ID + 8 字节记录 + 全局 LIFO 栈
- 依据：Cortex-M 异常嵌套严格 LIFO，单栈即可跨中断配对；记录 IPSR 以区分上下文；Tracy 的静态源位置 ID、SystemView 的溢出计数包思想；不采用其桌面堆分配队列。
- 默认关闭时零代码（实测 `.isr_vector+.text+.rodata` 字节哈希与基线一致）。

## ADR-011 O04 导出 Chrome JSON（X/i/C/M），用 Perfetto trace_processor 验证
- 依据：Perfetto JSON 导入器的相位支持与“未匹配 E 静默丢弃”行为（上游调研）→ 只导出完整 X 事件，不完整调用作为 instant。验收断言 trace_processor 的 error/data_loss 统计为 0 且切片数等于完整调用数。trace_processor 二进制 v59.1 按官方启动脚本中的 SHA-256 校验后放在 `.tools/perfetto/`。

## ADR-012 O05：FastAPI + dockview + xterm.js，后端拥有 PTY
- 依据：dockview `toJSON/fromJSON` 与非法布局抛错（回退默认）；xterm attach 协议是裸字节流 → 另加 resize 控制帧；VS Code/Theia：后端拥有进程、关闭即杀、断线宽限期。
- 依赖固定：dockview-react 8.9.1，并通过 npm `overrides` 将传递依赖 dockview/dockview-core 固定到 8.9.1（8.10/8.11 发布未满两周）。

## ADR-013 硬件动作三重门 + 一次性确认；AI 只能提议
- 决策：配置 `hardware.enabled`、启动参数 `--allow-hardware`、每个动作单独的一次性确认令牌；AI 令牌只能只读查询与提议，人工在 UI 批准后执行。本交付的真实后端 `RealBackend` 对所有动作拒绝。

## ADR-014 O05 复用 O01 解码器而不重写
- 决策：按 profile 配置的路径以私有模块名加载 `tools/telemetry/protocol.py`。mock 数据源用 ROSys 自己的编码器生成 V1 帧，并在测试中用 O01 解码器验证零错误。
- 后果：O01 协议升级时 ROSys 自动跟随；ROSys 不硬编码帧格式（mock 编码器除外，且有对照测试）。
