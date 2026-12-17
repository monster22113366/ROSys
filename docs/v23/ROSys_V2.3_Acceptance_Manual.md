# ROSys V2.3 人工验收手册

## 启动隔离的 Mock 工作台

```bash
cd /home/monster/Projects/ROSys-dot-dev-20261204
export ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python"
bash scripts/start-v23 --new
```

默认地址为 `http://127.0.0.1:8773/`。首次访问使用启动终端打印的完整本地链接。每次 `--new` 建立 `workbench_data/v23/acceptance.*`，其中包含 ROSys_Demo 和 ROSys_Integration_Test。运行时使用 Mock 及标记为 Synthetic 的数据。端口占用时可设置 `ROSYS_V2_PORT`。需要 Python 3.12 及 `requirements.lock` 中的依赖。可用 `ROSYS_V2_PYTHON` 指向已有环境，或通过 `ROSYS_V2_WHEELHOUSE` 提供离线 wheel。完整回归还需 Node.js 24.11.1、lockfile 对应的 npm 依赖、Chrome/Chromium、CMake、Make、Bash 和 GNU ARM 工具链。

## 验证旧安装升级

```bash
trial=$(mktemp -d)
"$ROSYS_V2_PYTHON" -m independent_tests.verify_v23 --fixture "$trial/Old_MCU"
```

1. 在 O05 注册命令输出的隔离工程。旧工具包来自已审核的 V2.2 发行文件，CMake 目标为 `1_blinky`。可执行一次独立 CMake 识别并保存其工作台构建目录，或者手动填写目标 `1_blinky` 和集成文件 `firmware/CMakeLists.txt`。保存后刷新仍能看到同一目标。
2. 浏览部署预览。O04 原 `generate_execution.py` 显示移除，新 `execution/generate_runtime.py` 显示新增。O01/O04 两个包的版本从当前安装指向待安装，工程 JSON 路径仍在计划内。可用两次 `find` 和 `sha256sum` 对照预览前后工程文件与目录状态。
3. 点击应用计划并确认。检查旧生成器消失、包内 CMake 入口和新生成器已复制。点击验证 ARM 构建，检查四种组合的 `application-image.elf`、`board-layout.map` 及对应目标符号。双关闭的独立装载段比较由下方自动化命令执行。
4. 重新预览相同发行应为保留。预览后在副本 CMake 文件末尾追加普通注释，再应用。应收到重新预览的失败信息，旧绿色成功提示应消失。恢复原 CMake 后可重新预览。
5. 完整回滚恢复首次接入前工程 CMake 并移除归属工具文件。夹具自带的 `tools/user.txt` 和 `tools/keep-empty/` 应保留。构建目录保留给检查。可先修改已安装生成器检查冲突，再恢复原字节并回滚。工程 JSON 即使经过本地编辑也会在更新中保留，执行完整回滚前先解决其归属冲突。

全新工程接入可从 `tests/fixtures/cmake-external/` 复制到另一隔离目录再注册，使用 File API 识别变量和子目录目标。始终使用隔离副本执行写入测试。

## 复验数据

- **O04 旧时间** 运行 `tests.test_v23.LegacyQuality`。原 G6 无锚的两侧时间戳不再共用纪元。缺口后的 3 µs 调用仍计入统计。两侧有可信 SYNC 的夹具恢复了真实 32 µs 跨段关系。
- **O04 Markdown** 同一测试实际生成 HTML、JSON 和 Markdown。夹具 Mixed 的抢占总量应为未知，已观测小计 3.00 µs，覆盖 2/3（66.67%）。Zero 为明确 0.00 µs，MissingOnly 为 0/1（0.00%）且小计未知。
- **O03 断流** 浏览器脚本使用 50 Hz 的 Gap50 重放和实际 WebSocket。实时页面在间断时标明缺测，恢复后曲线留空并标注缺测。历史模式显示同一缺口。短小夹具也覆盖其它数据组更新期间单组缺测。

## 自动化命令

```bash
export ROSYS_V2_PYTHON="$PWD/.venv-v2/bin/python"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p evidence/v23
run=$(mktemp -d "$PWD/evidence/v23/acceptance.XXXXXX")
bash scripts/regression-v2 "$run/regression"
"$ROSYS_V2_PYTHON" -m independent_tests.verify_v23 "$run/upgrade"
"$ROSYS_V2_PYTHON" -m unittest -v tests.test_v23
sh tests/run_workbench_e2e.sh --screenshot "$run/workbench.png"
bash tests/smoke_delivery_v23.sh /absolute/path/ROSys_V2.3_Independent_Audit.zip
```

审核包根目录的 `SHA256SUMS` 对应所有归档文件，历史快照及代表性实验各有内部清单。工作树和解压包均按此手册操作。V2.3 的真实验证范围为软件和隔离构建。成熟采样、真实性能测量与硬件对接等后续范围，见 [架构说明](ARCHITECTURE.md)。
