# ROSys 操作说明

所有命令在 ROSys 根目录执行。项目内依赖：`.venv`（Python 3.12）、`.tools/`（fnm + Node 24.11.1、Perfetto trace_processor）。不需要 sudo，不修改系统配置。

## 1. 环境复现

```sh
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.lock     # 全部 extras，带哈希锁
.venv/bin/pip install --no-deps -e .
scripts/node-env npm ci                                         # package-lock.json；首次自动下载 fnm/Node 到 .tools
scripts/node-env npm run build                                  # 生成 rosys/assets/{report,motion,trace}.html 与工作台静态文件
```

只用 O02 时：`.venv/bin/pip install -e .`（仅 pyelftools）。O03 需要 `.[motion]`，O05 需要 `.[workbench]`。

Perfetto 校验（可选，O04 验收用）：从官方启动脚本 `https://get.perfetto.dev/trace_processor` 中取 linux-amd64 的 URL 与 SHA-256，下载 `trace_processor_shell` v59.1 到 `.tools/perfetto/` 并 `sha256sum -c` 校验（期望 `2434129a3af4dc9e2034a476f7b76447b490975213e301769310d3bd0d5d6458`）。不要运行下载的启动脚本本身。

## 2. 一键离线回归（S06）

```sh
.venv/bin/python scripts/evidence.py acceptance/regression.json evidence/S06/run
```

输出每步命令、退出码、耗时、日志、输入指纹到 `evidence/S06/run/summary.json`；依赖失败的步骤记为 `not-run`，不会记为通过。单模块：`acceptance/o02.json`。

## 3. O02 静态内存分析

```sh
.venv/bin/python -m rosys memory analyze --project configs/dog_test.snapshot.json --out reports/current
.venv/bin/python -m rosys memory summary reports/current/memory.json
.venv/bin/python -m rosys memory lookup reports/current/memory.json 0x08012dc8 --space lma --json
.venv/bin/python -m rosys memory diff reports/base/memory.json reports/current/memory.json [--json]
.venv/bin/python -m tests.verify_real configs/dog_test.snapshot.json      # 生产 vs 独立 oracle
```

- 不加 `--out` 时写入被观测工程的 `memory_reports/<UTC>/`。**在 O01 实验期间请勿对 dog_test 原工作树使用默认输出**，改用快照配置或 `--out`。
- `--json` 只向 stdout 输出模型，除非同时给出 `--out`。`--strict`：统计不完整时退出码 3。
- 退出码：0 成功；2 输入错误；3 不完整（--strict）；70 内部错误（`--debug` 打印 traceback）。
- 浏览器直接打开 `report.html`（file://，离线）。

## 4. O03 运动可视化

```sh
.venv/bin/python -m rosys motion verify --out evidence/o03_verify.json           # FK 三方对照、方向、姿态符号
.venv/bin/python -m rosys motion report <O01 实验目录> --out reports/motion1      # 离线 HTML
.venv/bin/python -m rosys motion synth reports/syn_capture --schema <真实 schema.json>   # 合成实验（明确标注）
.venv/bin/python -m rosys motion simulate --out reports/sim                       # V3 合成单腿 mj_step 演示
```

固定快照的 4 份历史 capture 未零位，报告会显示关节角“未知（未零位）”。新采集的转子角/速度优先使用 `fb.rotor_pos` / `fb.rotor_vel`，仅在对应轴的有效标志为 1 时显示，无效值留空；旧档案仍支持 `fb.pos` / `fb.vel`。转子角独立于用于三维姿态的关节角 `legs.q`。

## 5. O04 性能分析

固件侧（只在隔离副本或用户自己的分支中集成）：
1. 将 `firmware/rosys_prof/` 加入 include 路径；工程提供 `rosys_prof_zones.def`（只含 `ROSYS_PROF_ZONE(name)` 行）。
2. `bsp_dwt_init()` 之后 `ROSYS_PROF_INIT(status==BSP_DWT_READY, bsp_dwt_clock_hz())`；在选定函数或任务两端写 `ROSYS_PROF_BEGIN/END(name)`；周期性 `ROSYS_PROF_TICK()`；可选 `ROSYS_PROF_CLOCK(telemetry_us)` 与 O01 时间轴关联。
3. 主循环调用 `rosys_prof_packet(buf, cap)` 取包并交给传输层。参考补丁：`firmware/integration/dog_test_o04.patch`（SWD 可读邮箱；**未改 RTT 通道**，真实传输通道须与 O01 协商）。
4. CMake：`-DROSYS_PROF_ENABLE=1` 开启，默认 0。

主机侧：

```sh
sh tests/prof/run.sh /tmp/prof_build                          # SDK 宿主测试 + 关闭态零代码检查
.venv/bin/python -m rosys profile report stream.bin --zones path/rosys_prof_zones.def --source measured --out reports/prof1
.venv/bin/python -m tests.perfetto_check reports/prof1/trace.perfetto.json reports/prof1/profile.json
```

`--source` 必须显式给出（measured / synthetic / host-simulated）。`trace.perfetto.json` 可在 Perfetto UI 打开。包序号遇到断点时，尚未闭合的调用标记为不完整，不计入耗时统计，也不会导出为完整区间；不跨断点匹配外部时钟同步记录。

## 6. O05 统一工作台

```sh
.venv/bin/python -m rosys workbench check --project configs/dog_test.workbench.json
.venv/bin/python -m rosys workbench serve --project configs/dog_test.workbench.json [--port 8765]
```

- 启动后终端打印 `http://127.0.0.1:8765/#token=…`，用浏览器打开。令牌只在内存中，重启失效。
- 只绑定回环地址；`--host 0.0.0.0` 被拒绝（除非 `--unsafe-bind`）。
- 上面的默认配置始终是 mock：构建、烧录、复位均为模拟，不触碰调试器；“开始采集”使用由 schema 生成的合成 V1 帧，数据写入配置的 `outputs.captures`（默认 `workbench_data/`）。
- 每个动作都要先确认；停止采集不是安全停机。
- AI：服务打印第二个只读令牌；`ROSYS_AI_TOKEN=<令牌> .venv/bin/python -m rosys workbench mcp --url http://127.0.0.1:8765` 作为 MCP stdio 服务器接入 AI 客户端。AI 只能查询与提议，执行需在“实验控制”面板人工批准。
- 布局自动保存到 `<outputs 上级>/workbench_layout.json`；“重置布局”恢复默认。

### 台架模式（新后端，未做实机验收）

- 不要在原 MCU 工作树或 Codex 占用调试器期间执行。本例假设已有独立 MCU 工程副本，受控台架、急停、动力隔离和调试器交接都由操作者确认。
- 复制 `configs/dog_test.workbench.hardware.example.json` 为同目录下的 `dog_test.workbench.hardware.local.json`。核查隔离的 `root`、配置过的 Debug 构建目录、同一构建产出的 ELF/MAP/schema、OpenOCD 可执行文件及 RTT 专用配置。不要把带烧录副作用的 `openocd.cfg` 填到 RTT 配置。在 `hardware.probe_serial` 填 USB/AP 枚举序列号，在 `hardware.dap_info_serial` 填 DAP_Info/STA 序列号；两者可能不同，不自动选择探针。台架模板使用这台机器的补丁版原生程序 `/usr/local/lib/openocd-rosys/openocd`、对应脚本目录及已核对的 SHA-256。不要使用会覆盖 DAP_Info 期望值的旧包装器。升级 OpenOCD 时重新核对补丁、二进制指纹和适配器身份。
- 先用 `workbench check --project configs/dog_test.workbench.hardware.local.json` 检查路径。这只读配置，不接触硬件，不代表实际板子已经就绪。
- 模板默认 `hardware.enabled=false`。取得台架授权后，由操作者在本地副本显式打开它，并只在回环地址用 `workbench serve --project configs/dog_test.workbench.hardware.local.json --allow-hardware` 启动。每个动作另外确认。真实「构建」使用配置中的命令；「烧录」写入并校验固件，烧录过程可能执行 reset/init，完成时不会发出 reset/run；「复位」会重新运行板上现有固件，不证明它是所选 ELF；操作前由操作者核对。不要把「停止采集」当成急停。
- 实时采集使用工作台管理的本机 RTT，并核对板端与 ELF/schema 的身份；不与另一 OpenOCD 会话并用。归档要区分真实/模拟来源、结束原因与是否有不连续。最终现场判据见 `HARDWARE_ACCEPTANCE_PLAN.md`，未通过前不将此后端视为已验收。

## 7. 人工审核入口（最小复现）

1. `scripts/node-env npm run build`
2. `.venv/bin/python -m rosys memory analyze --project configs/dog_test.snapshot.json --out /tmp/r1` → 打开 `/tmp/r1/report.html`：总览 → DTCMRAM → 展开 `.data` → 点 LMA 按钮跳到 FLASH。
3. 打开 `evidence/S06/o03_syn/report.html`：播放、4× 倍速、拖动时间轴，观察 1 s 前与 4.0–4.3 s 的“未知/过期”提示。
4. 打开 `evidence/S06/o04/report.html` → 时间线。
5. `sh tests/run_workbench_e2e.sh`（全自动），或手动 `rosys workbench serve` 后依次点击：分析当前构建 → 构建 → 开始采集 → O01 实时曲线 → 停止采集 → O03 运动选择 `_mock` 实验 → 终端。
