"""Independent test oracle only. Production analysis always uses pyelftools."""
import re
import subprocess
from collections import Counter

def tool(name, *args):
    return subprocess.check_output(["arm-none-eabi-"+name,*map(str,args)], text=True)


def check(binary_path):
    sh = tool("readelf","-SW",binary_path)
    sections = [dict(id=0,name="",size=0,type="SHT_NULL",vma=0,lma=None,alloc=False)]
    for line in sh.splitlines():
        m = re.match(r"\s*\[\s*(\d+)\]\s+(\S+)\s+(\S+)\s+([\da-f]+)\s+([\da-f]+)\s+([\da-f]+)\s+\S+\s+([A-Z]*)\s*\d+\s+\d+\s+\d+$",line)
        if m and int(m[1]):
            index,name,stype,vma,offset,size,flags=m.groups()
            assert int(index)==len(sections)
            sections.append(dict(id=int(index),name=name,size=int(size,16),type="SHT_"+stype,
                                 offset=int(offset,16),vma=int(vma,16),lma=None,alloc="A" in flags))
    ph = tool("readelf","-lW",binary_path)
    segments = []
    for line in ph.splitlines():
        cols=line.split()
        if cols and cols[0]=="LOAD":
            segments.append(dict(zip(("offset","vma","lma","filesz","memsz"),[int(v,16) for v in cols[1:6]])))
    objdump=tool("objdump","-h",binary_path).splitlines()
    by_name={s["name"]:s for s in sections}
    checked=set()
    for i,line in enumerate(objdump[:-1]):
        cols=line.split()
        if not cols or not cols[0].isdigit():
            continue
        name,size,vma,lma=cols[1:5]
        sec=by_name[name]
        assert (sec["size"],sec["vma"])==(int(size,16),int(vma,16))
        flags=objdump[i+1].split(", ")
        assert sec["alloc"]==("ALLOC" in [f.strip() for f in flags])
        if sec["alloc"] and sec["size"]:
            checked.add(name)
            if sec["type"]=="SHT_NOBITS":
                assert "CONTENTS" not in objdump[i+1]
            else:
                addr=int(lma,16)
                assert any(seg["vma"]<=sec["vma"] and sec["vma"]+sec["size"]<=seg["vma"]+seg["filesz"]
                           and addr==seg["lma"]+sec["vma"]-seg["vma"]
                           and sec["offset"]==seg["offset"]+sec["vma"]-seg["vma"] for seg in segments)
                sec["lma"]=addr
    assert checked=={s["name"] for s in sections if s["size"] and s["alloc"]}
    size_A=tool("size","-A",binary_path)
    size_names=set()
    for line in size_A.splitlines():
        m=re.fullmatch(r"(\S+)\s+(\d+)\s+(\d+)\s*",line)
        if m:
            name,size,vma=m.groups()
            assert (by_name[name]["size"],by_name[name]["vma"])==(int(size),int(vma))
            size_names.add(name)
    assert checked<=size_names
    berkeley=[int(v) for v in tool("size",binary_path).splitlines()[1].split()[:3]]
    assert sum(berkeley)==sum(by_name[n]["size"] for n in checked)
    symbols=[]
    for line in tool("readelf","-Ws",binary_path).splitlines():
        cols=line.split(None,7)
        if len(cols)!=8 or not cols[0].rstrip(":").isdigit(): continue
        _,value,size,stype,bind,_,ndx,name=cols
        if stype in ("SECTION","FILE"): continue
        raw=int(value,16)
        thumb=stype=="FUNC" and bool(raw&1)
        idx=int(ndx) if ndx.isdigit() else "SHN_"+{"UND":"UNDEF"}.get(ndx,ndx)
        symbols.append(dict(name=name,raw_address=raw,address=raw & ~1 if thumb else raw,
                            size=int(size,0),type="STT_"+stype,binding="STB_"+bind,section_id=idx,
                            section=sections[idx]["name"] if isinstance(idx,int) else idx,table=".symtab",thumb=thumb))
    defined=Counter((s["name"],s["address"],s["size"]) for s in symbols if s["section_id"]!="SHN_UNDEF" and not s["name"].startswith("$"))
    nm=Counter()
    for line in tool("nm","-nS","--defined-only",binary_path).splitlines():
        cols=line.split(None,3)                       # names may contain spaces
        if len(cols)==4 and len(cols[2])==1: value,size,_,name=cols
        else: value,_,name=line.split(None,2); size="0"
        nm[name,int(value,16),int(size,16)]+=1
    assert nm==defined,(nm-defined,defined-nm)
    return (dict(sections=sections,segments=segments,symbols=symbols,warnings=[]),
            dict(positive_alloc_sections=len(checked),size_text_data_bss=berkeley,
                 nm_symbols=sum(nm.values()),program_loads=len(segments)))
