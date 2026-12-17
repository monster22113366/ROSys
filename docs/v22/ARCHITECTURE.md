# ROSys V2.2 架构与接入接口

## 工程 Profile 与 CMake

工作台继续使用 `rosys.project/1`，`build` 包含 `directory`、`target`、`configuration`、`preset`、`toolchain` 和 `integration`。各字段可为空。链接脚本、ELF、MAP 和编译数据库保留在 `firmware`。外部工程的注册和配置保存在工作台辖区内，工程目录仍为原路径。

`rosys/workbench/cmake.py` 分别读取用户配置和构建证据。用户指定的目标优先，在可用元数据中检查类型和集成文件。现有 File API 提供 target 类型、配置、定义回溯、所属目录、源码、产物路径和部分链接参数。读取时比较源码根、构建根和 CMake 输入的修改时间。缓存来源不匹配时跳过，过期结果保留诊断。CMakeCache、Preset、Ninja、Makefile、编译数据库和现有产物提供辅助证据。顶层可直接读出的目标名和有限的项目名变量只提供候选。独立的 ELF 文件名不参与目标命名。芯片来自 IOC 等有出处的声明，实际芯片身份仍需现场确认。[CMake File API](https://cmake.org/cmake/help/latest/manual/cmake-file-api.7.html)

已有可信元数据中唯一具有固件证据的目标可自动推荐。多个固件目标、普通主机程序、未知目标和不明确的接入位置交由用户选择。子目录目标优先集成到拥有该目标的 CMake 目录。用户可明确指定 `target` 和工程内的 `integration` 文件。此点需在目标建立后执行，构建适配器会检查目标是否存在。

| API | 行为 |
|---|---|
| `POST /api/v1/project/register` | 登记受本地访问约束的外部路径，返回注册 ID |
| `GET /api/v1/project/scan`、`/project/scan-directory` | 只读列出识别证据、候选、诊断和产物 |
| `POST /api/v1/projects/{id}`，`operation=edit` | 修改注册工程的设置 |
| `POST /api/v1/project/configure`，`confirmed=true` | 在工作台专属目录新建构建树并生成 File API。工程脚本以本地用户身份执行 |
| `GET /api/v1/deployment/preview?modules=o01,o04` | 用已登记工程生成计划，返回文件 diff、版本、冲突和计划 ID |
| `POST /api/v1/deployment/apply` | 仅接收当前工程已预览的 `plan_id`、对应 `modules` 和 `confirmed=true` |
| `POST /api/v1/deployment/verify`、`/deployment/rollback` | 经确认执行本地构建和回滚。MCP 只读令牌无法执行 |

主动识别的构建目录需在 O05 采用并保存。注册、扫描和预览都可独立运行。只有主动识别、实际部署和验证需要执行项目脚本或写入构建产物。

## 工具包、部署与构建

`packages/o01/package.json` 和 `packages/o04/package.json` 使用 `rosys.observation-package/1`。描述记录 `id`、`version`、`dependencies`、`config`、`entry`、`switch`、`capability` 和待复制文件 `files`。当前共用的依赖是 CMake 集成文件 `integration/toolkit/observe.cmake`。模块各有 JSON、生成器和编译开关。O01 包保留 V1 System Schema、编码和离线工具所用代码，工程负责调用。O04 包提供编译链接探针。后续成熟实现可在各包目录补充源文件、配置、生成器和独立 CLI，再更新部署描述及编译适配。SWD/RTT 传输属于共享基础设施，归档可共享时钟关联和会话标识。

部署形成 `tools/rosys/` 下的实体副本，并在所属 CMake 文件末尾追加小型集成片段。片段将选定 target 传给 `observe.cmake`，include 路径相对于拥有它的文件。生成 C/H 在构建树中，声明依赖以识别 JSON 更新。CMake 目标、产物路径、MAP 和工具链可随工程不同。GNU ARM 缺省验证配置适用于随包夹具。其它项目可显式配置其工具链及 Preset。外部程序与 CMake 配置均需由用户信任。工程生成器重写 CMake 后须重新检查计划与集成位置。

`tools/rosys/deployment.json` 记录版本、选定目标、原始文件内容、部署后哈希、模块和新建目录。已有模块与新选择合并，后一次只选 O04 时，已装 O01 的文件仍归属 O01。编译开关与安装状态独立。文件内容、工程身份、工程目录身份、配置和计划内哈希共同约束确认。执行前重算计划，过期计划重新预览，成功消费过的计划无法重复使用。用户改动过的源码或集成文件需要处理冲突。项目自有 JSON 由计划保留。回滚先核对归属文件和哈希，再恢复原字节并删除本次新增的文件和空目录。

## 数据质量与生命周期

- **Valid** 可进入可信曲线与统计。**Invalid** 已收到但无效。**Missing** 没有可用样本或样本已过期。**Unknown** 缺少关联、覆盖率或其它证据。零是有效数值时仍按零处理。
- O03 由 `motion.state.Source` 和 `motion.trace.Renderer` 校验姿态、实际曲线与映射。失效或过期在曲线中形成空值，工作台使用后端输出。旧原始记录仍可由 O01 查看。五连杆适配器约定 LF、RF、LB、RB。刚体适配器使用自身映射。
- O02 Treemap 使用区域半开区间及指定 VMA/LMA。MAP input、unknown、linker 同口径归类，图形分母为当前搜索和区域中的矩形面积。符号面积可能包含别名，区间并集另行显示实际去重覆盖。
- 旧 RPRF 只在前值位于计数器高区、后值位于低区且前进距离合理时推断回绕。歧义或失序使开放调用停止参与有效耗时统计，并记录诊断。现代 O04 独占区间保持原语义。抢占覆盖不全时总量用 JSON `null`，另给已知小计和缺失调用数。
- 自然停止和用户停止进入同一暂存与提交链。采集开始登记目录归属。ZIP 的暂存身份先记入账本，替换后再提交。提交后才将实验标为完整。记录写入中断后，既能识别已替换的归档，也能保留原始数据重试。删除只作用于账本确认的目录和 ZIP，移除索引保留文件。旧的无归属同名文件按外部文件保留。

实现索引见 `rosys/workbench/{cmake,profile,projects,deployment,server,store,telemetry,pipeline}.py`、`rosys/motion/{state,trace,robot}.py`、`rosys/profiler/{analyze,bundle}.py` 及 `frontend/src/workbench/Projects.tsx`。
