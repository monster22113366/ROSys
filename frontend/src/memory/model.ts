// Pure O02 logic shared by the views and by node:test. Semantics match rosys/memory/query.py.
import type {SymbolFilter} from './Symbols.tsx'
import type {Comparable,Index,Mod,Part,Region,Report,Section,Space,SymbolRow} from './types.ts'

export const hex=(v:number|null|undefined)=>v==null?'—':'0x'+v.toString(16).toUpperCase().padStart(8,'0')
export const bytes=(v:number)=>v.toLocaleString('en-US')
/** Parse "0x…" or decimal. Returns NaN for anything else (no silent truncation). */
export function parseAddress(text:string):number{
  const t=text.trim()
  if(!/^(0x[\da-f]+|\d+)$/i.test(t))return NaN
  const n=Number(t)
  return Number.isSafeInteger(n)?n:NaN
}

type Match='cover'|'exact'|null
function match(start:number|null,size:number,address:number):Match{
  if(start===null)return null
  if(size===0)return start===address?'exact':null
  return start<=address&&address<start+size?'cover':null
}

export interface Lookup {address:number; space:Space; sections:Section[]; section_markers:Section[]; symbols:(SymbolRow&{exact:boolean})[]}
export function lookup(r:Report,address:number,space:Space):Lookup{
  const sections:Section[]=[],section_markers:Section[]=[],symbols:(SymbolRow&{exact:boolean})[]=[]
  for(const s of r.sections){
    if(!s.alloc)continue
    const how=match(space==='vma'?s.vma:s.lma,s.size,address)
    if(how==='cover')sections.push(s);else if(how==='exact')section_markers.push(s)
  }
  for(const s of r.symbols){
    if(!s.locatable)continue
    const how=match(space==='vma'?s.address:s.lma,s.size,address)
    if(how)symbols.push({...s,exact:how==='exact'})
  }
  return {address,space,sections,section_markers,symbols}
}

/** Stable identity key for a module or contribution (kind, source, archive, member, object). */
export const moduleKey=(m:Pick<Mod,'kind'|'source'|'archive'|'member'|'object'>)=>
  JSON.stringify([m.kind,m.source,m.archive,m.member,m.object])
export const symbolModuleKey=(s:SymbolRow)=>s.object===null?null:JSON.stringify(['input',s.source,s.archive,s.member,s.object])
export function moduleLabel(m:Pick<Mod,'kind'|'archive'|'member'|'object'>){
  if(m.kind==='unknown')return '未知归属'
  if(m.kind==='linker')return '链接器生成'
  if(m.archive)return `${m.archive.split('/').pop()}(${m.member})`
  return (m.object??'unknown').split('/').pop()!
}

/** Region window used for drawing: the confirmed/fixed capacity, else the largest legal option. */
export const regionEnd=(r:Region)=>r.start+(r.capacity??r.max)
export const guaranteedEnd=(r:Region)=>r.start+(r.capacity??r.min)
export const findRegion=(r:Report,address:number)=>r.regions.find(x=>x.start<=address&&address<x.start+x.max)

/** Shared-pool partition rendered with explicit names in chip order (never Object.values order). */
export function partitionLabel(r:Report,option:Record<string,number>|null):string{
  if(!option)return '未确认'
  return r.regions.filter(x=>x.name in option).map(x=>`${x.name} ${option[x.name]/1024} KiB`).join(' / ')
}

export interface Lane<T> {item:T; lane:number}
/** Greedy interval lanes so overlapping sections are drawn on separate tracks. */
export function lanes<T>(items:T[],start:(t:T)=>number,end:(t:T)=>number):Lane<T>[]{
  const ends:number[]=[]
  return [...items].sort((a,b)=>start(a)-start(b)||end(a)-end(b)).map(item=>{
    let lane=ends.findIndex(e=>e<=start(item))
    if(lane<0){lane=ends.length;ends.push(0)}
    ends[lane]=end(item)
    return {item,lane}
  })
}

export interface Change {kind:string; key:string; name:string; changes:string[]; ambiguous:boolean; delta:number; before:Comparable[]; after:Comparable[]}
const KIND_ORDER:Record<string,number>={region:0,section:1,module:2,symbol:3}
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b)
/** Same algorithm as rosys.memory.query.diff_changes; order: kind, then key (code-unit order). */
export function diffIndex(old:Index,current:Index):Change[]{
  const keys=[...new Set([...Object.keys(old),...Object.keys(current)])]
  keys.sort((a,b)=>((KIND_ORDER[JSON.parse(a)[0]]??9)-(KIND_ORDER[JSON.parse(b)[0]]??9))||(a<b?-1:a>b?1:0))
  const rows:Change[]=[]
  for(const key of keys){
    const before=old[key]??[],after=current[key]??[]
    if(same(before,after))continue
    const sum=(v:Comparable[])=>v.reduce((t,x)=>t+x.size,0)
    const ambiguous=[...before,...after].some(x=>x.pairable===false)||(before.length>0&&after.length>0&&(before.length!==1||after.length!==1))
    const tags:string[]=[]
    if(!before.length||!after.length)tags.push(after.length?'added':'removed')
    else if(ambiguous)tags.push('ambiguous-group')
    else{
      if(before[0].size!==after[0].size)tags.push('resized')
      if(!same(before[0].addresses,after[0].addresses))tags.push('moved')
      if(!same(before[0].detail,after[0].detail))tags.push('attributes')
    }
    rows.push({kind:JSON.parse(key)[0],key,name:(before[0]??after[0]).name,changes:tags,ambiguous,delta:sum(after)-sum(before),before,after})
  }
  return rows
}
export const CHANGE_LABEL:Record<string,string>={added:'新增',removed:'删除','ambiguous-group':'同名组/歧义',resized:'大小变化',moved:'地址迁移',attributes:'属性变化'}

export function compatibility(a:Report,b:Report){
  const notes:string[]=[]
  if(a.chip!==b.chip)notes.push(`芯片不同（${a.chip} → ${b.chip}），区域差值仅供参考`)
  if(!same(a.confirmed_partition,b.confirmed_partition))notes.push('已确认共享划分不同，容量与可用量口径不同')
  const ldA=a.metadata?.inputs?.ld?.sha256,ldB=b.metadata?.inputs?.ld?.sha256
  if(ldA!==ldB)notes.push(ldA&&ldB?'链接脚本指纹不同，核对容量与归属口径':'有一侧缺少链接脚本身份')
  if(!a.complete)notes.push('基线报告统计不完整')
  if(!b.complete)notes.push('当前报告统计不完整')
  return {comparable:a.chip===b.chip&&same(a.confirmed_partition,b.confirmed_partition)&&(!ldA||!ldB||ldA===ldB),notes}
}

export function partsOf(r:Report,section:Section):Part[]{return r.contributions.filter(p=>p.section_id===section.id)}

export function spanUnion(spans:[number,number][]){
  let end=-Infinity,total=0
  for(const [a,b] of [...spans].sort((x,y)=>x[0]-y[0])){
    if(b<=end)continue
    total+=b-Math.max(a,end);end=b
  }
  return total
}

/** Folder path for a module: source tree, static library, unmapped object or unknown (A25). */
export function modulePath(m:Mod):string[]{
  if(m.kind==='unknown')return ['未知归属']
  if(m.kind==='linker')return ['链接器生成']
  if(m.source)return ['源码',...m.source.split('/').slice(0,-1)]
  if(m.archive)return ['静态库',m.archive.split('/').pop()!]
  return ['目标文件（无源码映射）',...(m.object??'').split('/').slice(0,-1).slice(-3)]
}

export interface Tile {name:string; value:number; filter:SymbolFilter;span?:[number,number]}
export const MODES=['Section','模块目录','目标文件','符号'] as const
export type Mode=typeof MODES[number]

export function tiles(r:Report,mode:Mode,regionName='',space:Space='vma'):Tile[]{
  const region=r.regions.find(x=>x.name===regionName)
  function clip(start:number|null,n:number):[number,number][]{
    if(start==null||n<=0)return []
    if(!region)return [[start,start+n]]
    const a=Math.max(start,region.start),b=Math.min(start+n,region.start+region.max)
    return b>a?[[a,b]]:[]
  }
  if(mode==='符号')return r.symbols.filter(s=>s.locatable).flatMap(s=>clip(space==='vma'?s.address:s.lma,s.size)
    .map(span=>({name:s.display_name??s.name,value:span[1]-span[0],span,filter:{text:s.name}})))
  if(mode==='Section')return r.sections.filter(s=>s.alloc).flatMap(s=>clip(space==='vma'?s.vma:s.lma,s.size)
    .map(([a,b])=>({name:s.name,value:b-a,filter:{section:s.name}})))
  const byObject=new Map<string,Report['modules'][number]>()
  const sectionById=new Map(r.sections.map(s=>[s.id,s]))
  for(const part of r.contributions){
    if(!['input','unknown','linker'].includes(part.kind))continue
    const section=sectionById.get(part.section_id)
    const start=space==='vma'?part.address:section?.lma==null?null:section.lma+part.address-section.vma
    const overlap=clip(start,part.size).reduce((n,[a,b])=>n+b-a,0)
    if(!overlap)continue
    const key=moduleKey(part),existing=byObject.get(key)
    if(existing)existing.size+=overlap
    else byObject.set(key,{...part,size:overlap})
  }
  const modules=[...byObject.values()]
  if(mode==='目标文件')return modules.map(m=>({name:moduleLabel(m),value:m.size,filter:m.kind==='input'?{module:moduleKey(m),moduleLabel:moduleLabel(m)}:{}}))
  const groups=new Map<string,number>()
  for(const m of modules){const name=modulePath(m).join('/');groups.set(name,(groups.get(name)??0)+m.size)}
  return [...groups].map(([name,value])=>({name,value,filter:{}}))
}
