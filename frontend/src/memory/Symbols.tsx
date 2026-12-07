import {useEffect,useMemo,useState} from 'react'
import type {ColumnDef} from '@tanstack/react-table'
import {Grid} from '../shared/Grid'
import {bytes,hex,lookup,moduleLabel,parseAddress,symbolModuleKey} from './model'
import type {Report,Space,SymbolRow} from './types'

/** Structured filter so module/section clicks select exact identities instead of substring search (A25). */
export interface SymbolFilter {text?:string; section?:string; module?:string; moduleLabel?:string}

export function Symbols({r,filter,go}:{r:Report;filter:SymbolFilter;go:(n:number,space:Space)=>void}){
  const [q,setQ]=useState(filter.text??''),[at,setAt]=useState(''),[space,setSpace]=useState<Space>('vma')
  const [region,setRegion]=useState(''),[kind,setKind]=useState('locatable'),[sel,setSel]=useState<SymbolRow>()
  const [section,setSection]=useState(filter.section),[module,setModule]=useState(filter.module)
  useEffect(()=>{setQ(filter.text??'');setSection(filter.section);setModule(filter.module)},[filter])
  const address=at.trim()?parseAddress(at):null
  const addressError=address!==null&&Number.isNaN(address)
  const hits=useMemo(()=>address!==null&&!Number.isNaN(address)?new Set(lookup(r,address,space).symbols.map(s=>s.name+'\0'+s.address+'\0'+s.table)):null,[r,address,space])
  const rows=useMemo(()=>{const needle=q.toLowerCase()
    return r.symbols.filter(s=>(!needle||[s.name,s.display_name,s.section,s.object,s.source,s.archive].some(t=>t?.toLowerCase().includes(needle)))
      &&(!section||s.section===section)&&(!module||symbolModuleKey(s)===module)
      &&(!region||(space==='vma'?s.region:r.sections.find(x=>x.name===s.section)?.image_region)===region)
      &&(kind===''||(kind==='locatable'?s.locatable:s.kind===kind))
      &&(!hits||hits.has(s.name+'\0'+s.address+'\0'+s.table)))},[r,q,section,module,region,kind,hits,space])
  useEffect(()=>{if(sel&&!rows.includes(sel))setSel(undefined)},[rows,sel])
  const columns:ColumnDef<SymbolRow,any>[]=useMemo(()=>[
    {id:'name',accessorFn:s=>s.display_name??s.name,header:'符号',cell:c=><span title={c.row.original.name}>{c.getValue()}</span>},
    {id:'addr',header:space==='vma'?'VMA':'LMA',accessorFn:s=>space==='vma'?s.address:s.lma,cell:c=>hex(c.getValue())},
    {accessorKey:'size',header:'字节'},{accessorKey:'kind',header:'类别'},{accessorKey:'binding',header:'绑定'},
    {id:'region',header:space==='vma'?'运行区域':'镜像区域',accessorFn:s=>space==='vma'?s.region:r.sections.find(x=>x.name===s.section)?.image_region??null,cell:c=>c.getValue()??'—'},
    {accessorKey:'section',header:'Section'},
    {id:'owner',header:'归属',accessorFn:s=>s.object?moduleLabel({...s,kind:'input'}):s.origin==='linker'?'链接脚本':'unknown'}],[space,r])
  const kinds=[...new Set(r.symbols.map(s=>s.kind))].sort()
  return <>
    <div className="toolbar">
      <label>搜索<input value={q} onChange={e=>setQ(e.target.value)} placeholder="符号、Section 或路径"/></label>
      <label>地址反查<input value={at} onChange={e=>setAt(e.target.value)} placeholder="0x… 或十进制" aria-invalid={addressError}/></label>
      <label>地址空间<select value={space} onChange={e=>setSpace(e.target.value as Space)}><option value="vma">VMA（运行）</option><option value="lma">LMA（镜像）</option></select></label>
      <label>区域<select value={region} onChange={e=>setRegion(e.target.value)}><option value="">全部</option>{r.regions.map(x=><option key={x.name}>{x.name}</option>)}</select></label>
      <label>类别<select value={kind} onChange={e=>setKind(e.target.value)}><option value="locatable">可定位</option><option value="">全部（含非内存）</option>{kinds.map(t=><option key={t}>{t}</option>)}</select></label>
    </div>
    {addressError&&<p role="alert">地址格式无效：使用 0x 前缀十六进制或十进制</p>}
    {(section||module)&&<p className="chips">{section&&<button onClick={()=>setSection(undefined)}>Section = {section} ✕</button>}
      {module&&<button onClick={()=>setModule(undefined)}>模块 = {filter.moduleLabel??module} ✕</button>}</p>}
    <Grid rows={rows} columns={columns} select={setSel} selected={sel} label="符号表"/>
    {sel&&<section><h2>{sel.display_name??sel.name}</h2>{sel.display_name&&<p>原始名称 <code>{sel.name}</code></p>}
      <p>{sel.source??'源码未知'} · {sel.archive?`${sel.archive}(${sel.member})`:sel.object??'目标文件未知'}</p>
      <p>{sel.kind} · {sel.binding} · 来源 {sel.origin} · 原始值 {hex(sel.raw_address)} · {bytes(sel.size)} B · 表 {sel.table}</p>
      {sel.locatable&&<button onClick={()=>go(sel.address,'vma')}>VMA {hex(sel.address)}</button>}{' '}
      {sel.lma!=null&&<button onClick={()=>go(sel.lma!,'lma')}>LMA {hex(sel.lma)}</button>}
      {!sel.locatable&&<p>该符号不对应已分配内存（{sel.kind}），不参与地址反查。</p>}</section>}
  </>
}
