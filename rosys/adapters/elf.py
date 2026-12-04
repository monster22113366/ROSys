"""ELF sections, program headers and symbols from one immutable byte snapshot.

Supported input (A02): ELF32, little-endian, EM_ARM, ET_EXEC (a linked MCU image).
Everything else is rejected with a diagnostic instead of being analysed with
semantics that were never validated (shared objects, relocatables, 64-bit hosts).
"""
from io import BytesIO

SUPPORTED = dict(elfclass=32, little_endian=True, machine="EM_ARM", type="ET_EXEC")

# Symbol classification (A04). Only "function", "object", "marker" and "other"
# can be located in memory; the rest are kept as raw evidence but never
# contribute to address lookups or byte totals.
NON_MEMORY = {"SHN_ABS": "absolute", "SHN_UNDEF": "undefined", "SHN_COMMON": "common"}


def classify_symbol(name, typ, section_id, size):
    if isinstance(section_id, str) and section_id in NON_MEMORY:
        return NON_MEMORY[section_id]
    if not isinstance(section_id, int):
        return "special"
    if name.startswith("$") and name[1:2] in ("a", "t", "d") and name[2:3] in ("", "."):
        return "mapping"          # ARM ELF mapping symbol, marks code/data boundaries only
    if typ == "STT_TLS":
        return "tls"
    if size == 0:
        return "marker"
    return {"STT_FUNC": "function", "STT_OBJECT": "object"}.get(typ, "other")


def _segment_candidates(h, segments):
    """Return every PT_LOAD image address that maps this section's file bytes.

    The mapping requires the section to sit inside p_filesz at the matching file
    offset. Several candidates or none leave the LMA unknown (A03).
    """
    found = set()
    for seg in segments:
        delta = h.sh_addr - seg["vma"]
        if 0 <= delta and delta + h.sh_size <= seg["filesz"] and h.sh_offset == seg["offset"] + delta:
            found.add(seg["lma"] + delta)
    return found


def read_elf(data):
    from elftools.common.exceptions import ELFError
    from elftools.elf.elffile import ELFFile
    from elftools.elf.sections import NoteSection, SymbolTableSection

    try:
        elf = ELFFile(BytesIO(data))
        observed = dict(elfclass=elf.elfclass, little_endian=elf.little_endian,
                        machine=elf["e_machine"], type=elf["e_type"])
        unsupported = [f"{k}={observed[k]}" for k in SUPPORTED if observed[k] != SUPPORTED[k]]
        if unsupported:
            raise ValueError("不支持的 ELF（需要 ELF32 小端 EM_ARM ET_EXEC 已链接镜像）: " + ", ".join(unsupported))
        entries = list(elf.iter_sections())
        segments, sections, symbols, warnings = [], [], [], []
        build_id = None
        for index, prog in enumerate(elf.iter_segments()):
            h = prog.header
            if h.p_type != "PT_LOAD":
                continue
            if h.p_filesz > h.p_memsz:
                raise ValueError(f"PT_LOAD[{index}] p_filesz 大于 p_memsz")
            if h.p_filesz and h.p_offset + h.p_filesz > len(data):
                raise ValueError(f"PT_LOAD[{index}] 文件范围超出 ELF（截断）")
            segments.append(dict(index=index, vma=h.p_vaddr, lma=h.p_paddr, filesz=h.p_filesz,
                                 memsz=h.p_memsz, offset=h.p_offset, flags=h.p_flags, align=h.p_align))
        for index, sec in enumerate(entries):
            h = sec.header
            alloc = bool(h.sh_flags & 2)
            nobits = h.sh_type == "SHT_NOBITS"
            if h.sh_type not in ("SHT_NOBITS", "SHT_NULL") and h.sh_offset + h.sh_size > len(data):
                raise ValueError(f"截断的 ELF section {sec.name}")
            lma, image = None, "none"
            if alloc and h.sh_size:
                if nobits:
                    image = "nobits"
                else:
                    candidates = _segment_candidates(h, segments)
                    if len(candidates) == 1:
                        lma, image = next(iter(candidates)), "loaded"
                    else:
                        image = "unknown"
                        warnings.append(f"{sec.name}: {'多个' if candidates else '没有'} PT_LOAD 候选，文件镜像 LMA 未知")
            sections.append(dict(id=index, name=sec.name, size=h.sh_size, vma=h.sh_addr, lma=lma,
                                 image=image, type=h.sh_type, flags=h.sh_flags, alloc=alloc,
                                 offset=h.sh_offset))
            if isinstance(sec, NoteSection):
                for note in sec.iter_notes():
                    if note["n_type"] == "NT_GNU_BUILD_ID":
                        build_id = note["n_desc"]
            if isinstance(sec, SymbolTableSection):
                for number, symbol in enumerate(sec.iter_symbols()):
                    typ = symbol["st_info"]["type"]
                    if not symbol.name or typ in ("STT_SECTION", "STT_FILE"):
                        continue
                    raw, idx = symbol["st_value"], symbol["st_shndx"]
                    if isinstance(idx, int) and idx >= len(entries):
                        warnings.append(f"符号 {symbol.name} 的 st_shndx={idx} 越界")
                        idx = "SHN_INVALID"
                    thumb = typ == "STT_FUNC" and bool(raw & 1)
                    kind = classify_symbol(symbol.name, typ, idx, symbol["st_size"])
                    symbols.append(dict(name=symbol.name, address=raw & ~1 if thumb else raw,
                                        raw_address=raw, size=symbol["st_size"], type=typ,
                                        binding=symbol["st_info"]["bind"],
                                        visibility=symbol["st_other"]["visibility"],
                                        section_id=idx, section=entries[idx].name if isinstance(idx, int) else idx,
                                        thumb=thumb, table=sec.name, index=number, kind=kind))
        tables = {s["table"] for s in symbols}
        if len(tables) > 1:
            warnings.append(f"存在多个符号表 {sorted(tables)}；同名同址条目按别名处理，不重复计入字节")
        comment = elf.get_section_by_name(".comment")
        compiler = ([s.decode(errors="replace") for s in comment.data().split(b"\0") if s]
                    if comment is not None else [])
        return dict(compiler=compiler, sections=sections, segments=segments, symbols=symbols,
                    warnings=warnings, machine=observed["machine"], entry=elf["e_entry"],
                    build_id=build_id, format=observed)
    except (ELFError, IndexError, KeyError, AssertionError, TypeError) as exc:
        raise ValueError(f"损坏或不支持的 ELF: {exc}") from exc
