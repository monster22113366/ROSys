"""GNU ld map parser that keeps every unresolved line as evidence.

Line formats follow GNU ld's map printer (ld/ldlang.c): output sections start
in column 0, input sections and ``*fill*`` are indented by one space, a name
longer than the name column wraps and continues with address/size on the next
line, and assignment rows carry only an address and an expression.
"""
import re

HEX = r"0x[0-9a-fA-F]+"
REGION = re.compile(rf"(\S+)\s+({HEX})\s+({HEX})(?:\s+(\S+))?")
SECTION = re.compile(rf"(\s*)(\S+)\s+({HEX})\s+({HEX})(?:\s+(.*?))?\s*")
CONT = re.compile(rf"\s+({HEX})\s+({HEX})(?:\s+.*)?")
SYMBOL = re.compile(rf"\s+({HEX})\s+(.+)")
DATA = re.compile(rf"\s+({HEX})\s+({HEX})\s+(BYTE|SHORT|LONG|QUAD|SQUAD)\s+(.*)")
FILL_MASK = re.compile(rf"FILL mask {HEX}")
RELAX = re.compile(rf"{HEX}\s+\(size before relaxing\)")
PROVIDE_UNUSED = re.compile(r"\s+\[!provide\]\s+(.+)")
ARCHIVE = re.compile(r"(.+\.(?:a|lib))\((.+)\)")
INPUT_SPEC = re.compile(r"\*?\(.*\)|[\w.\-/*+]+\.(?:a|o|obj)\(\*\)|[\w.\-/*]+\(.*\)")
OBJECT_SUFFIX = re.compile(r".+\.(?:o|obj|lo)$")
LTO = re.compile(r".*\.ltrans\d*\.ltrans\.o$|.*\.lto\.o$")
HEADINGS = {"Archive member included to satisfy reference by file (symbol)": "archives",
            "Allocating common symbols": "common", "Discarded input sections": "discarded",
            "Memory Configuration": "regions", "Linker script and memory map": "layout",
            "Cross Reference Table": "references"}
SYNTHETIC_OWNERS = {"linker stubs"}
GENERATED = re.compile(r"\S+ generated")   # %pB prints "<prog> generated" when abfd is NULL (ldmisc.c)


def classify_owner(tail):
    """Identify the evidence a MAP input row gives about its owner (A06).

    Returns (kind, object, archive, member, lto). Unrecognised text stays
    'unknown' with the raw tail kept by the caller.
    """
    if not tail:
        return "unknown", None, None, None, False
    if tail in SYNTHETIC_OWNERS or GENERATED.fullmatch(tail):
        return "linker", None, None, None, False
    if match := ARCHIVE.fullmatch(tail):
        return "input", tail, match[1], match[2], bool(LTO.fullmatch(match[2]))
    if OBJECT_SUFFIX.fullmatch(tail):
        return "input", tail, None, None, bool(LTO.fullmatch(tail))
    return "unknown", None, None, None, False


def classify_unparsed(phase, word):
    """Separate harmless residual text from lines that might affect totals (A05)."""
    if phase == "preamble":
        return "unknown-preamble"
    if phase == "references":
        return "cross-reference"
    if phase in ("layout", "discarded") and INPUT_SPEC.fullmatch(word):
        return "input-pattern"
    return "unknown"


def parse_map(text):
    result = {k: [] for k in ("regions", "outputs", "inputs", "discarded", "symbols", "loads",
                               "archive_members", "common", "provides_unused", "unparsed")}
    result["output_file"] = None
    phase, output = "preamble", None
    lines = text.splitlines()
    index = 0
    pending_member = None
    while index < len(lines):
        line = lines[index].rstrip()
        index += 1
        number = index
        word = line.strip()
        if not word:
            continue
        if word in HEADINGS:
            phase, output = HEADINGS[word], None
            continue
        if phase == "archives":
            # "archive(member)" on one line, then indented "referrer (symbol)".
            if not line[:1].isspace():
                head, _, rest = word.partition(" ")
                if match := ARCHIVE.fullmatch(head if rest else word):
                    pending_member = dict(archive=match[1], member=match[2], line=number,
                                          referrer=None, symbol=None)
                    result["archive_members"].append(pending_member)
                    if not rest.strip():
                        continue
                    line = " " + rest   # short names keep the referrer on the same line
            if line[:1].isspace() and pending_member is not None:
                ref = re.fullmatch(r"(.+?)\s+\((.+)\)", line.strip())
                pending_member.update(referrer=ref[1] if ref else line.strip(), symbol=ref[2] if ref else None)
                pending_member = None
                continue
        if phase == "common":
            if word.split() == ["Common", "symbol", "size", "file"]:
                continue
            cols = word.split()
            if len(cols) >= 3 and re.fullmatch(HEX, cols[1]):
                result["common"].append(dict(name=cols[0], size=int(cols[1], 16),
                                             file=" ".join(cols[2:]), line=number))
                continue
        if phase == "regions":
            if word.split() == ["Name", "Origin", "Length", "Attributes"]:
                continue
            if match := REGION.fullmatch(word):
                name, start, size, attrs = match.groups()
                if name != "*default*":
                    result["regions"].append(dict(name=name, start=int(start, 16),
                                                  size=int(size, 16), attrs=attrs, line=number))
                continue
        if phase in ("layout", "discarded"):
            if word.startswith("LOAD "):
                result["loads"].append(word[5:])
                continue
            if match := re.fullmatch(r"OUTPUT\((\S+)\s+(\S+)\)", word):
                result["output_file"] = dict(path=match[1], bfd=match[2], line=number)
                continue
            if word == "/DISCARD/":
                output = None
                continue
            if word in ("START GROUP", "END GROUP"):
                continue
            raw = [lines[number - 1]]
            if (len(word.split()) == 1 and index < len(lines)
                    and CONT.fullmatch(lines[index].rstrip())):
                line += " " + lines[index].strip()
                raw.append(lines[index])
                index += 1
            if match := SECTION.fullmatch(line):
                indent, name, addr, size, tail = match.groups()
                row = dict(name=name, address=int(addr, 16), size=int(size, 16), line=number,
                           raw="\n".join(raw))
                if not indent and phase == "layout":
                    output = name
                    load = re.search(rf"load address ({HEX})", tail or "")
                    result["outputs"].append(dict(row, lma=int(load[1], 16) if load else None))
                elif name == "*fill*":
                    result["discarded" if phase == "discarded" else "inputs"].append(
                        dict(row, section=output, kind="fill", object=None, archive=None,
                             member=None, lto=False, owner_text=None))
                else:
                    kind, obj, archive, member, lto = classify_owner((tail or "").strip())
                    result["discarded" if phase == "discarded" else "inputs"].append(
                        dict(row, section=output, kind=kind, object=obj, archive=archive,
                             member=member, lto=lto, owner_text=tail))
                continue
            if match := DATA.fullmatch(line):
                # Linker-script data statement (print_data_statement): real bytes owned by the script.
                result["inputs"].append(dict(name=match[3], address=int(match[1], 16), size=int(match[2], 16),
                                             line=number, raw=lines[number - 1], section=output, kind="linker",
                                             object=None, archive=None, member=None, lto=False,
                                             owner_text="linker script " + match[4]))
                continue
            if FILL_MASK.fullmatch(word) or RELAX.fullmatch(word):
                continue
            if match := PROVIDE_UNUSED.fullmatch(line):
                result["provides_unused"].append(dict(expression=match[1], section=output, line=number))
                continue
            if match := SYMBOL.fullmatch(line):
                value, expr = match.groups()
                result["symbols"].append(dict(address=int(value, 16), expression=expr.strip(),
                                              section=output, line=number))
                continue
            if word.startswith(("*(", "KEEP (", "KEEP(", "SORT", "*fill*")):
                continue
        result["unparsed"].append(dict(phase=phase, line=number, text=lines[number - 1],
                                       classification=classify_unparsed(phase, word)))
    if not result["regions"] or not result["outputs"]:
        raise ValueError("GNU MAP 缺少有效的 Memory Configuration 或输出 Section")
    return result
