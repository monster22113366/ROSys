# ROSys 架构与接口

## 1. 模块与边界

```
            ┌──────────── O05 工作台 (rosys.workbench, FastAPI + React/dockview) ─────────────┐
            │ profile.py  control.py  pipeline.py  store.py  terminal.py  server.py  mcp_server │
            └──────┬──────────────┬───────────────┬──────────────┬───────────────────────────┘
                   │ 调用          │ 调用           │ 调用          │ O01 解码器（按路径加载）
   O02 rosys.memory          O03 rosys.motion   O04 rosys.profiler   dog_test/tools/telemetry/protocol.py
   ELF+MAP→memory.json       capture→motion.json  prof 流→profile.json (Codex 维护，ROSys 不重写)
         │                         │                   │
   report.html (单文件离线)  motion.html (单文件)  trace.html + trace.perfetto.json
                                                       ▲
                                firmware/rosys_prof (C SDK, Cortex-M7 DWT)
```

- 每个模块都有独立的 Python API、CLI 子命令、单文件离线 HTML 模板和测试；O02 不依赖 O03–O05 的任何依赖（MuJoCo、FastAPI 是 extras）。
- `rosys/cli.py` 惰性注册 `motion` / `profile` / `workbench` 子命令：缺少可选依赖时 O02 仍可用。
- 前端共享层 `frontend/src/shared`（Shell、Grid、contract、theme）不含任何业务算法；各模块视图（`memory/`、`motion/`、`profiler/`）既可作为离线报告根组件，也可嵌入工作台面板。

## 2. 数据契约（全部版本化）

| 模型 | 生产者 | 消费者 | 定义 |
|---|---|---|---|
| `rosys.memory/2` | `rosys.memory.analyze` | O02 HTML、diff、O05、AI 查询 | `rosys/assets/contracts/memory.contract.json`（Python 与 TS 共用一份解释器） |
| `rosys.memory-diff/1` | `diff_report` | CLI | `rosys/memory/query.py` |
| `rosys.robot/1` | 手写资产（来源与 SHA256 内含） | O03 | `rosys/assets/robots/dog_test_8dof.json` |
| `rosys.motion/1` | `rosys.motion.trace.build_trace` | O03 HTML、O05 | `rosys/motion/trace.py`、`frontend/src/motion/types.ts` |
| `rosys.motion-sim/1` | `rosys.motion.simulate.demo` | 证据 | `rosys/motion/simulate.py` |
| `rosys.prof/1`（线格式） | `rosys_prof_packet()` | `rosys.profiler.decode` | `firmware/rosys_prof/rosys_prof.h` |
| `rosys.profile/1` | `rosys.profiler.analyze` | O04 HTML、O05、AI | `rosys/profiler/analyze.py` |
| Chrome Trace Event JSON | `rosys.profiler.perfetto` | Perfetto UI / trace_processor | 公共格式 |
| `rosys.project/1` | 用户 | O05 | `rosys/workbench/profile.py`（可从 O02 旧配置迁移） |
| `rosys.layout/1` | 工作台 | 工作台 | dockview `toJSON()` 外包一层版本 |
| `rosys.export/1` | `Store.export` | `Store.import_zip` | ZIP + `MANIFEST.json`（逐文件 SHA-256） |
| O01 V1 帧 / schema | dog_test 固件（Codex） | O03、O05 | **以 O01 源码为准**，ROSys 只读复用 `SchemaDecoder` |

## 3. 关键语义（防止“把推测当实测”）

- O02：`identity.proven` 恒为 false（GNU MAP 无构建身份）；`unallocated` 是“声明内、可保证容量内的静态未分配”，不是运行时可用；共享池按**联合可行性**判断。
- O03：关节角仅在 `zeroed=1`、未过期、有限时为实测；根位置与 yaw 永远是示意；`p_ref`、`tau` 为命令，`f` 为 VMC 虚拟力；不插值、不外推、不补零。
- O04：`inclusive` 含任何中断；`exclusive` 只扣除**已插桩**的子区间和抢占；跨溢出的调用标为不完整，不伪造 END；数据来源字段（measured / synthetic / host-simulated）必须显式给出。
- O05：停止采集 ≠ 停止控制 ≠ 安全停机；硬件动作需要配置开关 + 启动参数 + 一次性确认令牌三重条件，默认配置走 mock；真实后端需单独配置，仅做了离线验证。

## 4. O05 HTTP / WebSocket 接口（`/api/v1`）

认证：`Authorization: Bearer <token>`；WebSocket 用 `?token=` 并校验 Origin。两个令牌：UI（全部）与 AI（只读 + 提议）。

| 方法 | 路径 | 角色 | 说明 |
|---|---|---|---|
| GET | `/health` | 无 | 存活 |
| GET | `/project` `/status` `/experiments` | UI/AI | 只读 |
| POST | `/actions/{action}/confirm` | UI | 申请一次性确认令牌（60 s，绑定单个动作） |
| POST | `/actions/{action}` `{confirm}` | UI | 提交 build/flash/reset/capture_start/capture_stop |
| GET/POST | `/operations/{id}` `/operations/{id}/cancel` | UI(取消) | 状态机 pending→running→succeeded/failed/cancelled/timed_out |
| GET | `/ai/tools`；POST `/ai/query` `/ai/propose` | UI/AI | 只读工具白名单；提议进入人工队列 |
| POST | `/ai/proposals/{id}/approve|reject` | UI | 人工批准后才执行 |
| POST | `/memory/analyze`；GET `/memory/{name}` | UI / UI+AI | O02 |
| GET | `/motion/{capture}` `/analysis/{name}/profile` | UI/AI | O03 / O04 文档 |
| GET | `/export/{kind}/{name}`；POST `/import` | UI | ZIP 导出/校验导入（防 zip-slip、哈希校验） |
| GET/PUT | `/layout` | UI | `rosys.layout/1` |
| POST/GET/DELETE | `/terminals` | UI | PTY，cwd 限于工程根，最多 4 个 |
| WS | `/terminals/{id}/ws` | UI | 二进制=终端字节；文本 `{"type":"resize"}` |
| WS | `/live` | UI | 批量帧 `{"type":"frames","frames":[…],"dropped":n}` |

MCP：`rosys workbench mcp --url …`（stdio，令牌取自环境变量 `ROSYS_AI_TOKEN`），工具 = 6 个只读 + `propose_action`。

## 5. 固件 SDK（O04）

`firmware/rosys_prof/`：`rosys_prof.h`（API 与语义）、`rosys_prof.c`、`rosys_prof_port.h`（CMSIS 端口复用 `bsp_dwt_now()`；宿主测试端口）。工程提供纯 X-macro 的 `rosys_prof_zones.def`。默认 `ROSYS_PROF_ENABLE=0`：宏展开为空，已实测与未插桩代码逐字节一致。集成示例见 `firmware/integration/dog_test_o04.patch`（仅在隔离副本中应用）。

## 6. 数据管线（O05）

源 → **raw.bin（权威，先落盘）** → 解码线程（O01 `SchemaDecoder`）→ 每订阅者有界队列（满则丢最旧并计数）。UI 慢或断开不影响记录；停止时由 raw.bin 重新离线解码导出 `data/*.csv`，并与在线计数核对。
