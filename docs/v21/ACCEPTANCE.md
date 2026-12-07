# ROSys V2.1 独立验收运行手册

## 运行条件

推荐 Linux x86-64、Python 3.12、ARM GNU Toolchain、CMake 和 GNU Make。运行离线报告需支持 Canvas 的 Chromium 或 Chrome。工作台前端已构建。重建、浏览器测试和完整回归使用 `.node-version` 指定的 Node 24.11.1。ARM 验证需 `arm-none-eabi-gcc`、`arm-none-eabi-g++`、`arm-none-eabi-nm`、`arm-none-eabi-size` 和 `arm-none-eabi-objcopy`。

审核 ZIP 自带抽样数据、已构建页面、工具链配置与校验清单。使用预装的 Python 依赖或准备独立虚拟环境。版本见 `requirements.lock`。如需在断网环境安装依赖，可从现有 V2.0 离线包取得锁定的 wheel 和 npm 缓存。完整回归还需要 CMSIS 头文件与 Perfetto。审核包含经 V2.0 固定的头文件和 Perfetto 解析器。

## 启动工作台

在整改单或解压目录执行以下命令。现有开发环境已有 `.venv-v2`。解压目录可将下方路径替换为已准备的 Python 可执行文件绝对路径。

```bash
unzip -t ROSys_V2.1_Independent_Audit.zip
# 在解压后的 ROSys_V2.1_Independent_Audit 目录核对文件
sha256sum -c --quiet SHA256SUMS
ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python" bash scripts/start-v21
```

工作台访问地址为 `http://127.0.0.1:8771/`。使用终端输出的完整启动链接完成会话认证。环境变量 `ROSYS_V2_PORT` 可以更换端口。加 `--new` 可创建全新的隔离工作目录。默认数据根为 `workbench_data/v21`，包括 `ROSys_Demo` 和 `ROSys_Integration_Test`。首次启动会构建 ARM 工程并生成完整离线实验。再次启动会复用原有数据。服务端默认选择 Mock。生成的 Native ELF/MAP 来自隔离 C/C++ ARM 代码，O01、O03 与 O04 的输入数据均标识 Synthetic。

## 八个工作区验收

| 工作区 | 验收操作 | 参考结果 |
| --- | --- | --- |
| 工程总览 | 切换两个工程，检查近期实验、模块接入、构建和采集状态，点击近期实验 | Demo 有相应的分析与实验。新隔离工程为空时显示等待数据或未配置 |
| O01 实时遥测 | 选择 Normal 并开始模拟采集。滚轮缩放，拖动，暂停显示再切页。返回后恢复跟随。动态添加变量，再停止采集 | 页面恢复窗口和暂停状态。后台采集继续。不同结构默认分图。停止后生成原始、Schema、CSV、质量摘要、HTML 和 ZIP |
| O01 历史与离线报告 | 按设备起止时间统计，切换相对秒与设备时间，选择非默认信号。选择 Stress 为对照，检查各自原点与同一相对窗口的统计。用 Fault ZIP 中的 HTML 在独立目录操作 | 起点沿用同一实验时间原点。Fault 报告有 287 个归档信号。可查看错误和内部缺帧 |
| O02 静态内存 | 在公共栏选 Normal，进入地址布局并切换 VMA/LMA。点击区域和 section。试用 Treemap 搜索、区域筛选、符号地址及 Stress 比较。进入分析报告预览并导航 | 区域按地址纵向排布，断口、未知容量和 section 地址可见。工作台预览正常，独立报告可下载 |
| O03 空间可视化 | Normal 回放、播放和跳帧。启用轨迹，输入 X 局部偏移 `0.07` m。旋转相机并切页返回。切换刚体和配置页面，再用采集验证实时模式 | 播放改变姿态和追踪点坐标。相机和回放设置恢复。刚体使用自己的姿态映射和有效性规则。目标是绿色线框 |
| O04 动态性能 | 比较 Normal、Stress、Fault。进入执行追踪，完整范围看忙和空闲比例，点击查看 4 ms，平移并定位未知、超期 | CPU 单轨。微观可见 CAN_RX、TIM 和函数恢复。Fault 的占用区间及独占时长见下表 |
| O05 工程管理 | 在目录浏览器中打开一个隔离 MCU 目录并选择，查看自动扫描，注册外部目录。切换到 Integration Test，预览 O01/O04 部署，确认应用，运行 ARM 矩阵，回滚 | 外部目录注册后源码原样保留。可在工作台注册范围内的隔离工程进行实际部署和回滚。O04 状态标为编译链接探针 |
| 实验历史 | 导入一份测试 ZIP。重命名，通过详情跳转 O01/O03。按来源和大小筛选。分别试用移除记录和删除已归属的归档 | 标题同步更新，跳转使用实验稳定 ID。移除记录保留文件。内置或来源未经证明的文件不能通过实验管理删除 |
| 终端与 AI | 进入专属终端，创建会话，执行 `export ROSYS_CHECK=42`。切页后执行 `echo "$ROSYS_CHECK"`。检查 MCP、日志、批准和拒绝 | 回显 42。项目目录与 Shell 归属保留。MCP 面板表明 stdio 按需接入，审批只接受工作台认证 |

### 参考数值

| 场景 | CPU 时间范围 µs | 已知忙 µs | 空闲 µs | 未知 µs | 覆盖率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Normal | 60,000,000 | 14,771,419 | 45,228,581 | 0 | 100% |
| Stress | 18,000,000 | 11,451,480 | 6,548,520 | 0 | 100% |
| Fault | 12,000,000 | 2,951,792 | 9,033,557 | 14,651 | 99.8779% |

Fault CPU 占用下界 24.5983%，上界 24.7204%。时间原点为设备时间 5,000,000 µs。实时性页面的违约统计仅对收到的周期记录有效。

## 自动化命令

```bash
export ROSYS_V2_OFFLINE=1
export ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python"
# 当前工作区的 Node 和 Perfetto 可沿用已有只读工具。解压环境定义本地 Node 目录。
# export ROSYS_V2_NODE_BIN=/path/to/node/bin
export ROSYS_V2_PERFETTO="$PWD/vendor/perfetto/trace_processor_shell"  # 仅解压目录
scripts/node-env npm test
scripts/node-env npm run build
"$ROSYS_V2_PYTHON" -m unittest -v tests.test_v21
bash tests/run_workbench_e2e.sh --screenshot "$PWD/browser.png"
bash scripts/regression-v2 "$PWD/evidence/v21/review-run"
```

独立 ARM、Perfetto 和报告重验证如下。使用新输出目录，避免覆盖上一次结果。

```bash
out=$(mktemp -d)
"$ROSYS_V2_PYTHON" -m rosys.workbench.demo "$out/projects"
"$ROSYS_V2_PYTHON" -m independent_tests.verify_v21 "$out/projects/ROSys_Demo" "$out/results"
bash tests/run_offline_v21.sh "$out/results" "$out/projects/ROSys_Demo" "$out/offline.png"
```

审核包本身可运行 `bash tests/smoke_delivery_v21.sh /path/to/ROSys_V2.1_Independent_Audit.zip` 验证。脚本自行解压、核对完整性，并在 8771 启动独立 Mock 实例验证 API。

MCP 使用 `python -m rosys workbench mcp --url http://127.0.0.1:8771`。在客户端环境中设置本次启动输出的 `ROSYS_AI_TOKEN`。可调用 `project`、`experiments`、`status`、`memory_summary`、`memory_lookup` 和 `profile_stats`。从 MCP 提议 Mock 构建可验证待审批、拒绝和批准。连接命令不会复制令牌。

最终人工验收由用户和独立审核者完成。适用范围为本地离线消费、可视化、实验管理和隔离工程验证。
