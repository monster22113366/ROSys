# ROSys V2.1 架构及接口增量

现有 FastAPI、React、ECharts、Three.js 工作台继续使用。八个工作区与传输配置层保持原有分工，公共传输由工作台所选后端管理。O01 和 O04 分别使用各自的 JSON、解释器、代码生成器和分析语义。CMake 从已经部署的模块独立生成 C/H。O04 C 产物只用于验证编译链接链路。

## 状态的生命周期

`Workbench` 的会话内状态以项目 Profile 路径为根键，按工作区、数据源和视图细分。`WorkspaceScope` 允许视图卸载，图表、选择和时间窗保存在同一标签的会话内存中。工程路径切换恢复各工程上次访问的工作区。实时采集由后端 Pipeline 控制，O01 读入缓存在工作台 CaptureFeed。图表暂停只冻结渲染截止时间。空间工作区隐藏时可以停止实时位姿订阅，重新显示时保持模式、最新已接收姿态和场景设定，继续接收新帧。回放和实时轨迹只使用有效姿态样本。

刷新浏览器会重置会话内分析状态。明确保存的信号布局按项目保存在本地。终端 PTY 的生命周期由服务端管理，前端刷新通过会话 ID 重连，服务关闭时释放进程。实验改名、移除、所有权写到工作台项目数据目录的独立账本。工程配置、源文件夹、实验索引和持久终端分别管理。

## 数据路径

- O01 传入包经 V1 Schema 校验、正式解码及 CSV 归档。线上历史序列默认使用设备 µs 查询。对照实验可使用 `relative=true`，将同一个相对实验窗口映射到各自设备时间。统计计算先于绘图降采样。离线 HTML 嵌入全部实际归档列，按显示分辨率保留极值、端点和部分数据间隙。
- O02 的 `memory.json` 来自 ELF/MAP 和物理区域清单。工作台报告预览调用同一个 `MemoryViews`。独立报告使用内嵌模板和原有 CSP，保留运行地址 VMA 与加载地址 LMA 口径。
- O03 的回放和实时位姿经过同一个 Renderer。已有五连杆模型继续用既有运动学；刚体映射允许实际和目标由不同信号组驱动，单位为 rad 或 deg。局部追踪点经节点四元数旋转再平移到世界坐标。
- O04 解析 `rosys.execution/1` 后保留真实单核互斥区间。区间左闭右开，输入缺失补 Unknown。容量为空的内存池保留原始字节峰值。CPU 宏观图按时间像素分桶，每个桶按实际忙闲未知时长绘制。微观图展示原始区间。Perfetto 导出用同一组互斥区间，包含相对原点、实验与构建。旧 RPRF 只有插桩区间，因此工作台显示 CPU 执行覆盖未知。

## 接口索引

路由前缀为 `/api/v1`。UI 启动令牌和 AI 令牌独立。工程调用发送当前 Profile 指纹。变更接口要求工作台认证。

| 接口 | 作用 |
| --- | --- |
| `GET /telemetry/{name}/series`、`GET /telemetry/{name}/report` | 时间窗统计和离线分析所需列数据 |
| `POST /telemetry/{name}/reanalyze` | 从已保存原始包重新解码、归档 |
| `GET /memory/{name}` | O02 工作台及报告预览共用的数据 |
| `GET/PUT /motion/config?alternate=...` | 读取与校验保存项目模型或刚体模型 |
| `GET /motion/scene`、`GET /motion/{name}`、`WS /live` | 模型、归档回放和实时两用位姿 |
| `GET /analysis/{name}/profile`、`GET /analysis/{name}/perfetto` | 性能统计与当前实验的 CPU 独占轨导出 |
| `GET /project/directories`、`GET /project/scan-directory`、`POST /project/register` | 本地目录浏览、只读扫描和外部工程注册 |
| `GET /deployment/preview`、`POST /deployment/{action}` | 模块选择、计划校验、应用、构建矩阵和回滚 |
| `POST /experiments/rename`、`POST /experiments/remove` | 使用稳定 kind/name 操作显示名、移除与归属删除 |
| `GET /export/{kind}/{name}` | 文件与逐项 SHA-256 清单生成 ZIP |
| `GET /ai/tools`、`POST /ai/query`、`POST /ai/propose` | AI 工具状态、只读请求、提出操作申请 |
| `GET /ai/proposals`、`POST /ai/proposals/{id}/{decision}` | 当前工程提议、状态及工作台确认 |

外部目录浏览受用户主目录和本地注册范围约束。外部工程注册写工作台侧 Profile，读取外部构建产物。当前自动接入写入要求注册范围内的隔离工程具备明确的 CMake 标记和 C 接入点。项目终端与宿主用户具有相同的本机权限，AI 令牌无法访问终端或直接执行审批操作。
