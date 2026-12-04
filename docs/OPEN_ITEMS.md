# 未完成事项与待决问题

## 需要用户决定

1. **Git 初始化**：ROSys 仍不是 Git 仓库。若授权，执行 `git init -b main`，以 `snapshots/rosys_baseline_20261203/` 为首个提交、当前树为第二个提交，即可在 Git 中看到完整差异（我未自动提交）。
2. **O04 传输通道**：参考集成使用 SWD 可读邮箱（`rosys_prof_mailbox`），没有占用 RTT 通道，也没有新增 O01 组号。正式通道（RTT Up 1 或 O01 新组）需要与 O01 的带宽结论一起决定。
3. **共享 SRAM 划分**：`confirmed_partition` 仍为 null（4 种划分均可行）。确认 TCM_AXI_SHARED 选项字节后填入，O02 才会给出确认容量。
4. **机器人参数**：`LEGS_HIP_X=0.200`（待实物确认）与全部质量为估算值，O03 V3 需要称重/CAD/堵转测试数据。

## 未完成或有限实现

| 项 | 现状 | 原因 / 下一步 |
|---|---|---|
| 真实硬件验收 | 未执行 | 等待 O01 完成与授权（H01–H13） |
| O05 真实后端（cmake/OpenOCD/RTT TCP） | `RealBackend` 拒绝一切 | 按设计在硬件阶段实现；接口与状态机已就绪并已测 |
| O05 SDK 安装器（预览/确认/回滚） | 未实现 | 本轮只交付 SDK 与隔离集成补丁；安装器需要能写用户工程，风险高，留待授权后实现 |
| O05 registry/诊断字段 → schema 生成 | 未实现 | O01 生成器（`generate.py`）由 Codex 维护；ROSys 不应在 O01 进行中修改它 |
| 运行时动态启停采样组 | 未实现 | 当前协议（V1）不支持；须重新构建 |
| O03 实测关节运动 | 无数据 | 历史 capture 均未零位 |
| O03 V3 真实复现 | 不可辨识 | 见 `rosys/motion/simulate.py` `assess()` |
| O04 真实开销 / 500 Hz 影响 | 未测 | 仅宿主模拟与交叉编译体积（+2508 B text，+5552 B bss，开启时） |
| 工作台拖拽分屏自动化测试 | 未自动化 | 布局保存/恢复已测；拖拽为 dockview 内建交互 |
| Firefox / Safari | 未测 | |

## 已知风险

- dog_test 原工作树在本轮期间持续被 Codex 修改（S00 后又新增 7 个修改文件）。快照结论只对快照指纹有效。
- `build/isolated/dog_test_o04` 是 dog_test 提交 c9a21b4 的独立克隆（不含 Codex 未提交修改），仅用于交叉编译验证，可随时删除。
