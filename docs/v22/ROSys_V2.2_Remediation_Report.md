# ROSys V2.2 整改报告

## 基线和审核依据

实施目录为 `/home/monster/Projects/ROSys-dot-dev-20261204`，分支 `dot/rosys-repair`。调查开始时实际 HEAD 为 `eff0a1a4d5be7e807a284e8a523cbb0938fd7db3`，工作树干净。该提交已纳入此前未提交的 V2.1 交付源码。旧审核记录中的 `a1c9fed` 留作历史参照。本轮差异以实际 V2.1 提交为基线。

读取了 V2.1 交付、运行手册、G3 追踪、架构文档、G5 独立审核、外部接入评估、测试报告、Findings、整改建议及测试夹具。G5 ZIP 本地副本与云端副本的 SHA-256 均为 `2b7fb774b1d614d26b0cf69b6e3384d2e6697752443a7ad7b02ede08fa732c29`。旧 V2.1 交付 ZIP 校验值为 `d17acecc39bba2d5cc1fbc2ee0e25e101373de06f055dce147121016b283b5f7`。

正式 ROSys、dog_test 和用户原外部 MCU 工程仅供读取。工作树的 `.tools`、`.venv`、`node_modules` 为共享依赖链接，无安装写入。ARM、更新、回滚和故障注入使用独立夹具及临时副本。V2.2 启动数据另存于 `workbench_data/v22`。

基线复现确认了只读预览 403、变量目标为空、旧 RPRF 100→99 误增 4,294,967,295 µs、未观测抢占汇总为零、事务故障留下空目录。G5 归档内历史 SHA 清单还包含七个未打包的 pyc。原外部参考工程两处 CMake 缓存指向其它源码目录。V2.2 标记缓存不匹配，从顶层源码提取 `first_test` 候选，并列出 `first_test.ioc` 中的 STM32F429 声明及出处。读取前后的受检源码哈希一致。放入审核包的源码清单没有复制真实外部工程。

## 整改结果

两项 P1、十项 P2 的根因、文件、整改、实际结果及证据逐项列在 [G5 整改矩阵](ROSys_V2.2_G5_Remediation_Matrix.md)。G5-W01 按批准范围暂缓。V22-N01 记录无效构建缓存，V22-N02 记录解除自定义 ELF/MAP 文件名的固定依赖。

**A01** 保留 Profile，新增构建目录、目标、配置、Preset、工具链和集成文件表达。只读扫描先读取可信 File API，再用缓存及源码提供辅助候选。主动 CMake 配置由用户确认，输出写入工作台专属目录。候选、已识别、过期及用户指定之间有明确依据。多个目标只有用户所选的一项被接入。

**A02** 将已存在的 V1 O01 生成与编码子集及 O04 编译链接探针整理到两个带版本的工具包中。统一 CMake 入口和文件事务负责复制、预览、确认、更新及回滚。O05 保持单页。确认绑定工程身份、代表参数和当前文件差异，计划过期后需重新预览。部署事务跟踪本次写入和创建的目录。故障注入后恢复原完整目录树。

**A04** 将 O03 可信曲线与姿态共用有效性校验，保留缺失和无效的区别，在配置阶段拒绝五连杆适配器无法消费的 ID。O02 区域和全域计算共用 MAP 分类，LMA/VMA 和选集分母保持一致。O04 旧 RPRF 对歧义时间戳保留数据质量诊断，缺少抢占观测时保留未知，并展示有证据的部分。现代独占执行模型仍是唯一工作台 CPU 时间轨道。

采集的自然完成和主动停止使用统一的处理、ZIP 提交与账本路径。提交中断可重试并保留原始数据。索引移除与归属文件删除分别验证。外部文件、内置数据及用户原配置保留。

文件变更明细见审核包中的 `evidence/v22/changed-files.json`。文本差异见同目录 `changes-from-v21.patch`。已构建前端通过旧/新 SHA-256 记录，以减少压缩产物对源码审查的干扰。关键生产路径为 `rosys/workbench/{cmake,profile,projects,deployment,server,pipeline,telemetry,store}.py`、`packages/`、`integration/toolkit/observe.cmake`、O02/O03/O04 的计算与视图以及 `frontend/src/workbench/Projects.tsx`。

## 外部工程及 ARM 证据

HTTP 集成测试覆盖字面目标、变量目标、子目录固件、多目标、CubeMX 风格、可信 File API、只有其它元数据、手工配置及已有工具目录。默认扫描和预览前后比对文件及目录。测试同时验证 O01、O04 和联合计划，拒绝未确认、错误工程范围及过期确认。

使用 GNU ARM 交叉工具链分别验证了内置隔离工程和普通外部板工程。外部工程目标为 `board_sample`，产物为 `application-image.elf` 与 `board-layout.map`。

| O01 | O04 | Text / Data / BSS，B | 实际链接符号 |
| --- | --- | ---: | --- |
| OFF | OFF | 16 / 0 / 4 | 两个观测符号均无 |
| ON | OFF | 190 / 0 / 4 | `telemetry_encode` |
| OFF | ON | 28 / 0 / 8 | `rosys_execution_probe` |
| ON | ON | 204 / 0 / 8 | 两个符号均存在 |

双模块关闭时与未部署工程对比每个 `PT_LOAD` 的 VMA、LMA、内存和文件大小、属性以及实际内容哈希，结果一致。独立复制部署工程后可生成和链接。配置更新重新触发 C/H 生成，重复部署幂等，回滚保护用户文件，模拟部署记录 I/O 故障后目录和哈希均恢复。证据位于 `evidence/v22/external/external-arm.json` 和 `evidence/v22/verification/arm.json`。上述尺寸属于夹具和探针，可用于本轮链接回归。

## 软件、数据和归档回归

最终回归 46 步全部通过，失败和未运行均为 0。逐项记录于 `evidence/v22/regression/summary.json`，涵盖 Python、TypeScript、HTTP、八工作区 Chrome 交互、离线报告、MCP stdio、持久终端、历史数据、构建可复现性和独立统计。浏览器截图见 `evidence/v22/regression/screens/`。O01 保持已归档的 287 字段离线分析覆盖。O02 复跑真实 ELF/MAP 核算。O03 复跑独立数值验证并新增失效样本及 ID 校验。Fault 的 565 条有效 IMU 数据在实时与归档中逐条一致，29 条无效数据在两条曲线上均为空。O04 三个实验的 Perfetto 独立解析核对了 209,236 个互斥切片，Fault 精确复算为 12,000,000 µs 总长，2,951,792 µs 忙碌，9,033,557 µs 空闲，14,651 µs 未知，覆盖率 99.8779%，CPU 利用率 24.5983% 至 24.7204%。完整输出位于 `evidence/v22/verification/perfetto.json`。

审核包排除运行依赖副本、Python 缓存和令牌。历史快照留在工作树，审核包按实际成员生成其内部摘要。完整归档的 CRC、外层 SHA-256、内嵌清单、干净解压、解压后的单测和独立 Mock 启动均用交付 smoke 脚本核对。工作树 `evidence/v22/delivery-smoke.log` 记录对最终 ZIP 的验证结果。ZIP 内含可供本地打开的离线报告及代表性 ARM ELF、MAP、日志和独立夹具。

## 适用边界与交付状态

当前外部 CMake 自动识别依赖可信的构建语义或有限的候选证据。间接定义、过期元数据及多个可用固件目标可能需要人工指定。主动 CMake 配置会执行工程脚本，须使用可信源码和适当的隔离副本。当前只有 CMake 适配器。O03 五连杆 ID 受固定遥测适配器约束，刚体使用自己的映射。旧 RPRF 无法确定的计数器异常会降低统计覆盖。历史无归属 ZIP 保留原文件。

G5-W01 长期 Map 内存增长待独立测量。成熟 O01、完整 O04、SWD/RTT 与 UART 传输、真实 MCU 验收、O03 联合动力学和其它构建适配器仍处于延期范围。当前交付进入用户人工复验与 dot 独立审核。正式分支及用户 MCU 工程没有合并或部署操作。

启动、数据路径和独立复验详见 [验收手册](ROSys_V2.2_Acceptance_Manual.md)及 [架构接口](ARCHITECTURE.md)。
