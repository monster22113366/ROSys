# 硬件验收计划（待 O01 完成并获得授权后执行）

本轮**没有**执行任何硬件动作：未连接、未烧录、未复位 MCU，未运行 OpenOCD。以下项目均为“未执行”，不得据本交付宣称 ROSys V1.0 已通过真实硬件验收。

前置条件：Codex 完成 O01 SWD/RTT 优化并交付稳定协议版本；用户书面授权；受控台架（机器人悬空或断开动力，急停可用）；固件构建来自已提交的修订并记录 ELF SHA-256。

| ID | 模块 | 项目 | 方法 | 判据 |
|---|---|---|---|---|
| H01 | O02 | 新构建报告 | 对 O01 最终固件运行 `memory analyze` + `tests.verify_real` | oracle 零差异；共享划分可行性与 CubeMX/实际配置一致；确认 `confirmed_partition` 后复跑 |
| H02 | O02 | 共享 SRAM 划分确认 | 读取 FLASH_OPTSR2 TCM_AXI_SHARED 选项字节（只读） | 填入 `confirmed_partition`，无 over-capacity |
| H03 | O03 | 零位与方向 | `zero_req=1` 后 PASSIVE 下逐关节手动掰动，同时录制 capture | 报告中对应关节正方向与 `verify` 方向检查一致；左右镜像正确 |
| H04 | O03 | 已知姿态 | 折叠位、站立位实测，量足端高度 | FK 足端与卷尺测量差 < 10 mm（受模型简化限制） |
| H05 | O03 | 姿态符号 | 抬左侧、压机头 | roll>0、pitch>0，三维显示方向一致 |
| H06 | O03 | 长时间回放 | ≥30 min capture 回放与实时接入 | 内存有界，曲线与三维同步，缺帧显示为过期 |
| H07 | O04 | 真实开销 | 开启 SDK，读 `pair_overhead_cycles`；对比 `g_ctrl.exec_us` 开/关 | 每对开销 < 100 周期；500 Hz 控制无新增 overrun |
| H08 | O04 | DWT 与回绕 | 运行 > 2×42.9 s（100 MHz） | 主机解开回绕，统计连续；SYNC 有效 |
| H09 | O04 | 抢占 | FDCAN ISR 插桩 | IPSR 上下文正确，exclusive 扣除已插桩 ISR |
| H10 | O04 | 传输通道 | 与 O01 协商 RTT 通道/组号与带宽 | 遥测 + profiler 合计不超过实测吞吐；丢弃计数与 System 统计一致 |
| H11 | O05 | 真实后端 | 实现 RealBackend（cmake/OpenOCD），`hardware.enabled=true` + `--allow-hardware` | 构建/烧录/复位/采集各自确认；采集中禁止烧录；超时与取消可回读错误 |
| H12 | O05 | 实时采集 | `transport=rtt-tcp` 接入 OpenOCD RTT 端口 | raw.bin 与 O01 capture.py 同时段字节一致；断线后记录不中断或明确结束原因 |
| H13 | 全部 | 联合 | 一次完整实验：构建 → 内存报告 → 烧录 → 采集 → 运动回放 → 性能报告 → 导出 ZIP | 每一步留证据，身份（ELF SHA / schema 指纹 / CRC）全链路一致 |

停止采集仅停止数据接收；任何验收中的安全停机必须使用机器人自身的急停与 PASSIVE 命令。
