# Demo 与独立核验

随机种子 731。命令为 `.venv-v2/bin/python -m rosys.workbench.demo workbench_data/v2`。初次生成调用 ARM GNU C/C++ 和 CMake 完整链接两份真实构建，再生成原始采集和性能记录。O01 使用冻结的 V1 Schema。O03 运动在冻结五连杆运动学基础上模拟初始化、起身、站立、周期运动和停止，包含信号噪声及目标跟踪差异。

| 实验 | 时长 | O04 已知忙 / 空闲 / 未知 µs | 控制最大观测响应 | 违约 | 堆峰值 |
|---|---:|---:|---:|---:|---:|
| Normal | 60 s | 14,771,419 / 45,228,581 / 0 | 1,053 µs | 0 | 10,473 B |
| Stress | 18 s | 11,451,480 / 6,548,520 / 0 | 3,137 µs | 3 | 20,484 B |
| Fault | 12 s | 2,951,792 / 9,033,557 / 14,651 | 1,053 µs | 0 | 8,716 B |

Normal 与 Stress 的已知 CPU 占比为 24.62% 与 63.62%。Fault 按区间显示未知，利用率输出为范围。控制目标周期 4,000 µs，目标截止时间 3,100 µs。压力实验的截止时间违约阈值与 250 Hz 目标节奏独立。Fault 含 V1 坏 CRC、缺帧、未校准关节、IMU 无效和时间不可用标记。

O02 的 Normal/Stress 两份报告对应同一链接脚本两种构建选项，`planner_workspace` 从 12,288 B 增到 32,768 B。AXI 和 ITCM 的共享容量保留未确认。构建输入在 `build/normal` 与 `build/stress`。完整哈希及用 GNU binutils、LD 声明和字节位图复算的结果见 `evidence/v2/demo-oracle.json`。

O01 与 O03 共用 `rosys_data/captures/<实验>`，O04 原始输入为 `rosys_data/<实验>.execution.json`，三者共享工程、实验、ELF SHA-256 和相对时钟。Demo 起点为 5,000,000 µs。Normal/Stress 的共享时钟由生成器保证。Fault 标记同步误差未知。O02 不包含动态时间序列。

运行独立核验命令如下。

```bash
.venv-v2/bin/python -m independent_tests.verify_v2 workbench_data/v2/ROSys_Demo
.venv-v2/bin/python -m independent_tests.legacy_v1
```

首个命令核验 ARM 区域统计、CPU 忙/闲/未知、函数独占、超期、堆高水位和遥测连续性。第二个命令核对历史 V1 六份 CSV 逐字节一致。用 `bash scripts/start-v2 --new` 生成新的演示与测试工程空间。
