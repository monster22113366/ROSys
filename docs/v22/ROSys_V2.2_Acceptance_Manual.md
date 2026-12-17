# ROSys V2.2 独立验收手册

## 启动与范围

在独立审核包的解压目录或 V2.2 工作树执行。需要 Python 3.12 和 `requirements.lock` 中的依赖。已有环境可通过 `ROSYS_V2_PYTHON` 指定，离线 wheel 可通过 `ROSYS_V2_WHEELHOUSE` 提供。工作台启动使用已构建的前端。完整回归另需 Node.js 24.11.1、lockfile 对应的 npm 依赖、本机 Chrome/Chromium、CMake、Make、GNU ARM 交叉工具链和 Bash。验收包提供 Perfetto 解析器和 CMSIS 头文件，Python 和 npm 依赖由验收环境提供。

```bash
cd /home/monster/Projects/ROSys-dot-dev-20261204
ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python" bash scripts/start-v22 --new
```

默认工作台地址为 `http://127.0.0.1:8772/`。第一次打开请使用启动终端打印的完整本地链接。令牌仅用于本机访问，勿复制到报告或日志。若端口已占用，启动时可设置 `ROSYS_V2_PORT=18772`。每次 `--new` 都在 `workbench_data/v22/acceptance.*` 建立独立数据目录，已有 V2.0/V2.1 数据仍可用。若希望彻底脱离工作树，可指定 `ROSYS_V2_PROJECTS="$(mktemp -d)"`。默认使用 Mock，内置 Demo 数据载明 Synthetic 或 Static Analysis。

## 接入验收使用隔离副本

```bash
trial=$(mktemp -d)
cp -a tests/fixtures/cmake-external/. "$trial/"
printf '%s\n' "$trial"
```

1. 打开 O05，从本地目录浏览器进入上述目录或粘贴绝对路径。选择并注册。初始候选可能为空，因为 `board_sample` 在子目录里通过变量定义。点击「扫描并预览部署」，应在部署操作区看到未确定目标的具体提示。工程目录仍保持首次复制后的状态。
2. 点击「运行独立 CMake 识别」，确认后展开结果。选择「采用这个构建目录」并保存，检查 File API 中的 `board_sample`、`firmware/CMakeLists.txt` 和 `application-image.elf`。另一条可独立验收的路径是清空已选构建目录，手动将构建目标设为 `board_sample`，集成文件设为 `firmware/CMakeLists.txt`，再保存。已有有效 File API 的工程可直接扫描。
3. 在同一工作区分别预览 O01、O04、两项联合安装。核对模块版本、文件差异和目标。应用前检查工程文件和目录没有变化。应用当前计划需要一次人工确认。若另一个编辑器保存了计划相关 CMake 文件，旧计划应失败并提示重新预览。
4. 对隔离副本应用计划。运行「验证 ARM 构建」并确认。四种组合均产生 EM_ARM ELF，固件名 `application-image.elf`，MAP 为 `board-layout.map`。仅在相应模块开启时，`telemetry_encode` 或 `rosys_execution_probe` 才应存在。重复部署同版本应返回无变化。
5. 在隔离副本修改模块 JSON，观察重新构建生成的 C/H 是否更新，重新预览时已修改配置应保留。已安装文件有本地修改时，更新或回滚应显示具体冲突。排除冲突后执行回滚，核对原 CMake 字节恢复且原有工程文件保留。构建产物保留供检查。实际确认和写入仅在本专用副本执行。

## 数据与工作区回归

| 工作区 | 操作与结果 |
| --- | --- |
| 工程总览 | 切换 Demo 和新注册工程，检查静态/观测状态随工程变化，未配置项显示原有占位。 |
| O01 | 启动 Mock，缩放、暂停显示、切换工作区再返回。停止后查看原始记录、CSV、分析报告和实验历史中的 ZIP。可用归档信号数按实际 schema 计算。 |
| O02 | 打开 Demo 静态内存的模块分析，在 Treemap 选择 FLASH、不同维度和 VMA/LMA。矩形合计等于百分比分母。符号维度另显示去重后的实际覆盖。检查离线预览中的地址断口。 |
| O03 | 切换刚体与工程模型，拖动回放及三维相机，检查实时与历史姿态。选择 Fault，失效姿态为未知，曲线在失效时间形成缺口。工程模型 JSON 将 LF 改为 CUSTOM 后试保存，应显示腿部 ID 错误。恢复原配置即可通过。 |
| O04 | 查看 Normal、Stress、Fault 的执行追踪。Fault 的未知时间为 14,651 µs，忙碌时间为 2,951,792 µs，已知空闲时间为 9,033,557 µs。核对完整实验的 CPU 利用率区间 24.5983% 至 24.7204%。Perfetto 使用独占执行轨道。测试用 `PreemptionUnknown` 由浏览器脚本生成，函数统计应显示未知抢占及已观测小计。 |
| 实验历史 | 新建 Mock/Replay 记录，比较自然结束和主动停止产生的实验详情。先验证重命名和跳转，再选择本次测试拥有的记录执行删除，确认归属 ZIP 一并移除。移除索引时文件保留。 |
| 终端与 AI | 运行 `echo ROSYS_$((6*7))`，切换工作区或刷新，检查持久回显。MCP 工具为 stdio 按需连接，提议仍由工作台人工审批。 |

## 可执行复验

```bash
export ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python"
export PYTHONDONTWRITEBYTECODE=1
trial_evidence=$(mktemp -d)
bash scripts/regression-v2 "$trial_evidence/full"
"$ROSYS_V2_PYTHON" -m unittest -v tests.test_v22
sh tests/run_workbench_e2e.sh --screenshot "$trial_evidence/workbench.png"
"$ROSYS_V2_PYTHON" -m independent_tests.verify_v22 "$trial_evidence/external"
bash tests/smoke_delivery_v22.sh /absolute/path/ROSys_V2.2_Independent_Audit.zip
```

`independent_tests.verify_v22` 使用真实 API、普通 CMake 夹具、实际交叉编译、ELF 装载段比较和事务故障注入。浏览器脚本覆盖八个工作区，包含本地 Chrome 与 MCP stdio 调用。完整回归还在独立浏览器上下文中加载 O01/O02/O04 离线报告并使用 Perfetto 解析 O04 数据。可将审核包中 `evidence/v22/verification/{captures__Fault,memory_reports__Normal,analysis__Fault}.zip` 各自解压，在工作台关闭时打开内置 HTML。需重建前端时，可由 npm 缓存执行 `ROSYS_V2_OFFLINE=1 scripts/node-env npm run build`。

审核包有外层 `SHA256SUMS`，其中历史快照各自保留对应目录下的校验文件。启动验证脚本先检查 CRC、外层清单和三份内嵌清单，再运行解压源码测试、生成独立 Demo 并验证 Mock API。V2.2 的实测范围是软件、隔离固件构建和离线数据。O04 固件接入只提供编译链接探针，真实硬件和传输尚待专项工作。

如需独立复验 MCP，请用 `independent_tests.mcp_stdio` 读取自己启动进程的本地启动日志。验收时限制该文件权限为当前用户可读。终端、部署、配置识别和实际写入只在可信本地工作台中使用。
