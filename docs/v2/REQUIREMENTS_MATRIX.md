# 本轮实施阶段与验收矩阵

| 阶段 / 范围 | 已实施并可复验 | 证据 |
|---|---|---|
| V00 基线和审核 | 核对任务 ZIP、审核缺陷、签审原型、冻结历史与开发状态 | 基线哈希、审核输入校验 |
| V01 数据正确性 | RPRF、运动状态、编译数据库/LD、目录契约、历史归档 | 缺陷关闭表、Python/C 独立反例 |
| V02 / D00 | 统一布局、26 视图、状态、主题和报告组件 | 1920×1080、1120×760 浏览器 |
| V03 / G1 | Normal/Stress/Fault、真实 ARM 构建、来源与时间契约 | demo-oracle、历史 V1 逐字节、ARM binutils |
| V04 / D01 | 模拟实时、历史信号、分析、报告、ZIP | 工作台 CDP、慢订阅者、legacy_v1 |
| V05 / D02 | 圆环、布局、Treemap、符号、构建对比和离线报告 | O02 独立 oracle、Chrome file:// |
| V06 / D03 | 模型、实例姿态、回放、联动、目标和力矢量、非四足 | motion_parity、几何 oracle、Chrome |
| V07 / D04 / G2 | 单轨、占用、函数、动态内存、实时性与 A/B | 逐微秒 oracle、SDK、Perfetto、Chrome |
| V08 / D05 | 工程列表、扫描与版本配置、接入预览、生成、完整 ARM 链接、关闭和回滚 | deployment-proof、tests.test_v2、Chrome |
| V09 / D06 | PTY 多会话、折叠刷新持久性、权限及 MCP stdio | py-o05、工作台 Chrome、MCP stdio |
| V10 | 启动与自包含前端、离线锁定依赖、回归证据与交付包 | 回归汇总、解包启动烟测、SHA256SUMS |
| G3 | 用户人工验收待执行 | UI_ACCEPTANCE |
| 实机生产者 | 真实采集、联合传输、开销、长期可靠性待下一阶段 | 未执行 |
