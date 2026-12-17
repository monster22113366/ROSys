# ROSys V2.2 G5 整改追踪矩阵

“通过”指实施侧测试达到关闭条件。G5 独立复验仍需审核者确认。报告中的相对证据路径以审核包为根，省略共同前缀的同格路径沿用该格首次列出的目录。

| 编号 | 级别 | 原始问题 | 根因 | 涉及源码 | 整改 | 测试与实际结果 | 证据路径 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G4-P01 | P1 | 合法登记的外部工程预览返回 403 | 只读预览复用了部署写入范围守卫 | rosys/workbench/server.py、projects.py、deployment.py | 登记与预览只读。写入绑定工程、目标、模块、文件哈希和一次确认 | 普通工程三种预览与逐文件哈希。拒绝无确认、旧计划、重复计划和 AI 令牌。Chrome 真实部署 | evidence/v22/external/external-arm.json；regression/o05-e2e-chrome.log | 通过 |
| G4-Q01 | P1 | 普通 CMake 变量目标漏识别 | 旧扫描匹配字面目标，缺少实际构建语义 | rosys/workbench/cmake.py、deployment.py、profile.py | File API 优先，识别来源和过期状态可见，支持显式配置和子目录接入 | 字面、变量、子目录、多目标、CubeMX 风格、旧元数据、手工配置。实际外部工程目标 first_test 作为候选 | evidence/v22/external/external-arm.json；baseline-and-targeted/reference-readonly.json | 通过 |
| G4-P02 | P2 | 部署诊断离开按钮所在视口 | 部署与页面级错误共用顶部位置 | frontend/src/workbench/Projects.tsx | 部署区显示进度、成功、冲突和需要补充的信息 | Chrome 在 1120×760 实测警告全部位于按钮视口内 | evidence/v22/regression/o05-e2e-chrome.log；regression/screens/o05-external-diagnostic.png | 通过 |
| G5-D01 | P2 | 无效 IMU 数值进入实际曲线 | 实时曲线读原始数据，姿态经独立校验 | rosys/motion/state.py、trace.py、rosys/workbench/server.py、frontend/src/workbench/Analysis.tsx | 同一映射和时效规则生成实际姿态、实时与历史曲线，丢失区间留空 | 有效零、有限无效值、NaN、缺失、过期、异时钟映射和历史运动学回归 | evidence/v22/regression/v22-analysis-lifecycle.log；v2-motion-parity.log | 通过 |
| G5-D02 | P2 | 自然结束留下孤立 ZIP | 目录与侧车的归属在不同停止流程登记 | rosys/workbench/pipeline.py、store.py、telemetry.py | 公用归档和索引提交流程，可识别中断中已替换的 ZIP | 自然与主动停止、ZIP 失败、账本提交失败重试、哈希、容量、删除与外部保留 | evidence/v22/regression/v22-analysis-lifecycle.log；v21-api-lifecycle.log | 通过 |
| G5-D03 | P2 | 五连杆 ID 可保存却无法运行 | 保存验证仅检查形状，运行映射使用固定腿部 ID | rosys/motion/robot.py | 保存与载入均要求 LF/RF/LB/RB，几何参数可配置 | 拒绝重命名的单测与 Web 保存操作，刚体回归 | evidence/v22/regression/v22-analysis-lifecycle.log；o05-e2e-chrome.log；screens/o05-motion-validation.png | 通过 |
| G5-S01 | P2 | Treemap 筛选后仍显示全区分母 | 说明和百分比使用与矩形不同的集合 | frontend/src/memory/Treemap.tsx、model.ts | 计算分母使用当前矩形集合，符号去重容量单列 | Chrome FLASH 选区核对显示字节与分母，TypeScript 检查 VMA/LMA | evidence/v22/regression/ts-unit.log；screens/o05-treemap-region.png | 通过 |
| G5-S02 | P2 | 区域与全域 linker 占用分类不一致 | 独立分支保留的 MAP kind 不同 | frontend/src/memory/model.ts、Modules.tsx | 模块和对象视图统一保留 input、unknown、linker，按地址空间裁剪 | 带 linker 归属的地址夹具独立复算。FLASH VMA 14 B、LMA 18 B，后者含 4 B linker | evidence/v22/regression/ts-unit.log；o02-verify-real.log | 通过 |
| G5-C01 | P2 | 旧时间戳小幅倒序导致超长时长 | 任何下降均被加一次完整计数器周期 | rosys/profiler/analyze.py | 有界判断旧 32 位回绕，不能解释的异常作数据质量诊断 | 100→99、连续逆序、同时间戳、后续正常调用和真实回绕 oracle | evidence/v22/regression/v22-analysis-lifecycle.log；golden-o04-1984.log | 通过 |
| G5-C02 | P2 | 缺失的抢占汇总为 0 | 空值被聚合初始化值掩盖 | rosys/profiler/analyze.py、bundle.py、frontend/src/profiler/ | 缺失样本使总量未知，展示已知小计与缺失数 | 明确零、正值、部分未知及全未知单测，浏览器验证函数表 | evidence/v22/regression/v22-analysis-lifecycle.log；o05-e2e-chrome.log | 通过 |
| G5-B01 | P2 | 快照内部清单要求未打包的 pyc | 文件筛选规则和历史内嵌 SHA 清单不一致 | scripts/package_v22.py、tests/smoke_delivery_v22.sh | 基于归档成员生成内外清单，排除缓存 | 干净目录校验 ZIP CRC、逐文件 SHA-256 和内嵌清单，启动前无字节码 | 工作树 evidence/v22/delivery-smoke.log；审核包 SHA256SUMS 与 snapshots 清单 | 通过 |
| G5-B02 | P2 | 归属记录写入失败留下空目录 | 事务只复原文件，没有跟踪本次 mkdir | rosys/workbench/deployment.py | 登记逐级创建的目录，回滚仅清理本次创建且为空的目录 | 注入记录写入失败后完整目录树和字节哈希相同，保留已有 tools 目录 | evidence/v22/external/external-arm.json；regression/v22-external-arm.log | 通过 |
| G5-W01 | P3 | 大量捕获记录切换后 Map 可能增长 | 长期内存增长待实测 | frontend/src/shared/WorkspaceState.tsx | 按本轮决定保留 V2.1 公共状态机制 | 开展长期切换与堆占用专项后再决策 | G5 Findings，V2.2 整改说明 | 延期 |
| V22-N01 | 补充 | 外部参考工程的构建数据绑定其它源码目录 | 现有两份缓存写有其它 CMAKE_HOME_DIRECTORY | rosys/workbench/cmake.py | 校验根和时效，保持 first_test 候选，保留 IOC 声明出处 | 只读前后哈希相同，隔离工程另行验证主动 File API | evidence/v22/baseline-and-targeted/reference-readonly.json；external/external-arm.json | 通过 |
| V22-N02 | 补充 | 通用固件 ELF 与 MAP 名称不同 | 按约定文件名搜索会漏报产物 | rosys/workbench/cmake.py、deployment.py | 使用目标产物和链接参数解析实际输出 | ARM 四种组合均链接到 application-image.elf 和 board-layout.map | evidence/v22/external/external-arm.json | 通过 |
