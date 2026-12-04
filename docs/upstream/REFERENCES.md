# ROSys 上游参考源码调研 (Upstream References)

- 调研日期：2026-12-03。所有源码均以 shallow + sparse clone（或 gitweb / raw 单文件）方式放在 `/home/monster/Projects/ROSys/.upstream/<name>/`，**未执行任何构建脚本、安装器或上游代码**；本文中的代码片段仅为证据摘录（≤15 行），行号对应所列 tag。
- `commit` 字段是 `git rev-parse HEAD`（检出 tag 后的 commit，而不是 annotated tag 对象 SHA）；binutils 取自 `git ls-remote` 的 peeled `^{}` 条目。
- 依赖版本规则：npm / PyPI 版本取 **发布时间 ≤ 2026-11-19（≥2 周）** 的最新稳定版。仅作参考阅读（不作依赖）的源码 tag 可能新于 2 周，已注明。
- 机器可读版本：[`references.json`](./references.json)。

## 汇总

| # | 上游 | Tag | Commit | License (SPDX) | 状态 | ROSys 决策 |
|---|------|-----|--------|----------------|------|------------|
| 1 | google/bloaty | v1.1 | 87082741b1cc0a97cd84bd17cd4ee41d70a42fc6 | Apache-2.0 | read | 复用原理（不依赖） |
| 2 | espressif/esp-idf-size | v2.3.2 | b438ecbf2c9bce33ce79ced9f9125abc98d6914e | Apache-2.0 | read | 复用原理（不依赖、不移植 ESP32 部分） |
| 3 | eliben/pyelftools | v0.33 | 52ce435186022bd6b32012a998931fe86c985ec8 | Unlicense（内含 construct: MIT） | read | 保留依赖 `pyelftools==0.33`；保留手写 PT_LOAD 映射，`section_in_segment` 只作交叉校验 |
| 4 | GNU binutils (ld) | binutils-2_47 | 6ce87bbc521cf46eaee9a1f7ef61cee2cdfb3e32 | GPL-3.0-or-later | read（GitHub 镜像 BLOCKED，改用 sourceware） | 只复用格式知识，严禁拷贝代码 |
| 5 | google-deepmind/mujoco | 4.0.1 | 4ed093a9f06b170bd1564942fa37e1bb907d93e3 | Apache-2.0 | read（文档） | 可选依赖（仅后端、可选 extra），闭链需注意 |
| 6 | meshcat-dev/meshcat + meshcat-python | v0.1.0 / v0.3.2 | add5031e… / 0ab60009… | MIT | read | 拒绝依赖，复用 "path + 4x4 matrix" 命令模型；前端直接用 three |
| 7 | facontidavide/PlotJuggler | 4.2.0（及 3.15.0 单文件） | bca28a7aadca75beed138bb3c2cc27184a65fea4 | MPL-2.0 | read | 复用原理（原始数据与显示降采样分离、单一 tracker 时钟） |
| 8 | google/perfetto | v59.1 | 1e9c61e9844affd7dccd3d42d9ea9f3a3d10cf6d | Apache-2.0 | read | 导出格式采用 Chrome JSON Trace Event；`perfetto` PyPI 仅作测试期可选校验器 |
| 9 | wolfpld/tracy | v0.15.0 | f2a4f2529e7e71844c9e434b877770a21ecf7587 | BSD-3-Clause | read | 复用原理（时间戳差分编码、srcloc 指针、分辨率校准），拒绝移植 |
| 10 | SEGGER SystemView（target 源码） | V4.12.0 | 92ca7a810c5765ba64911919acd511c61b6b083f | BSD-1-Clause（仅 target 源码；PC 端软件为专有） | read | 复用原理（ID 分段、varint、时间戳 delta、溢出包），不拷贝代码 |
| 11 | eclipse-theia/theia, microsoft/vscode | v1.77.1 / 1.149.0 | b08c0aa7… / fd90a6de… | EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0 / MIT | read | 复用原则，不移植 |
| 12 | mathuo/dockview | v8.9.1 | 17934b95b9595e4a448c12079d5beb5623316a26 | MIT（`dockview-enterprise` 为专有，勿用） | read | 可采用 `dockview-react@8.9.1`（MIT） |
| 13 | xtermjs/xterm.js | 6.0.0 | f447274f430fd22513f6adbf9862d19524471c04 | MIT | read | 采用 `@xterm/xterm@6.0.0` + `@xterm/addon-fit@0.11.0`；attach addon 可用但 resize 需另设通道 |
| 14 | 其他 npm / PyPI 版本 + echarts 5.6.0 lttb | echarts 5.6.0 | fe42bc1ea3a8d2ef7864cfe303de34f480149d09 | 见下表 | read | 见第 14 节 |

---

## 1. google/bloaty

- URL: https://github.com/google/bloaty
- Tag: `v1.1`（仓库仅有 `v1.0`、`v1.1` 两个 tag；v1.1 提交日期 2020-05-23，较旧。`main` HEAD 为 `ccb49b0be3d5bc0dd156bcf16f1515726c395ec5`，未读）
- Commit: `87082741b1cc0a97cd84bd17cd4ee41d70a42fc6`
- License: Apache-2.0（`LICENSE` 首行 "Apache License Version 2.0, January 2004"）
- 已读文件：`src/range_map.h`、`src/range_map.cc`、`src/bloaty.cc`、`src/elf.cc`、`LICENSE`

### 发现

**(a) RangeMap 的不变量：区间互不重叠，先写者胜（first-writer-wins）。** 重叠部分不会被重新归属，而是"跳过已有映射"，只在空洞（gap）中插入新条目：

`src/range_map.h:15-19`
```cpp
// RagneMap maps
//
//   [uint64_t, uint64_t) -> std::string, [optional other range base]
//
// where ranges must be non-overlapping.
```

`src/range_map.cc:211-230`（AddDualRange 主循环）
```cpp
    // Advance past existing entries that intersect this range until we find a
    // gap.
    while (addr < end && !IterIsEnd(it) && EntryContains(it, addr)) {
      ...
      MaybeSetLabel(it, label, addr, end - addr);
      addr = RangeEndUnknownLimit(it, addr);
      ++it;
    }
    ...
    // We found a gap and need to create an entry.  Need to make sure the new
    // entry doesn't extend into a range that was previously defined.
    uint64_t this_end = end;
    if (it != mappings_.end() && end > it->first) {
      ...
      this_end = std::min(end, it->first);
```
`MaybeSetLabel` 只在已有条目大小为 `kUnknownSize` 时才更新其大小，否则打印 `"  skipping existing mapping"`（`range_map.cc:176`）。因此**归属由数据源的添加顺序决定**：更精确的数据源（符号）先加，粗粒度（section/segment）后加，最后用 catch-all 填满。

**(b) 未知字节 → `[Unmapped]`；守恒通过"最后兜底 + 断言"保证。** 每个数据源处理完后都调用 `AddCatchAll`（`elf.cc:1358`），先按 section 名 `[section X]`、segment、`[ELF Headers]` 填充，最后把**整个文件**作为 `[Unmapped]` 加入；因为先写者胜，`[Unmapped]` 只会落在此前没有被任何人认领的空洞上：

`src/elf.cc:1248-1267`
```cpp
void AddCatchAll(RangeSink* sink) {
  // The last-line fallback to make sure we cover the entire VM space.
  if (sink->data_source() != DataSource::kSegments) {
    DoReadELFSections(sink, kReportByEscapedSectionName);
  }
  DoReadELFSegments(sink, kReportByEscapedSegmentName);
  ...
  // The last-line fallback to make sure we cover the entire file.
  sink->AddFileRange("elf_catchall", "[Unmapped]", sink->input_file().data());
}
```
`[section ...]` 标签生成于 `elf.cc:1111-1114`。随后 `bloaty.cc:1649-1653` 断言 rollup 的文件字节总和恰好等于输入文件大小：
```cpp
  // The ObjectFile implementation must guarantee this.
  int64_t filesize = rollup->file_total() +
      rollup->filtered_file_total() - filesize_before;
  (void)filesize;
  assert(filesize == file->file_data().data().size());
```
多级（多数据源）rollup 时，`RangeMap::ComputeRollup` 要求所有 map 覆盖**完全相同的域**，否则抛错（`range_map.h:276`："All input maps must cover exactly the same domain."；`range_map.h:350`："Error, gap between ranges (%s) and (%s) fails to cover base range"）。

**(c) diff 语义：按标签树逐节点相减（cur − base）。** `bloaty.cc:1743` 调用 `rollup.Subtract(base)`；`Subtract` 递归处理子节点，base 中有而 cur 中没有的标签会被新建为 0 后再减（得到负值）：

`src/bloaty.cc:357-368`
```cpp
  // Subtract the values in "other" from this.
  void Subtract(const Rollup& other) {
    vm_total_ -= other.vm_total_;
    file_total_ -= other.file_total_;

    for (const auto& other_child : other.children_) {
      auto& child = children_[other_child.first];
      if (child.get() == NULL) {
        child.reset(new Rollup());
      }
      child->Subtract(*other_child.second);
    }
  }
```
即 diff 是**按标签名匹配**，不是按地址匹配；符号改名会表现为一增一减。

### 不能迁移到 STM32 物理内存容量的部分
- bloaty 只有两个域：**文件偏移（file）**和**虚拟地址（VM）**。它的守恒断言是"文件字节总数 == 文件大小"，这与"Flash/RAM 容量占用"不是一回事：ELF 中的 `.debug_*`、符号表、section header 占文件字节但不占 MCU 存储；`.bss`/`._user_heap_stack` 不占文件但占 RAM。
- STM32 需要**第三个域：LMA（load address）**。`.data` 同时占 Flash（LMA，p_paddr）和 RAM（VMA），bloaty 的 VM 域只统计 VMA，会漏算 `.data` 的 Flash 副本。
- STM32H723 存在多个物理 RAM 区（DTCM/AXI SRAM/SRAM1-4/ITCM 等），容量计算应按链接脚本 MEMORY 区（map 文件 `Memory Configuration`）而不是 ELF 文件。
- 先写者胜的重叠规则适合"字节归因"；但同一物理地址经由不同总线别名（如 ITCM/DTCM 别名）时需另行去重（参考第 2 节 esp-idf-size 的 DIRAM 处理）。

### ROSys 决策：**复用原理（reuse principle）**，不引入依赖
复用：(1) 互不重叠 interval map + 先写者胜 + 最后 `[Unmapped]` 兜底，保证每个字节恰好归属一次；(2) 对每个域做"总和 == 域大小"的守恒断言；(3) diff 按标签树相减并允许负值。适用限制：需扩展为 file / VMA / LMA 三域并以 MEMORY 区为容量基准。

---

## 2. espressif/esp-idf-size

- URL: https://github.com/espressif/esp-idf-size
- Tag: `v2.3.2`（PyPI 2026-10-01 发布；`v2.4.0` 为 2026-11-30，未满 2 周，不选）
- Commit: `b438ecbf2c9bce33ce79ced9f9125abc98d6914e`
- License: Apache-2.0（`LICENSE` + 文件头 `SPDX-License-Identifier: Apache-2.0`）
- 已读文件：`esp_idf_size/mapfile.py`（全文）、`esp_idf_size/memorymap.py`（`_split_memory_regions`、`_filter_map_sections`、`_get_memory_types`、`_get_mem_type_size`、`diff`）、`esp_idf_size/chip_info/esp32s3.yaml`
- 注意：`mapfile.py:7` 依赖 `esp_pylib.errors`（另一个 Espressif 包）。

### Map 解析要点（mapfile.py）

- **分段定位**：`Memory Configuration`（`_get_memory_regions`，`mapfile.py:38-81`，每行 3 或 4 列：`name origin length [attrs]`，`*default*` 也会被读入，后在 `memorymap.py:858` 过滤）→ `Linker script and memory map`（`_get_sections`）→ `Cross Reference Table`。
- **Discarded input sections**：没有专门处理。该块位于 `Memory Configuration` 之前（见第 4 节 `lang_map`），解析器在 `_get_sections` 中直到遇到 `Linker script and memory map` 才开始（`mapfile.py:229-232`），所以它被**隐式跳过**。
- **LOAD 行**：不以 `.` 开头，被忽略；仅用于 make 旧版目标探测 `RE_TARGET_MAKE = re.compile(r'^LOAD .*?/xtensa-(esp[^-]+)-elf/')`（`mapfile.py:89`）。
- **输出 section 名换行**（名字 ≥ 15 字符时 ld 把地址/长度放到下一行）：

`mapfile.py:345-368`
```python
                # 2. Section name on a single line, followed by address and length on a new line.
                #    LD is splitting output section info on two lines if the output section name
                #    exceeds 16 characters.
                ...
                split = line.split()
                if len(split) == 1:
                    output_section['name'] = split[0]
                elif len(split) == 3:
                    output_section['name'] = split[0]
                    output_section['address'] = int(split[1], 0)
                    output_section['size'] = int(split[2], 0)
```
- **输入 section**：只识别以 `.` 或 `COMMON` 开头的行（`mapfile.py:270`）；`split(maxsplit=3)` 以容忍含空格的归档路径；1 列时进入"续行"模式，下一行 `split(maxsplit=2)` 取地址/大小/对象（`mapfile.py:299-311`）。
- **archive(member)**：`mapfile.py:124-132` 以第一个 `(` 切分，最后一个字符视为 `)`；无括号的直接链接对象归入 `'(exe)'`。
- **`*fill*`**：`mapfile.py:313-328`，**严格要求 3 列**，否则抛 `MapFileException`：
```python
                    elif line.startswith('*fill*'):
                        split = line.split()
                        if len(split) != 3:
                            raise MapFileException(
                                f'unexpected "*fill*" line "{line}" at line {ln + 1} '
```
  填充字节累加到当前输入 section 的 `fill`；若 `*fill*` 地址等于当前输入 section 地址，则把该 section 大小置 0（`mapfile.py:322-326`）。**风险**：ld 在使用 `FILL()`/`=fillexp` 时会在 `*fill*` 行尾追加填充模式字节（见第 4 节 `print_padding_statement`），此时有 4 列，esp-idf-size 会直接报错；ROSys 解析器必须接受 3 或 4 列。
- **显式数据 `BYTE/SHORT/LONG/QUAD/SQUAD`**：计入前一个输入 section 的 `fill`（`mapfile.py:330-337`）。
- **同地址多输入 section**（-Og + `-ffunction-sections` 时出现）：后一个出现时把前一个大小置 0（`mapfile.py:200-204`）；地址超出输出 section 范围的输入 section 大小置 0（`mapfile.py:190-197`）。
- **自检**：`_validate_sections`（`mapfile.py:385-405`）检查每个非零输入 section 是否恰好接在前一个 `address + size + fill` 之后，否则报"parser error"。这是一种可直接复用的**连续性守恒校验**。

### 重叠内存类型（DIRAM）

`chip_info/esp32s3.yaml:8-12` 用 `primary_address` / `secondary_address` 描述同一块 SRAM 的数据总线与指令总线两个视图：
```yaml
DRAM_1:
  primary_address: 0x3FC88000
  length: 0x8000 + 6 * 0x10000
  secondary_address: 0x40378000
  name: DIRAM
```
`_split_memory_regions`（`memorymap.py:867-929`）把每个链接器 MEMORY 区按内存类型窗口切分（主地址或次地址落入即归属，**第一个匹配者胜**；yaml 注释明确要求 EXT_RAM 条目排在 flash 之后）。`_get_mem_type_size`（`memorymap.py:1461-1507`）去重两种情况：(1) 相距恰好 `|primary-secondary|` 且长度相同的区视为同一内存的别名，跳过；(2) 同一窗口内互相重叠的区只计并集：
```python
    for mem_reg in sorted(mem_regs_accounted, key=lambda reg: reg['origin']):
        start = mem_reg['origin']
        end = start + mem_reg['length']
        if covered_end is not None:
            start = max(start, covered_end)
            end = max(end, covered_end)
        size += end - start
        covered_end = end
```
此外 `_filter_map_sections`（`memorymap.py:932-978`）丢弃名字以 `dummy`/`reserved_for_iram` 结尾的 NOLOAD 占位段（防止 IRAM/DRAM 重叠部分被重复计数）、以 `noload` 结尾的段，以及不在 ELF `SHF_ALLOC` section 集合中的段。

### diff 语义
`memorymap.diff()`（`memorymap.py:294-420`）先把 ref 中独有的条目深拷贝并入 cur（并集），然后在 memory type → section → archive → object file → symbol 五级分别计算 `size_diff = cur - ref`；仅在 ref 中存在的条目 `size = 0`、`size_diff = -ref`。与 bloaty 一样是**按名字匹配**。

### 必须不移植的 ESP32 专属部分
- `chip_info/*.yaml` 的地址窗口、DIRAM/RTC/EXT_RAM 语义、`EXT_RAM_SECTION_NAMES`、`dummy`/`reserved_for_iram`/`noload` 命名约定、`IDF_TARGET_` / `xtensa-esp*` 目标探测。
- `_get_memory_types` 用 **`eval()`** 计算 yaml 中的地址表达式（`memorymap.py:1446-1449`）——ROSys 不得照搬（安全问题），STM32 应直接读 map 文件 `Memory Configuration`。
- 无 ELF 时按 `.text/.data/.bss/...` 名字后缀过滤 section（`memorymap.py:966-971`）是 ESP-IDF 链接脚本约定。

### ROSys 决策：**复用原理**，不作依赖
复用：分段状态机、两行换行处理、`archive(member)` 切分、`*fill*`/显式数据归属、同地址输入段去重、连续性自检、别名/重叠 MEMORY 区并集去重、按名字的五级 diff。修正点：`*fill*` 接受 3 或 4 列；Discarded 块单独解析（可用于"被 GC 的代码"报告）；不使用 eval。

---

## 3. eliben/pyelftools

- URL: https://github.com/eliben/pyelftools
- Tag: `v0.33`（PyPI 0.33 发布于 2026-05-29，ROSys `pyproject.toml` 已固定 `pyelftools==0.33`）
- Commit: `52ce435186022bd6b32012a998931fe86c985ec8`
- License: Unlicense（`LICENSE`："This is free and unencumbered software released into the public domain … refer to <http://unlicense.org/>"）；内嵌 `elftools/construct/LICENSE` 为 MIT（"Copyright (C) 2009 Tomer Filiba, 2010-2011 Corbin Simpson"）。PyPI 元数据为 "Public domain"。
- 已读文件：`elftools/elf/segments.py`、`elftools/elf/sections.py`（`SymbolTableSection`）、`elftools/elf/elffile.py`（`__init__`、`_identify_file`、`_section_offset`/`_segment_offset`）、`LICENSE`、`elftools/construct/LICENSE`

### `Segment.section_in_segment` 精确逻辑（`segments.py:48-111`）
复刻 binutils `ELF_SECTION_IN_SEGMENT_STRICT`：
1. TLS 规则（`:62-71`）：`SHF_TLS` section 只能在 `PT_TLS`/`PT_GNU_RELRO`/`PT_LOAD` 中；非 TLS section 不能在 `PT_TLS`/`PT_PHDR` 中。
2. 非 `SHF_ALLOC` section 不属于 `PT_LOAD`/`PT_DYNAMIC`/`PT_GNU_EH_FRAME`/`PT_GNU_RELRO`/`PT_GNU_STACK`（`:74-77`）。
3. ALLOC section 做 **VMA** 包含检查（strict：空 section 不匹配段末尾）：

`segments.py:94-111`
```python
            if not (secaddr >= vaddr and
                    secaddr - vaddr + section['sh_size'] <= self['p_memsz'] and
                    (self['p_memsz'] == 0 or secaddr - vaddr <= self['p_memsz'] - 1)):
                return False

        # If we've come this far and it's a NOBITS section, it's in the segment
        if sectype == 'SHT_NOBITS':
            return True

        secoffset: int = section['sh_offset']
        poffset: int = self['p_offset']
        ...
        return (secoffset >= poffset and
                secoffset - poffset + section['sh_size'] <= self['p_filesz'] and
                (self['p_filesz'] == 0 or secoffset - poffset <= self['p_filesz'] - 1))
```
要点：**NOBITS 只检查 VMA（对 p_memsz），不检查文件偏移**；PROGBITS 再检查文件偏移对 p_filesz。**完全不看 `p_paddr`（LMA）**，返回值只是 bool。

### `SymbolTableSection`（`sections.py:188-222`）
构造时断言 `sh_entsize > 0` 且 `sh_size % sh_entsize == 0`；`num_symbols = sh_size // sh_entsize`；`get_symbol(n)` 从 `sh_offset + n*sh_entsize` 解析并用关联 strtab 取名。

### e_machine / elfclass 检查（`elffile.py`）
`_identify_file`（`:650-674`）只校验魔数、`EI_CLASS ∈ {1,2}`、`EI_DATA ∈ {1,2}`，否则抛 `ELFError`；`e_machine` 仅用于选择结构体变体（`create_advanced_structs(e_type, e_machine, EI_OSABI)`，`:97-100`），**不会拒绝任何架构**。`_section_offset`/`_segment_offset`（`:676-690`）在 `e_shentsize`/`e_phentsize` 过小时报错。⇒ "必须是 ELF32 / 小端 / EM_ARM / ET_EXEC" 这一限制须由 ROSys 自己检查（`rosys/adapters/elf.py` 中 `SUPPORTED` 已做）。

### 能否替代手写 PT_LOAD↔section 映射？
**不能完全替代。** ROSys `rosys/adapters/elf.py::_segment_candidates` 需要求出 section 的 **LMA = p_paddr + (sh_addr − p_vaddr)**，并要求 `sh_offset == p_offset + delta`（字节确实来自该段的文件镜像），用于计算 `.data` 等的 Flash 占用；`section_in_segment` 不提供 LMA，且对 NOBITS 和偏移的判定方式不同（它允许偏移落在段内任意处，不要求与 VMA delta 一致）。建议：保留手写映射；在测试中用 `section_in_segment` 作为**独立 oracle** 交叉校验（ALLOC 且非空 section 被判定在某 PT_LOAD 中时，手写映射也应找到唯一候选）。

### ROSys 决策：**保留为依赖**（`pyelftools==0.33`，Unlicense，纯 Python wheel `py3-none-any`），手写 LMA 映射保留。

---

## 4. GNU binutils — ld/ldlang.c map 文件格式

- URL: https://sourceware.org/git/binutils-gdb.git（gitweb blob_plain 单文件下载）
- **BLOCKED（镜像）**：`git ls-remote https://github.com/bminor/binutils-gdb.git` → `fatal: could not read Username for 'https://github.com': 没有那个设备或地址`（该 GitHub 地址不可访问）。已改用 sourceware 主仓库，未受影响。
- Tag: `binutils-2_47`（tag 提交日期 2026-07-26；`ld/NEWS` 首段为 "Changes in 2.47"）
- Commit: `6ce87bbc521cf46eaee9a1f7ef61cee2cdfb3e32`（`git ls-remote` peeled `refs/tags/binutils-2_47^{}`）
- License: GPL-3.0-or-later（`COPYING3`；`ldlang.c` 头注 "either version 3 of the License, or (at your option) any later version"）。**ROSys 只能复用格式知识，禁止拷贝代码。**
- 已读文件：`ld/ldlang.c`、`ld/ldlang.h`、`ld/ldmisc.c`（`%V`/`%W`/`%pB` 格式化）、`ld/NEWS`、`COPYING3`

### Map 文件结构（`lang_map`，`ldlang.c:2474-2545`）
顺序：`Discarded input sections`（仅当 `config.print_map_discarded`，否则打印 `There are no discarded input sections`）→ `Memory Configuration` → `Linker script and memory map` → 语句列表（LOAD、输出段、输入段、赋值、填充…）。

`ldlang.c:2507-2514`（Memory Configuration 表头与行格式）
```c
  minfo (_("\nMemory Configuration\n\n"));
  fprintf (config.map_file, "%-16s %-18s %-18s %s\n",
	   _("Name"), _("Origin"), _("Length"), _("Attributes"));

  for (m = lang_memory_region_list; m != NULL; m = m->next)
    {
      fprintf (config.map_file, "%-16s", m->name_list.name);
      ...
      fprintf (config.map_file, " 0x%-16s", buf);
```
属性可为空，或以 `!` 引出 not_flags（`:2522-2526`）→ 3 或 4 列。

### 关键行格式（解析器必须接受）
`SECTION_NAME_MAP_LENGTH` = 16（`ldlang.h:26`）。

**输出段**（`print_output_section_statement`，`ldlang.c:4961-4997`）：名字长度 ≥ 15 时换行，地址/大小在下一行；VMA≠LMA 时追加 `load address`：
```c
      minfo ("\n%s", output_section_statement->name);
      ...
	  len = strlen (output_section_statement->name);
	  if (len >= SECTION_NAME_MAP_LENGTH - 1)
	    {
	      print_nl ();
	      len = 0;
	    }
	  print_spaces (SECTION_NAME_MAP_LENGTH - len);

	  minfo ("0x%V %W", section->vma, TO_ADDR (section->size));

	  if (section->vma != section->lma)
	    minfo (_(" load address 0x%V"), section->lma);
```
⇒ 一行可能是 `NAME 0xVMA 0xSIZE` 或 `NAME 0xVMA 0xSIZE load address 0xLMA`（**5/6 列**，esp-idf-size 只接受 1 或 3 列，对 STM32 的 `.data` 行会报错）。

**输入段**（`print_input_section`，`ldlang.c:5209-5247`）：前导 1 个空格；`1+strlen(name) ≥ 15` 时换行；对象名用 `%pB`；被丢弃/排除的段地址取 `print_dot`，非 discarded 列表中的大小强制为 0；`(size before relaxing)` 另起一行：
```c
  minfo (" %s", i->name);

  len = 1 + strlen (i->name);
  if (len >= SECTION_NAME_MAP_LENGTH - 1)
    {
      print_nl ();
      len = 0;
    }
  print_spaces (SECTION_NAME_MAP_LENGTH - len);
  ...
  minfo ("0x%s %W %pB\n", buf, TO_ADDR (size), i->owner);

  if (size != i->rawsize && i->rawsize != 0)
    {
      ...
      minfo (_("%W (size before relaxing)\n"), TO_ADDR (i->rawsize));
```
`%pB`（`ldmisc.c:470-484`）：归档成员打印为 `archive(member)`（非 thin archive），`abfd == NULL` 时打印 `"<prog> generated"`（如 `ld generated`、`linker stubs` 类条目需兼容）。`%W`（`ldmisc.c:312-323`）：`0x` 前缀、无前导零、右对齐宽度 10。`%V`：`bfd_sprintf_vma` 全宽十六进制（ELF32 为 8 位）。

**填充**（`print_padding_statement`，`ldlang.c:5412-5438`）：
```c
  minfo (" *fill*");

  len = sizeof " *fill*" - 1;
  print_spaces (SECTION_NAME_MAP_LENGTH - len);
  ...
  minfo ("0x%V %W ", addr, TO_ADDR (s->size));

  if (s->fill->size != 0)
    {
      ...
	fprintf (config.map_file, "%02x", *p);
    }
```
默认填充为 `zero_fill`（size 0，`insert_pad`，`ldlang.c:5696-5723`），此时行为 ` *fill*  0xADDR 0xSIZE `（3 列+行尾空格）；使用 `FILL`/`=fillexp` 时追加十六进制模式 → **4 列**。

**FILL 语句**（`print_fill_statement`，`ldlang.c:5304-5312`）：` FILL mask 0x<hex>`。

**显式数据**（`print_data_statement`，`ldlang.c:5315-5368`）：16 空格缩进后 `0xADDR 0xSIZE NAME 0xVALUE [expr]`，NAME ∈ BYTE/SHORT/LONG/QUAD/SQUAD。

**LOAD 行**（`print_input_statement`，`ldlang.c:5091-5095`）：`LOAD <filename>`；另有 `START GROUP`/`END GROUP`（`:5548`）、`OUTPUT(<name> <target>)`（`:5635`）。

**Discarded input sections**：每项调用 `print_input_section(s, true)`，地址为 `print_dot`（通常 0x0），**保留原始大小**——可直接得到被 `--gc-sections` 移除的段大小。

### ROSys 决策：**复用格式知识（reject code reuse，GPL）**
解析器验收清单：① 段名换行（输出段 ≥15 字符、输入段 1+len ≥15）；② 输出段 `load address 0x...`；③ `*fill*` 3/4 列；④ `FILL mask`；⑤ BYTE/SHORT/LONG/QUAD/SQUAD；⑥ `archive(member)`、`ld generated`；⑦ `(size before relaxing)` 续行；⑧ Discarded 块单独解析；⑨ Memory Configuration 3/4 列（含 `*default*`）。

---

## 5. google-deepmind/mujoco

- URL: https://github.com/google-deepmind/mujoco
- Tag: `4.0.1`（2026-11-11；`4.1.0` 为 2026-12-01，未满 2 周）
- Commit: `4ed093a9f06b170bd1564942fa37e1bb907d93e3`
- License: Apache-2.0（`LICENSE`；PyPI `license_expression = Apache-2.0`）
- 已读文件：`doc/python.rst`、`doc/XMLreference.rst`（equality/connect）、`doc/computation/index.rst`（equality 约束）、`doc/programming/simulation.rst`、`LICENSE`。未读 `python/mujoco/*` 源码（仅文档）。

### 发现
- `MjModel` 无构造函数，只有 `from_xml_string` / `from_xml_path` / `from_binary_path`，可传 assets dict 作为虚拟文件系统（`python.rst:284-288`）：
```
The ``mujoco.MjModel`` class does not have a Python constructor. Instead, we provide three static factory functions
that create a new :ref:`mjModel` instance: ``mujoco.MjModel.from_xml_string``, ``mujoco.MjModel.from_xml_path``, and
``mujoco.MjModel.from_binary_path``. ...
```
- `MjData` 字段是对 C 内存的零拷贝视图，`mj_step` 原地修改，需要 `.copy()`（`python.rst:261-268`："if a local variable ``qpos_slice = data.qpos[3:8]`` is created and then :ref:`mj_step` is called, the values in ``qpos_slice`` will have been changed."）。
- `mj_step` 内部调用 `mj_forward` 再积分（`simulation.rst:172-178`）；`mj_forward` 对应连续时间动力学 `f(t,x,u)`（`simulation.rst:250-252`），**只根据当前 qpos 计算，不会把 qpos 投影到满足 equality 约束的位形**。
- `equality/connect`：在运动树之外定义一个球铰（`XMLreference.rst:4965-4980`）：
```
This element creates an equality constraint that connects two bodies at a point. The constraint effectively defines a
ball joint outside the kinematic tree. ...
- Using body1 and anchor (both required) and optionally body2. When using this specification, the constraint is assumed to be
  satisfied at the configuration in which the model is defined (``mjData.qpos0``).
- site1 and site2 (both required). ... the two sites will be pulled together by the constraint, regardless of their position in the default configuration.
```
- 官方对闭链的定位（`computation/index.rst:844-848`）："equality constraints can be used to create "loop joints" … The same can be done in MuJoCo but is not recommended -- because it leads to both slower and less accurate simulation"——约束是**软约束**（solref/solimp），由求解器在步进中逐步满足。

### PyPI 状态（https://pypi.org/pypi/mujoco/json）
- `mujoco 4.0.1`（2026-11-11，Apache-2.0，`requires_python >=3.11`）本身是 **`py3-none-any` 元包**，依赖 `mujoco-core==4.0.1`、`mujoco-studio==4.0.1`、`glfw`、`numpy`、`pyopengl`；`mujoco-studio` 又依赖 `mujoco-studio-wasm` 与 `websockets>=13`。
- 二进制 wheel 在 `mujoco-core 4.0.1`：存在 `mujoco_core-4.0.1-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl`（Python 3.12 Linux x86_64 ✅）。
- 3.x 最后一版 `3.17.0`（2026-10-22）仍是单包结构，含 `mujoco-3.17.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl`。

### ROSys 决策：**可选依赖（optional extra），仅后端**
建议若只需运动学/可视化求解，固定 `mujoco-core==4.0.1`（避免拉入 studio/glfw/pyopengl），或固定 `mujoco==3.17.0` 单包。闭链（四连杆腿）注意：`mj_forward` 不会使 connect 约束闭合，静态姿态显示需在关节角给定后 `mj_step` 若干步（加阻尼）或做显式 IK/投影；`body1+anchor` 形式要求 `qpos0` 时约束已满足。

---

## 6. meshcat-dev/meshcat 与 meshcat-python

- URL: https://github.com/meshcat-dev/meshcat ， https://github.com/meshcat-dev/meshcat-python
- Tags: meshcat `v0.1.0`（唯一 tag，2021-08-28；main HEAD `f9dd4ccd798fe1791a8e44e417880ae31312d9a2`）；meshcat-python `v0.3.2`（2021-11-07，PyPI 最新也是 0.3.2；main HEAD `785bc9d5ba6f8a8bb79ee8b25f523805946c1fbd`）
- Commits: `add5031e52abd0c521b42e8ec9aa3958bff8f7a2` / `0ab600097a5103f97cbe877694b23c4a0ecb459d`
- License: MIT（两个仓库 `LICENSE`/`LICENSE.txt`："Copyright (c) 2018 Robin Deits"）
- 已读文件：meshcat `src/index.js`、`package.json`、`LICENSE`；meshcat-python `src/meshcat/commands.py`、`visualizer.py`、`servers/zmqserver.py`、`LICENSE.txt`

### 架构
- 前端：three.js 场景树 + msgpack 命令；`package.json` 依赖 `"three": "0.122"`、`"msgpack-lite"`（v0.1.0 时点，three 已很旧）。浏览器通过 WebSocket（`binaryType = "arraybuffer"`）接收 msgpack 命令（`index.js:1061-1070`）。
- 后端：Python 进程 → **ZMQ** → `zmqserver` 子进程（tornado HTTP/WebSocket，`zmqserver.py:12-19,121,164`）→ 浏览器。`start_zmq_server_as_subprocess` 以 `sys.executable -m meshcat.servers.zmqserver` 起子进程（`:37-79`）。
- `set_transform` 协议：path + 列主序 4x4 矩阵：

`commands.py:34-45`
```python
class SetTransform:
    ...
    def lower(self):
        return {
            u"type": u"set_transform",
            u"path": self.path.lower(),
            u"matrix": list(self.matrix.T.flatten())
        }
```
`index.js:379-383`
```js
    set_transform(matrix) {
        let mat = new THREE.Matrix4();
        mat.fromArray(matrix);
        mat.decompose(this.object.position, this.object.quaternion, this.object.scale);
    }
```

### 采用 vs. 直接用 three.js（离线单文件 React 应用）
- meshcat 需要 ZMQ + tornado 服务器进程与 WebSocket，不适合"离线单文件"；前端不是 npm 包形态的 React 组件，three 版本固定在 0.122，维护停滞（tag 停在 2021）。
- ROSys 已有 FastAPI/WebSocket 后端，直接在 React 中使用 `three@0.187.0` 即可。

### ROSys 决策：**拒绝依赖，复用原理**
复用"场景路径树（`/robot/leg_FL/thigh`）+ `set_transform(path, 4x4 列主序矩阵)` + 二进制帧"的命令模型；矩阵约定与 three `Matrix4.fromArray`（列主序）一致。

---

## 7. facontidavide/PlotJuggler

- URL: https://github.com/facontidavide/PlotJuggler
- Tag: `4.2.0`（2026-11-25，仅作参考阅读；`4.2.1` 为 2026-11-28）。另以 raw 单文件读取 `3.15.0` 的经典 `PlotData`（tag `3.15.0` = `1168247f8e688a3329309835f006637a15b5fd53`，ls-remote 值）。
- Commit: `bca28a7aadca75beed138bb3c2cc27184a65fea4`
- License: MPL-2.0（`LICENSE`、`pj_datastore/LICENSE` 均为 "Mozilla Public License Version 2.0"）——文件级 copyleft，**不拷贝代码**。
- 已读文件（4.2.0）：`pj_datastore/docs/ARCHITECTURE.md`、`pj_plotting/docs/ARCHITECTURE.md`、`pj_runtime/include/pj_runtime/PlaybackEngine.h`；（3.15.0）`plotjuggler_base/include/PlotJuggler/plotdatabase.h`、`plotdata.h`、`timeseries.h`
- 注：4.x 已重构，任务中提到的 `plot_data.h`/`PlotData` 在 4.2.0 中不存在（被 `pj_datastore` 取代），故读取 3.15.0 版本对照。

### 发现
- **经典存储（3.15.0）**：`std::deque<Point>`，push 时丢弃 NaN/Inf、增量维护 x/y 范围（`plotdatabase.h:340-360`）；乱序样本用 `upper_bound` 插入保持有序（`timeseries.h:66-80`）；tracker 取值用 `lower_bound` 二分（`timeseries.h:146-157`）。
- **4.x 列式存储**：时间戳一律为 int64 纳秒，"Nothing in this module subtracts a display base."；列只追加；chunk 封存后不可变，chunk 内稳定排序，跨 chunk 读取时堆合并（`pj_datastore/docs/ARCHITECTURE.md` "Data model" / "Reading" 节）。`latestAt()` 返回 `t` 之前最新一行。
- **原始数据与显示降采样分离**：绘图只物化"可见跨度两侧各扩一个跨度 + 各一个保护样本"的窗口（`pj_plotting/docs/ARCHITECTURE.md:9-15`），渲染器每设备像素列保留至多 4 个极值（`:224-226`："The reducer keeps up to 4 extrema per device-pixel column"）。原始数据从不被降采样修改。
- **回放/tracker 同步**：`PlaybackEngine` 是唯一权威 tracker 时间源（`PlaybackEngine.h:15-19`："Authoritative tracker time + play/pause/loop state. Drives a QTimer while playing; every widget family subscribes to currentTimeChanged to stay in sync."）；`clampTickTime` 为纯静态函数，live 模式"贴住尾部"优先于循环（`:59-66`）。

### ROSys 决策：**复用原理**
(1) 原始样本以整数时间戳（ns 或 MCU tick）不可变存储，显示时按像素列做 min/max（或 LTTB）降采样；(2) 只物化可见窗口+保护样本；(3) 单一权威时钟广播给所有面板（曲线、3D、trace）；(4) 查询"t 时刻值"用二分 `latestAt` 语义。

---

## 8. google/perfetto

- URL: https://github.com/google/perfetto
- Tag: `v59.1`（`CHANGELOG`: "v59.1 - 2026-10-23"）
- Commit: `1e9c61e9844affd7dccd3d42d9ea9f3a3d10cf6d`
- License: Apache-2.0（`LICENSE`；PyPI `perfetto 0.59.1` 元数据 "apache-2.0"，2026-10-26 发布，`py3-none-any`）
- 已读文件：`src/trace_processor/importers/json/json_trace_parser.cc`、`json_trace_tokenizer.cc`、`src/trace_processor/importers/common/slice_tracker.cc`、`src/trace_processor/storage/stats.h`、`python/perfetto/trace_processor/api.py`、`shell.py`、`platform.py`、`python/setup.py`

### JSON Trace Event 支持
- 顶层键：`traceEvents`（数组）、`systemTraceEvents`（字符串）、`displayTimeUnit`、`metadata`（`json_trace_tokenizer.cc:980-1020`）。
- **时间单位**：`ts`/`dur`/`tts`/`tdur` 视为**微秒**，乘 1000 转 ns；小数按 `llround(v*1000)`；字符串也可（`json_trace_tokenizer.cc:221-234`）：
```cpp
    case base::variant_index<json::JsonValue, double>(): {
      double value_dbl = base::unchecked_get<double>(value);
      ts = value_dbl == std::trunc(value_dbl)
               ? static_cast<int64_t>(value_dbl) * 1000
               : static_cast<int64_t>(std::llround(value_dbl * 1000.0));
      return true;
    }
    case base::variant_index<json::JsonValue, int64_t>():
      ts = base::unchecked_get<int64_t>(value) * 1000;
```
- **`displayTimeUnit` 被忽略**，只记一条 info 统计（`stats.h:432-436`："In this version the key is ignored which more closely matches the bavahiour of catapult."）。
- `tid` 缺省时取 `pid`（`json_trace_tokenizer.cc:845-848`）；pid/tid 可为字符串（转为进程/线程名）。
- 支持的 phase（`json_trace_parser.cc`）：`B`(:160)、`E`(:171)、`b/e/n` 异步(:184，需要 `id`/`id2` 与 pid)、`X`(:228，缺 `dur` 记 `json_parser_failure`)、`C`(:270，`args` 中每个数值键成为一个计数器轨道 `"<name> <key>"`)、`R/I/i`(:331，scope g/p/t)、`s/t/f` flow(:383-411)、`T`(:426)、`M`(:482，仅 `thread_name`/`process_name`/`process_sort_index`/`thread_sort_index`)。`args` 被写入 args 表（键前缀 `args.`）。
- **未配对 B/E**：`E` 在栈中按 (name, category) 从栈顶向下找未闭合 slice，找不到则**静默丢弃**（`slice_tracker.cc:183-188`："If we are trying to close slices that are not open on the stack (e.g., slices that began before tracing started), bail out."）；`E` 的 name 为空时匹配任意名。没有 `E` 的 `B` 保持 `kPendingDuration`（未结束 slice）。另有 `misplaced_end_event` 数据丢失统计（`stats.h:492`）。
- **X 部分重叠**：不丢弃，移到 overflow 轨道并记 `slice_spill_overlapping_complete_event` 错误统计（`json_trace_parser.cc:236-256`、`stats.h:769-775`）；负 duration 记 `slice_negative_duration` 并丢弃（`stats.h:808-810`）。

### Python API
`TraceProcessor(trace=..., config=TraceProcessorConfig(bin_path=...))`，`query(sql)` 返回可迭代结果（`api.py:142-220`）。**注意离线问题**：未指定 `bin_path` 时会**在首次使用时下载** `trace_processor_shell` 预编译二进制（按固定 SHA-256 校验，缓存于 `~/.local/share/perfetto`，`platform.py:43-55`），并以子进程 + HTTP 通信（`shell.py:148-178`）。

### MCU profiler 最佳互通格式与自动校验
- 格式：**Chrome JSON Trace Event**（`{"traceEvents":[...]}`）。建议：区间用 `X`（ts+dur，避免 B/E 失配；同一 tid 上保证严格嵌套）；ISR/任务用不同 `tid`（字符串名或 `M thread_name`）；计数器（CPU 负载、队列深度）用 `C`；标记用 `i`（`s:"t"`）；`ts`/`dur` 以 µs 输出，可用小数表示 ns 精度（perfetto 会四舍五入到 ns）；不要依赖 `displayTimeUnit`。
- 自动校验：CI 中用 `perfetto==0.59.1` + **预先放置的** `trace_processor_shell`（`bin_path`）加载导出文件，断言 `SELECT name, value FROM stats WHERE value > 0 AND severity IN ('error','data_loss')` 为空（重点 `json_parser_failure`、`json_tokenizer_failure`、`misplaced_end_event`、`slice_spill_overlapping_complete_event`、`slice_negative_duration`），并核对 `slice` 表行数/总时长与 ROSys 内部模型一致。另需一个不依赖网络的纯 Python schema 校验作为默认路径。

### ROSys 决策：**采用格式**；`perfetto` PyPI 作为测试期可选依赖（需离线提供二进制）。

---

## 9. wolfpld/tracy

- URL: https://github.com/wolfpld/tracy
- Tag: `v0.15.0`（2026-11-05）
- Commit: `f2a4f2529e7e71844c9e434b877770a21ecf7587`
- License: BSD-3-Clause（`LICENSE`："licensed under the 3-clause BSD license. Copyright (c) 2017-2026, Bartosz Taudul"）
- 已读文件：`public/client/TracyProfiler.hpp`、`public/client/TracyProfiler.cpp`、`public/client/TracyScoped.hpp`、`public/common/TracyQueue.hpp`

### 发现
- **Zone 开始/结束**：RAII `ScopedZone`，构造时写 `{time, srcloc 指针}`，析构写 `{time}`（`TracyScoped.hpp:28-48, 78-87`）：
```cpp
        TracyQueuePrepare( QueueType::ZoneEnd );
        MemWrite( &item->zoneEnd.time, Profiler::GetTime() );
        TracyQueueCommit( zoneEndThread );
```
  `srcloc` 是指向静态 `SourceLocationData` 的指针（名字/文件/行在首次引用时才发给服务器），事件本体极小。
- **队列项**：`QueueZoneBegin { int64 time; uint64 srcloc; }`、`QueueZoneEnd { int64 time; }`，另有 `QueueZoneEnd32 { uint32 time; }`、`QueueZoneEnd16 { uint16 time; }`（`TracyQueue.hpp:157-197`）。
- **时间戳差分编码**：发送线程把绝对时间转为相对上一事件的 delta，并按大小降级为 16/32 位类型（`TracyProfiler.cpp:2784-2805`）：
```cpp
                        int64_t t = MemRead( &item->zoneEnd.time );
                        int64_t dt = t - refThread;
                        refThread = t;
                        if( dt >= 0 )
                        {
                            if( dt < ProtocolOffset16Bit )
                            {
                                idx = (int)QueueType::ZoneEnd16;
```
- **计时器校准**：`CalibrateTimer` 睡眠 200 ms 对比 `std::chrono::high_resolution_clock` 求 `m_timerMul`（`TracyProfiler.cpp:4178-4206`）；`CalibrateDelay` 连续调用 `GetTime()` 50 万次取最小正差值作为分辨率 `m_resolution`（`:4209-4220`），二者在握手时发给服务器（`:1925-1928`）。
- `GetTime()` 在 x86 用 `rdtsc`、Apple ARM64 读 `CNTVCT_EL0`（`TracyProfiler.hpp:277-307`）。

### 可迁移到 Cortex-M7（无 OS/无堆）的思想
- 事件 = (类型, 时间戳, 静态 srcloc ID)；名字字符串只在元数据中发送一次（用编译期常量表/地址代替指针）。
- 时间源用 DWT->CYCCNT（32 位，需处理回绕）；按 delta + 变长编码压缩（16/32 位或 varint）。
- 开机/连接时测量"连续两次读时间戳的最小差"和"空 zone 开销"，作为分辨率/开销元数据随 trace 输出，后处理时扣除。
- 每 ISR/上下文一个 ref time，避免跨上下文 delta 为负。

### 不成立的桌面假设
`moodycamel::ConcurrentQueue`（`TracyProfiler.hpp:99-100`）与 rpmalloc 等堆分配、每线程 TLS token、后台发送线程、`std::chrono`/`sleep_for` 校准、TCP 连接与按需（on-demand）握手、调用栈采样、64 位 srcloc 指针——在无 OS/无堆 MCU 上均不可用。MCU 侧应用静态环形缓冲区 + 关中断/LDREX-STREX 提交 + 溢出计数。

### ROSys 决策：**复用原理，拒绝移植**（BSD-3 允许，但代码强依赖桌面环境）。

---

## 10. SEGGER SystemView（target 源码）

- URL: https://github.com/SEGGERMicro/SystemView （SEGGER 官方 GitHub；源码头注 "https://github.com/SEGGERMicro/SystemView"）
- Tag: `V4.12.0`
- Commit: `92ca7a810c5765ba64911919acd511c61b6b083f`（2026-06-03）
- License: `LICENSE.md` 为单条款 BSD（"Copyright (c) 2026 SEGGER Microcontroller GmbH All rights reserved. Redistribution and use … are permitted provided that the following condition is met: 1. Redistributions of source code must retain the above copyright notice, this condition and the following disclaimer."）→ SPDX **BSD-1-Clause**。**仅适用于仓库内 target 源码；SystemView PC 端可视化软件是 SEGGER 专有软件，不在本许可内。** 源文件头（`SEGGER_SYSVIEW.c:1-10`）只有版权横幅，许可以 `LICENSE.md` 为准。
- 已读文件：`SYSVIEW/SEGGER_SYSVIEW.c`（文件头说明、`_TrySendOverflowPacket`）、`SYSVIEW/SEGGER_SYSVIEW.h`（事件 ID）、`LICENSE.md`、`README.md`

### 发现
- **包格式与 ID 分段**（`SEGGER_SYSVIEW.c:16-36`）：
```
    Packets with IDs 0..23 are standard packets with known structure.
    For efficiency, they do *NOT* contain a length field.
    <ID><Data><TimeStampDelta>

    Packets with IDs 24..31 are standard packets with extendible
    structure and contain a length field.
    <ID><Lenght><Data><TimeStampDelta>
    ...
       0..  31 : Standard packets, known by SystemView.
      32..1023 : OS-definable packets, described in a SystemView description file.
    1024..2047 : User-definable packets, described in a SystemView description file.
```
- **变长整数**：每字节 7 数据位 + MSB 续位，低位在前（示例 0x1F4 → `F4 03`，`SEGGER_SYSVIEW.c:38-56`）。
- **时间戳 delta**：每包末尾附相对 `LastTxTimeStamp` 的差值；只有成功写入 RTT 缓冲区后才更新参考时间，否则 `DropCount++`，之后发 `SYSVIEW_EVTID_OVERFLOW` 包（`SEGGER_SYSVIEW.c:629-648`）；`MAKE_DELTA_32BIT` 处理小于 32 位的时间戳宽度（`:149-152`）。
- 标准事件 ID：`ISR_ENTER=2`、`ISR_EXIT=3`、`TASK_START_EXEC=4`…`IDLE=17`、`DATA_SAMPLE=23`、`EX=31`（`SEGGER_SYSVIEW.h:64-95`）。

### ROSys 决策：**复用原理（reference-only for code）**
复用：ID 分段（固定长度短包 vs 带长度扩展包）、varint、包尾 delta 时间戳、"写入成功才推进参考时间 + 溢出包记录丢弃数"。虽然 BSD-1-Clause 允许复制（保留版权声明），但为避免与 RTT/专有主机工具格式耦合，建议 ROSys 自定义格式，不复制源码。

---

## 11. eclipse-theia/theia 与 microsoft/vscode — 终端进程生命周期与布局持久化

- Theia URL: https://github.com/eclipse-theia/theia ，Tag `v1.77.1`（2026-12-02，仅参考），Commit `b08c0aa7cb5929d764d990860789e15da23d07e6`，License **EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0**（`LICENSE-EPL`、`LICENSE-GPL-2.0-ONLY-CLASSPATH-EXCEPTION`；文件头 `SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0`）
- VS Code URL: https://github.com/microsoft/vscode ，Tag `1.149.0`（2026-12-01，仅参考），Commit `fd90a6deb021003d28f232fd2199a70348aa3d28`，License **MIT**（`LICENSE.txt`）
- 已读文件：Theia `packages/process/src/node/process-manager.ts`、`terminal-process.ts`、`packages/terminal/src/node/base-terminal-server.ts`、`shell-process.ts`、`packages/core/src/browser/shell/shell-layout-restorer.ts`；VS Code `src/vs/platform/terminal/node/terminalProcess.ts`、`ptyService.ts`

### 发现
- **进程所有权**：Theia 所有子进程登记在后端 `ProcessManager`，`unregister` 保证先 kill 再移除；后端停止时 `onStop` 逐个 unregister（`process-manager.ts:44-49, 71-84, 94-100`）：
```ts
    unregister(process: ManagedProcess): void {
        ...
        if (!process.killed) {
            this.logger.debug(`Ensuring process termination. ${processLabel}`);
            process.kill();
        }
        if (this.processes.delete(process.id)) {
            this.deleteEmitter.fire(process.id);
```
  前端 `close(id)` → 后端 `term.kill()`（`base-terminal-server.ts:102-108`）；`onDelete` 时释放该终端的 RPC 资源（`:39-45`）。
- **cwd**：Theia 用 `rootURI`（工作区根）作 cwd，缺省 `os.homedir()`（`shell-process.ts:48-55`）；VS Code 启动前校验 cwd 存在且为目录（`terminalProcess.ts:263-272`）——两者都**没有**沙箱式 cwd 限制，ROSys 需自行实现。
- **优雅关闭**：VS Code `shutdown(immediate)`：非立即时先等待数据刷新（`DataFlushTimeout = 250` ms），最多 `MaximumShutdownTime = 5000` ms 后强杀（`terminalProcess.ts:27-45, 472-492`）。
- **断线宽限与孤儿进程**：VS Code 持久终端在客户端 detach 后启动 grace-time 定时器，超时 `shutdown(true)`；未交互过的终端 detach 时立即关闭（`ptyService.ts:823-830, 857-864`）：
```ts
		if (this.shouldPersistTerminal && (this._interactionState.value !== InteractionState.None || forcePersist)) {
			this._disconnectRunner1.schedule();
		} else {
			this.shutdown(true);
		}
```
- **布局持久化**：Theia 把 shell 布局序列化为带 `version` 的 JSON 存入 storage；读取时版本落后则按迁移表逐级迁移，失败捕获并回退默认布局（`shell-layout-restorer.ts:189-215, 393-417`）。VS Code 终端状态以 `ICrossVersionSerializedTerminalState` JSON 序列化（`ptyService.ts:231-253`）。

### ROSys 应复制的原则（不移植代码）
1. 后端独占进程所有权：进程表 + 唯一 id；前端只持有 id。
2. 关闭面板 / WebSocket 断开 → 宽限期（如 5 s）→ SIGTERM → 超时 SIGKILL（整个进程组）；服务停止时清理全部。
3. cwd 白名单：只允许项目根下的目录，`realpath` 后校验前缀，启动前校验存在性。
4. 布局 JSON 带 `version` 字段 + 迁移函数；解析/迁移失败回退默认布局，绝不因坏布局导致空白界面。

### ROSys 决策：**复用原则**（Theia EPL/GPL 不得拷贝；VS Code MIT 亦不整体移植）。

---

## 12. mathuo/dockview

- URL: https://github.com/mathuo/dockview
- Tag: `v8.9.1`（npm `dockview`/`dockview-react` 8.9.1 发布于 2026-11-17；npm `gitHead` = 下列 commit，已核对一致。8.10.0/8.11.0 未满 2 周）
- Commit: `17934b95b9595e4a448c12079d5beb5623316a26`
- License: MIT（`packages/dockview/LICENCE.md`、`packages/dockview-react/LICENCE.md`）。根 `LICENCE.md` 明确：`dockview-enterprise` 为 **"Proprietary — commercial licence"**，不在 MIT 范围内——ROSys 不得引入 `dockview-enterprise`。
- 已读文件：根 `LICENCE.md`、`packages/dockview/package.json`、`packages/dockview-core/src/dockview/dockviewComponent.ts`（`SerializedDockview`、`toJSON`、`fromJSON`）、`packages/dockview-core/src/api/component.api.ts`、`packages/dockview-react/src/dockview/dockview.tsx`

### 发现
- React 包为 **`dockview-react`**（依赖 `dockview ^8.9.1`；peer `react`/`react-dom` `^16.8 || ^17 || ^18 || ^19`）。组件 `onReady: (event: DockviewReadyEvent) => void` 回调提供 `{ api }`（`dockview.tsx:96, 244-245`）。
- API：`DockviewApi`（`component.api.ts:611`）提供 `toJSON(): SerializedDockview`、`fromJSON(data)`、`onDidLayoutChange`、`onDidLayoutFromJSON`（`component.api.ts:100-105, 160-172`）。
- 序列化结构（`dockviewComponent.ts:277-289`）：
```ts
export interface SerializedDockview {
    grid: {
        root: SerializedGridObject<GroupPanelViewState>;
        height: number;
        width: number;
        orientation: Orientation;
    };
    panels: Record<string, GroupviewPanelState>;
    activeGroup?: string;
    floatingGroups?: SerializedFloatingGroup[];
    popoutGroups?: SerializedPopoutGroup[];
    edgeGroups?: SerializedEdgeGroups;
}
```
- `fromJSON` 在**修改现有布局之前**先校验输入，畸形输入抛错而不清空现有布局（`dockviewComponent.ts:3910-3947`："Validate the input shape *before* mutating the live layout"；`'dockview: root must be of type branch'`）。另支持 `{ reuseExistingPanels }` 选项。
- npm 版本（registry.npmjs.org/dockview）：latest `8.11.0`（2026-11-29）；≥2 周最新 `8.9.1`。

### ROSys 决策：**可采用依赖** `dockview-react@8.9.1`（MIT）。布局持久化：`api.toJSON()` 外包一层 `{version, layout}` 存储；恢复时 `try { api.fromJSON() } catch { 默认布局 }`，panel `component` 名需在白名单内。

---

## 13. xtermjs/xterm.js

- URL: https://github.com/xtermjs/xterm.js
- Tag: `6.0.0`（2025-12-22）
- Commit: `f447274f430fd22513f6adbf9862d19524471c04`（npm `@xterm/xterm@6.0.0`、`@xterm/addon-fit@0.11.0`、`@xterm/addon-attach@0.12.0` 的 `gitHead` 均为此 commit）
- License: MIT（根 `LICENSE`；`addons/addon-attach/package.json` `"license": "MIT"`）
- 已读文件：`addons/addon-attach/src/AttachAddon.ts`、`addons/addon-attach/package.json`、`package.json`、`LICENSE`

### Attach addon 协议（`AttachAddon.ts:20-66`）
- 强制 `socket.binaryType = 'arraybuffer'`；**接收**：字符串直接 `terminal.write(str)`，二进制 `terminal.write(new Uint8Array(data))`。
- **发送**（`bidirectional` 默认 true）：`terminal.onData` 的字符串原样 `socket.send(str)`（文本帧）；`terminal.onBinary` 转为 `Uint8Array`（每字符 `& 255`）发送二进制帧。
- socket `close`/`error` 时 dispose；在 `CONNECTING` 状态发送会抛 `'Attach addon was loaded before socket was open'`，`CLOSED` 时抛错。
- **没有任何控制消息**（无 resize、无心跳、无退出码）——协议就是原始字节流。
```ts
  public activate(terminal: Terminal): void {
    this._disposables.push(
      addSocketListener(this._socket, 'message', ev => {
        const data: ArrayBuffer | string = ev.data;
        terminal.write(typeof data === 'string' ? data : new Uint8Array(data));
      })
    );

    if (this._bidirectional) {
      this._disposables.push(terminal.onData(data => this._sendData(data)));
      this._disposables.push(terminal.onBinary(data => this._sendBinary(data)));
    }
```

### ROSys 决策：**采用** `@xterm/xterm@6.0.0` + `@xterm/addon-fit@0.11.0`（均 MIT）。若需要 resize/退出状态，建议不用 attach addon，自写约 30 行适配：二进制帧 = 终端数据，文本 JSON 帧 = 控制消息（`{"type":"resize","cols","rows"}`）；或 attach addon + 独立控制 WebSocket/HTTP 接口。

---

## 14. 其他依赖版本与 echarts lttb

### npm（registry.npmjs.org，≥2 周 = 发布于 2026-11-19 之前）
| 包 | 选定版本 | 发布时间 | latest | License |
|----|---------|---------|--------|---------|
| three | 0.187.0 | 2026-10-30 | 0.187.0 | MIT |
| @types/three | 0.187.0 | 2026-10-30 | 0.187.0 | MIT |
| @xterm/xterm | 6.0.0 | 2025-12-22 | 6.0.0 | MIT |
| @xterm/addon-fit | 0.11.0 | 2025-12-22 | 0.11.0 | MIT |
| @xterm/addon-attach | 0.12.0 | 2025-12-22 | 0.12.0 | MIT |
| dockview / dockview-react | 8.9.1 | 2026-11-17 | 8.11.0 | MIT |
| echarts | 5.6.0（ROSys 当前） | 2024-12-28 | 6.1.0（2026-05-19） | Apache-2.0 |

### echarts 5.6.0 `sampling: 'lttb'` — **已确认支持**
- 仓库 apache/echarts tag `5.6.0`，commit `fe42bc1ea3a8d2ef7864cfe303de34f480149d09`（= npm 5.6.0 `gitHead`），License Apache-2.0。
- 类型：`src/util/types.ts:1687` `sampling?: 'none' | 'average' | 'min' | 'max' | 'minmax' | 'sum' | 'lttb' | SamplingFunc`；line 默认 `sampling: 'none'`（`src/chart/line/LineSeries.ts:204`）；line 安装时注册 `dataSample('line')`（`src/chart/line/install.ts:53-55`）。
- `src/processor/dataSample.ts:88-101`：
```ts
            // Only cartesian2d support down sampling. Disable it when there is few data.
            if (count > 10 && coordSys.type === 'cartesian2d' && sampling) {
                ...
                const size = Math.abs(extent[1] - extent[0]) * (dpr || 1);
                const rate = Math.round(count / size);

                if (isFinite(rate) && rate > 1) {
                    if (sampling === 'lttb') {
                        seriesModel.setData(data.lttbDownSample(data.mapDimension(valueAxis.dim), 1 / rate));
                    }
```
  限制：仅 `cartesian2d`、点数 >10 且 `round(count / 像素宽) > 1` 时生效；只采样值轴的第一个维度；属于显示层降采样，不改原始数据。

### PyPI（https://pypi.org/pypi/<pkg>/<ver>/json）
| 包 | 选定版本 | 上传时间 | latest | License | requires_python | wheel |
|----|---------|---------|--------|---------|-----------------|-------|
| fastapi | 0.165.0 | 2026-11-18 | 0.165.0 | MIT | >=3.11 | py3-none-any |
| uvicorn | 0.54.0 | 2026-09-25 | 0.55.0（未满 2 周） | BSD-3-Clause | >=3.10 | py3-none-any |
| httpx | 0.28.1 | 2024-12-06 | 0.29.0（未满 2 周） | BSD-3-Clause | >=3.8 | py3-none-any |
| websockets | 17.4 | 2026-10-30 | 17.4 | BSD-3-Clause | >=3.11 | 含 cp312 manylinux x86_64 |
| pip-tools | 7.7.0 | 2026-11-16 | 7.7.0 | BSD-3-Clause | >=3.10 | py3-none-any |
| mcp（官方 MCP Python SDK，项目 URL github.com/modelcontextprotocol/python-sdk） | 2.3.0 | 2026-10-02 | 2.3.0 | MIT | >=3.10 | py3-none-any |
| perfetto | 0.59.1 | 2026-10-26 | 0.59.1 | Apache-2.0 | — | py3-none-any（运行时下载二进制） |
| mujoco | 4.0.1（元包）/ mujoco-core 4.0.1 | 2026-11-11 | 4.1.0（未满 2 周） | Apache-2.0 | >=3.11 | mujoco-core 有 cp312 manylinux x86_64 |
| pyelftools | 0.33 | 2026-05-29 | 0.33 | Public domain (Unlicense) | >=3.10 | py3-none-any |
| esp-idf-size | 2.3.2 | 2026-10-01 | 2.4.0（未满 2 周） | Apache-2.0 | >=3.7 | py3-none-any（不建议依赖） |
| meshcat | 0.3.2 | 2021-11-07 | 0.3.2 | MIT | — | py3-none-any（不建议依赖） |

---

## BLOCKED / 限制汇总
- **BLOCKED**：`https://github.com/bminor/binutils-gdb.git` → `fatal: could not read Username for 'https://github.com': 没有那个设备或地址`。已用 sourceware 主仓库替代，binutils 条目本身完整。
- 未读：mujoco `python/mujoco/*` 源码（仅读文档）；bloaty `main` 分支（只读 v1.1 tag）；PlotJuggler 4.2.0 的 C++ 实现源（只读其架构文档与头文件）。
- Theia v1.77.1、VS Code 1.149.0、PlotJuggler 4.2.0 tag 未满 2 周，仅作参考阅读，不作为依赖。
