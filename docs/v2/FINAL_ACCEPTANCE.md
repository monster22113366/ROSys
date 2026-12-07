# 最终验收状态

41 项离线回归全部通过。当前为 ROSys 2.0 离线候选版，G3 由用户按 [UI_ACCEPTANCE.md](UI_ACCEPTANCE.md) 执行。操作入口为 `bash scripts/start-v2`。交付包保留源码、预构建前端、独立依赖、测试、截图、ARM 链接证据与 SHA-256 清单。

真实 MCU 测量、SWD/RTT/UART 现场联调、插桩开销、采集时钟校准、真实控制周期和长期稳定性标为 NOT-TESTED。O04 工程接入中的 C/H 实现是最小编译链接探针。真实生产者可在后续阶段按 [ARCHITECTURE_AND_CONTRACTS.md](ARCHITECTURE_AND_CONTRACTS.md) 提供上下文事件、明确 idle、丢帧范围、内存池采样和周期实例，先验证单核区间和时钟覆盖。

开发候选版保留在 `dot/rosys-repair` 工作树，未合并或发布，未执行正式工程构建、设备访问、烧录或复位。等待 G3 后再确认发布路线。正式 ROSys 当前缺 Git 元数据，版本发布应另行确认源码来源及备份策略。

隔离工程部署采用显式 CMake 钩子。工作台是本机受控应用，PTY 属于本机 Shell。目录打开依赖本机桌面与 xdg-open。报告本身及工具链验证不需要桌面目录打开操作。
