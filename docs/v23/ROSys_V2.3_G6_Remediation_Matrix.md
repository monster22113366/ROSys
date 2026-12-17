# ROSys V2.3 G6 问题关闭矩阵

“通过”指实施侧关闭条件已由下列测试覆盖，仍待 dot G7 独立审核。证据路径以审核包为根。

| 编号 | 级别 | 原始问题 | 根因 | 源码位置 | 整改 | 回归及结果 | 证据路径 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G6-PKG01 | P1 | 工具包改名后旧安装无法升级、回滚，新安装构建仍找旧名 | 历史归属用当前 payload 筛文件，公共 observe.cmake 固定生成器路径 | rosys/workbench/deployment.py、deployment_history.py、integration/toolkit/observe.cmake、packages/ | 独立验证历史归属，按实际集合生成更新计划，以包内 CMake 入口驱动生成 | 冻结 V2.2 升级、同集更新和四类文件变化，4 组合实编、故障注入、PT_LOAD、完整回滚 | evidence/v23/g6-original/g6-deploy-before.json；evidence/v23/upgrade/upgrade.json | 通过 |
| G5-C01 | P2 | 旧 RPRF 丢包跨回绕仍得出精确 32 µs | 计数器展开先跨缺口延续纪元，随后配对才处理丢包 | rosys/profiler/analyze.py、perfetto.py、bundle.py | 按连续包分段，可信 SYNC 可对齐，无锚保留局部时差并分段导出 | 原无锚夹具不产生统一纪元，保留 3 µs 局部调用，有锚准确 32 µs，反向锚拒绝 | evidence/v23/g6-original/g6-profiler-before.log；evidence/v23/regression/v23-data-quality.log | 通过 |
| G5-C02 | P2 | Markdown 缺少抢占小计和覆盖 | Markdown 输出遗漏结构化统计已有字段 | rosys/profiler/bundle.py | 同一结构化统计输出合计、小计和完整调用观测分母 | Mixed 未知总量、小计 3 µs 与 2/3，同测已知零和全未知 | evidence/v23/regression/v23-data-quality.log | 通过 |
| G6-CMAKE01 | P2 | CMake File API 可识别 1_blinky，Profile 与预览拒绝 | 各层固定要求字母或下划线开头 | rosys/workbench/cmake.py、profile.py、deployment.py、integration/toolkit/observe.cmake | 共用真实可构建名称规则，保留类型和模板限制 | 真实 File API、Profile、手工指定、HTTP 预览、应用、ARM 四组合及回滚 | evidence/v23/upgrade/upgrade.json | 通过 |
| G6-DATA01 | P2 | O03 实时 50 Hz 曲线连接缺测区间 | 缺口逻辑仅在另一组出帧时能标记过期 | rosys/motion/state.py、trace.py、rosys/workbench/server.py、frontend/src/motion/Curves.tsx、frontend/src/workbench/Telemetry.tsx | 使用每组有效期插入空段，主机等待与设备时间分开 | 原 500 ms 夹具、其它组仍更新、低频与无效输入，生产浏览器实时和历史图 | evidence/v23/g6-original/g6-gap-before.log；evidence/v23/regression/v23-data-quality.log；evidence/v23/regression/screens/o05-motion-gap.png | 通过 |
| G6-UI01 | P2 | 失效预览失败后同时保留上一绿色提示 | 操作与异常只更新错误，成功文本仍在 | frontend/src/workbench/Projects.tsx | 操作开始和失败清空已失效成功提示，错误保留在部署区 | 真实浏览器改写隔离 CMake 后点击确认，核对红色失败及绿色状态消失 | evidence/v23/g6-original/g6-browser-before.log；evidence/v23/regression/screens/o05-stale-plan-feedback.png | 通过 |
