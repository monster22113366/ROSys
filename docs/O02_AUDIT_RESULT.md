# O02 审核复核与修复记录（S02）

基线为 `snapshots/rosys_baseline_20261203/`（修复前源码），验收证据位于 `evidence/S02/run/`（`summary.json` 及逐步 `.log`）。模型版本从 `rosys.memory/1` 升级为 `rosys.memory/2`。v1 报告会以“不兼容，请重新分析”拒绝，不做静默迁移。

状态说明：**已确认-已修复**表示问题在基线源码中确实存在、已经修复并有测试覆盖；**条件风险-已加固**表示基线中没有实际触发，但已补上防护和测试；**已修复项-已验证**表示基线已经修复，本轮只做验证。

| ID | 结论 | 修复位置 | 测试 / 证据 |
|---|---|---|---|
| A01 | 已确认-已修复：CLI `--root` 原先相对配置目录解析；配置缺少类型校验；并发构建无法检测 | `rosys/adapters/project.py`：路径规则写入文档；`validate_config`；读取后 `ensure_unchanged` 两次（读完以及分析结束）；ELF/MAP mtime 差超过 120 s 时警告；`link_dir` 可配置 | `InputsAndOutputs.test_paths_and_overrides`、`test_concurrent_rebuild_detected`、`test_compile_db` |
| A02 | 已确认-已修复：原先接受 ET_DYN 且不检查架构 | `adapters/elf.py` `SUPPORTED`：只接受 ELF32 LE EM_ARM ET_EXEC | `ElfAdapter.test_rejects_unsupported_elf`（ET_REL、宿主 ELF64、截断头） |
| A03 | 已确认-已修复：LMA 未知的 Section 在 image 统计中被静默略去 | `image` 字段取值 loaded/nobits/unknown/none；unknown 时产生 `image-unknown` error，`complete=false` | `test_truncated`、`test_lma_mapping_matches_objdump`、`test_unknown_lma_is_not_zero` |
| A04 | 已确认-已修复：`$t/$d`、ABS、UNDEF 原先混入浏览和反查 | `classify_symbol` + `locatable`；新增 `symbol_union`/`symbol_sum`，别名不重复计字节；检测多个符号表 | `test_symbol_classes`、`test_symbol_owner_and_union` |
| A05 | 已确认-已修复：真实 MAP 有 99 行未解释文本 | `gnu_map.py` 解析归档引用（47 条）、COMMON 块、`[!provide]`、`OUTPUT()`；每行保留 `raw`；未解释行按影响分类。**真实快照：99 → 3 行，3 行均为 `/DISCARD/` 输入模式（不影响统计）**；布局区出现未知行时给出 warning | `MapParser.*`、`evidence/S02/verify_real_snapshot.json` |
| A06 | 已确认-已修复：任意尾部文本被当作 object（真实 MAP 中有 4 处 “linker stubs”） | `classify_owner`：识别 object、archive(member)、LTO、linker 和 unknown | `test_owner_evidence` |
| A07 | 已确认-已修复：同名 Section 会互相覆盖；原先未区分“布局一致”与“身份已证实” | `memory/reconcile.py`：按 ELF 索引 + (名称, VMA, 大小) 唯一匹配，一行 MAP 只能匹配一次；输出 `identity.status=layout-consistent, proven=false` | `Reconcile.*`：同布局不同内容的两次真实链接、历史错配、重复名 |
| A08 | 条件风险-已加固 | `memory/attribution.py`：逐 Section 检查字节守恒（违反时抛 RuntimeError）；unknown 细分为 contested/uncovered；同 owner 重叠记 info；部分预留证据缺失记 warning | `Accounting.test_byte_conservation_per_section` 等 5 项 |
| A09 | 已确认-已修复：反向区间原先被静默过滤 | `intervals.py`：反向区间抛异常，非整数抛 TypeError；新增 `subtract`/`length` | `Intervals.*`（300 组随机输入与位图独立对照） |
| A10 | 已确认-已修复：已确认容量越界原先不报错；未确认时只按各自 max 判断 | `regions.py`：`over_capacity` + error；`feasibility()` 对共享池做联合可行性检查 | `test_joint_feasibility`（ITCM 150 KiB 与 AXI 300 KiB 各自都在 max 内，但无共同可行划分） |
| A11 | 已确认-已修复：声明仅按起始地址匹配 | 按区间重叠匹配；跨界声明裁剪后记 warning；无匹配记 warning | `test_declaration_crossing` |
| A12 | 已确认-已修复（语义） | 字段语义写入 `regions.py` 文档；`unallocated` 明确为“声明内、可保证容量内的静态未分配”，不是运行时可用 | `test_images_nobits_and_load_gaps`；独立 oracle 对照 |
| A13 | 已确认-已修复：芯片 JSON 原先缺少一致性校验 | `validate_chip`：选项合计 = 固定量 + 池、窗口不重叠、容量为正整数；物理总量 1626112 B | `test_chip_validation`、`test_partition_and_capacity` |
| A14 | 已确认-已修复：跨 part 的同 owner 符号原先被判为 unknown | 符号覆盖的所有 part 都属于同一 owner 时归属该 owner；越界符号诊断；链接脚本符号（如 `_estack`）不可定位，记 info | `test_symbol_owner_and_union`；真实快照 `_estack` |
| A15 | 已确认-已修复：零尺寸 Section 被当作覆盖匹配 | `lookup` 返回 `sections` 与 `section_markers`，并带 `exact` 标记；只有 locatable 符号参与 | `Queries.test_lookup_semantics`；**Python/TS 一致**：`lookup_expected.json` 由 Python 生成，`frontend/tests/memory.test.ts` 逐项对照 |
| A16 | 已确认-已修复：模块身份原先缺少 archive/member | 身份为 (kind, source, archive, member, object) | `test_module_identity` |
| A17 | 已确认-已修复 | 局部符号无 owner 时 `pairable=false`，标为 ambiguous-group；`diff_report` 增加 `compatibility`（芯片、划分、完整性）；diff 按层级排序 | `test_diff_and_ambiguity` |
| A18 | 已确认-已修复：原先只校验版本 | `rosys/assets/contracts/memory.contract.json` 作为唯一契约，`rosys/contract.py` 与 `frontend/src/shared/contract.ts` 各自解释同一文件 | `Contract.*`；TS 契约测试 |
| A19 | 已确认-已修复 | `cli.py`：退出码 0/2/3/70；`--json` 时错误以 JSON 输出到 stderr；常见输入错误不输出 traceback；`analyze --json` 只在给出 `--out` 时写报告 | `Cli.test_four_commands_and_errors` |
| A20 | 已确认-已修复：`--out` 为符号链接时原先写到链接目标；NaN 原先会写出 | 拒绝符号链接输出；先渲染再落盘，`fsync` 后 rename；严格 JSON | `test_output_boundary_and_atomicity` |
| A21 | 已确认-已修复：Write 工具曾把 `<` 还原成原字符，导致转义失效，回归测试发现 | 转义改用码点生成 `HTML_ESCAPES`；CSP 用 sha256 锁定脚本，`connect-src 'none'` | `test_report_escaping`；Chrome：恶意符号名按文本显示、零 CSP 违规、零额外请求 |
| A22 | 已修复项-已验证：基线源码已改为 `select('地址布局')` | — | Chrome：六个导航入口逐一验证 `<h1>` |
| A23 | 已确认-已修复 | `Layout.tsx`：分轨显示重叠、最小 3px、未确认容量斜纹、缩放与平移有界、地址校验 | Chrome 步骤 4–7 |
| A24 | 已确认-已修复 | `Symbols.tsx`：地址列和区域列随 VMA/LMA 切换；反查复用 `model.lookup`；过滤掉选中项时清除选择 | Chrome 步骤 8–10 |
| A25 | 已确认-已修复 | 模块精确身份过滤；“未知归属”节点；字节守恒展示；符号 Treemap 注明面积非物理占用 | Chrome：守恒、叶节点精确联动 |
| A26 | 已确认-已修复 | `model.diffIndex` 与 Python `diff_changes` 算法一致，golden 全等对照；基线经契约校验 | TS `diff matches Python`；Chrome 不同基线、坏 JSON |
| A27 | 已确认-已修复 | `partitionLabel` 按芯片顺序给出显式名称；显示容量状态、可行性、身份和诊断级别 | TS `explicit partition labels` |
| A28 | 已确认-已修复 | `Grid`：空结果提示、方向键/Enter、行集合变化时重置页码、显示选中行 | Chrome 分页 |
| A29 | 已确认-已修复 | `package-lock.json`；`scripts/node-env` 使用项目内 Node 24.11.1；`npm run build` 连续两次哈希一致 | `o02-build-hash-1/2` |
| A30 | 已确认-已修复：原 oracle 与生产共用 `parse_map`/`assemble` | `tests/independent.py`：binutils + 链接脚本 MEMORY + 字节位图，不复用生产代码；`verify_real` 默认用它对照生产 API | `o02-verify-real`：真实快照 0 处不一致 |
| A31 | 已确认-已修复：原先 1 项 skip | 41 项、0 skip；缺少模板时失败而不是跳过 | `o02-unittest` |
| A32 | 已确认-已修复：CDP 无超时，导航前就 evaluate（基线中复现失败） | `tests/cdp.mjs`：所有调用和等待都有上限，强制清理；`browser.mjs` 共 17 步实质操作 | `o02-chrome-*` |
| A33 | 已重构（按职责） | `core.py` 拆分为 `reconcile.py`、`attribution.py`、`regions.py`、`contract.py`；公开 API `analyze/diff/lookup/read_report/summary/write_report` 保留，新增 `diff_report` | 全部回归 |

## 真实快照结论（不是通用断言）

ELF `9d1898cd…857d`，MAP `88bc31dd…dd77`：FLASH Section 并集 77360 B，含 PT_LOAD 占用 77368 B，声明内静态未分配 971208 B；DTCMRAM 并集 27424 B，其中预留 1536 B，未分配 103648 B；4 种共享划分都可行；身份为 layout-consistent（未证实为同一构建）。独立 oracle 计算的模块字节为 103045 B，与生产结果一致。

## 已知限制

- GNU MAP 不含构建身份，因此 `identity.proven` 恒为 false。
- `os.rename` 在 Linux 上可以覆盖“检查之后才出现的空目录”。已有事前检查，但无法排除这个竞态（Python 标准库不提供 `RENAME_NOREPLACE`）。
- 跨语言 diff 排序：Python 按码点、TS 按 UTF-16 码元排序，含非 BMP 字符的键时顺序可能不同。
