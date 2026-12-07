# 隔离工程接入与回滚

启动后切换到 `ROSys_Integration_Test`。从工程管理进入模块状态，核对只读扫描发现的 CMakeLists、memory.ld 及可选构建产物。进入接入预览，点击「扫描并预览部署」。查看路径、SHA-256、版本、冲突和 CMake diff，再点击「应用预览计划」和「确认执行」。

支持目标在 CMakeLists 中明确声明 `# ROSYS_OBSERVATION_TARGET controller`，并提供 `app_ctrl.c` 与 `app_config.h` 接入点。预览指出缺失条件和既有 `tools/telemetry`。保留成熟工程的原目录，在 Project Profile 配置其 schema 和工具入口。隔离夹具的部署生成 `tools/rosys/telemetry`、独立 O04 JSON/Python 和 `observe.cmake`。C/H 生成至 `build/observed/rosys_generated`。O04 夹具仅写入最后访问的 zone，供编译链接验证。

点击「验证 ARM 构建」并确认。结果日志应显示 GNU ARM 13.2.1、EM_ARM、`controller.elf`、`controller.map` 和生成文件。开启构建 text 为 468 B，bss 为 16,316 B。关闭构建 text 为 100 B，bss 为 16,128 B。关闭构建中 `telemetry_encode`、`rosys_execution_probe` 均消失。以上数字为隔离夹具的静态链接计量。

再次应用应报告无变更。回滚前校验全部归属哈希，恢复原始 CMake 并移除归属文件。构建产物保留用于核验。若用户编辑已部署文件，回滚拒绝覆盖，先恢复对应部署版本。生成配置错误可修正后重新验证。自动化覆盖名称/目录约束、配置类型、冲突、重复部署、生成失败、恢复、关闭构建和回滚。

```bash
.venv-v2/bin/python -m unittest -v tests.test_v2.ProjectChecks
bash scripts/verify-sdk-arm evidence/v2/sdk-arm
```
