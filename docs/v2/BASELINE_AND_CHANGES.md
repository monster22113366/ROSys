# 基线与改动

开发分支为 `dot/rosys-repair`，起始 HEAD 为 `a1c9fed08bc67dc3908011036a9486b42b5c7756`。基线暂存区没有改动，任务 ZIP 是用户提供的未跟踪文件。延续工作树交付，未创建提交。详细源码哈希见 `evidence/v2/baseline.txt`。

启动前验证了任务包和其中的审核包。生产界面依据经审核的 26 个子视图搭建，使用已有 React、ECharts、Three.js、TanStack Table 和 xterm。O04 单核执行契约、动态内存和实时性采用任务书的最终要求，覆盖原型中的延期标签和旧时间线。O03 收敛为空间工作区和模型配置。

| 路径 | 实施内容 |
|---|---|
| `rosys/profiler`、`firmware/rosys_prof` | RPRF 防错、同步组、独立执行输入、函数及 CPU、动态内存、周期分析、Perfetto |
| `rosys/motion` | 有效性、诊断语义、实时/回放共同姿态适配、刚体和目标模型 |
| `rosys/adapters/project.py`、`rosys/memory` | 编译数据库降级、LD/MAP 对比、安全输出兼容 |
| `rosys/workbench` | 采集后处理、历史、旧 ZIP、多个工程、确认部署、PTY 续连和 API |
| `frontend/src` | 生产导航、区域圆环、共享曲线、遥测、空间、性能、工程与终端操作 |
| `integration`、`scripts`、`tests`、`independent_tests` | ARM C/C++ 夹具、工具生成、Demo、离线回归与独立核验 |

正式目录的 `.tools`、`.venv`、`node_modules` 经核实为开发副本的共享链接。运行时复制到 `.venv-v2`，npm 安装验证在临时目录。原有开发副本的捕获和内存报告目录继续保留。正式 ROSys 目录无 Git 元数据。正式 dog_test 原有待提交改动的状态已在开始时记录。


早期调用旧 Node 脚本时，共享 npm 缓存产生了少量调试日志。后续工具使用开发副本或临时缓存。正式 ROSys 的源码和构建产物没有本轮写入。正式 dog_test 的工作区在本轮期间有额外改动，起止状态记录于证据目录；本任务的相关操作仅从正式目录读取 CMSIS 头文件。
