# 架构与数据契约

O01 使用 V1 Schema 驱动编码与解码。记录器先写 `raw.bin`，显示通过有界队列独立消费。离线从相同字节重新解码，发布 CSV、质量和来源元数据、HTML、Markdown、ZIP。旧 CLI ZIP 的 V1 Schema 指纹及 Session 身份由成熟工具验证。源 A5/5A、版本、长度、序号、微秒时间和 CRC 编码沿用冻结工具。未提供时间的 UINT64_MAX 属于无效时间，保留源记录。

O02 使用 ELF/MAP/LD 输入，报告项目和构建身份。报告圆环根据物理区域与 `occupied / capacity` 计算。Flash 使用载入地址，RAM 使用运行地址。共享池划分未确认时仍提供实际静态占用和合法容量范围。LD/MAP 比较覆盖 GNU ld 的字面常量 MEMORY 声明，宏和表达式报告未验证。

O03 实时 V1 解码帧和历史 CSV 帧由同一 StateSource 及 Renderer 求解。采样为此前最近一帧，三倍组周期后标记过期。五连杆姿态用 MuJoCo forward，模型声明与运动学适配独立于通用 three.js 场景。刚体配置 `rosys.rigid/1` 映射 imu roll/pitch/ok。坐标右手系，+Z 向上，长度 m，角度 rad。根位置为固定示意位置。无效关节虚影，诊断原始通道标 `(raw)`，目标模型按有效参考位姿求解。

## O04 显式执行输入

运行 `.venv-v2/bin/python -m rosys profile report FILE --execution --out OUT`。输入模型为 `rosys.execution/1`，`unit="us"`。包含 `project`、`experiment`、`build`、`source`、`clock_domain` 和 `window.start_us/end_us`。接受安全整数微秒，区间左闭右开，输入有序且严格互斥。功能性样例见 `workbench_data/v2/ROSys_Demo/rosys_data/Normal.execution.json`。

- `intervals[]` 字段为 `start_us,end_us,kind,context,name,call?`。类别为 task/function/isr/idle/unknown。生产者声明正在执行的上下文，区间空缺补成 unknown，显式 idle 才计算空闲。CPU 比例使用忙时与完整窗口，覆盖不足时显示已知忙、空闲、未知和利用率范围。
- `calls[]` 描述函数墙钟生命周期，字段为 `id,name,context,start_us,end_us,parent?,preempted_us?`。直接抢占时间可选。普通父调用必须在同上下文严格包含子调用。独占执行根据该 ID 对应的互斥区间计算。生命周期内出现未知区间时标记为不完整并排除出函数分位数。P50 是中位数，P95/P99 采用 nearest rank。
- `memory[]` 用唯一物理池 ID 表示 MSP、PSP、堆等。容量和采样使用 B。每条采样含 `t_us,used_bytes,peak_bytes?`。峰值口径为 sampled 或 high-water，high-water 必须显式提供峰值。峰值单调，allocation/free/failure 可选计数单调。
- `tasks[]` 含 `id,period_us,deadline_us,jobs[]`。每条任务实例包含 `release_us,finish_us,cpu_us`。完成响应为 finish − release，违约为响应大于 deadline。抖动为实际释放间隔减目标周期。
- `quality` 可携带丢弃数和对齐误差 `sync_error_us`。未知时传 null 或缺省。实验中的真实同步应声明采样时钟域、锚点有效期和残差。

旧 RPRF 保持 `rosys.profile/1` 输出及 Perfetto 格式。包或溢出间断切断调用，ISR 关系独立于普通调用。RPRF 对完整调度与 idle 的覆盖未知。CLOCK 拟合仅在同一已知连续段内应用，输出拟合系数、有效域和残差。包内容及实机生产者仍独立于本 O04 消费模型。

## 工程与传输

O05 通过 Project Profile 选择解析、实验和构建目录。工作台切换只在无运行采集或控制任务时接受，其他请求固定在接收时的项目上下文。终端以启动时 cwd 标识，留在服务端。MCP UI/AI 权限继续分离。

Measured、Simulation、Synthetic 和 Static Analysis 表示数据来源。Replay 表示消费方式。Demo 独立源通过相同生产 API、报告和渲染路径。RTT/SWD/UART 保留既有 CLI 和公共传输边界。下一阶段真实生产者可输出执行区间和采样记录，先验证时钟和覆盖率。
