import {useMemo} from 'react'
import {bytes,moduleKey,moduleLabel} from './model'
import type {Mod,Report} from './types'
import type {SymbolFilter} from './Symbols'

interface Node {name:string; size:number; children:Map<string,Node>; mod?:Mod}

/** Folder path for a module: source tree, static library, unmapped object or unknown (A25). */
export function modulePath(m:Mod):string[]{
  if(m.kind==='unknown')return ['未知归属']
  if(m.kind==='linker')return ['链接器生成']
  if(m.source)return ['源码',...m.source.split('/').slice(0,-1)]
  if(m.archive)return ['静态库',m.archive.split('/').pop()!]
  return ['目标文件（无源码映射）',...(m.object??'').split('/').slice(0,-1).slice(-3)]
}

function tree(modules:Mod[]){
  const root:Node={name:'',size:0,children:new Map()}
  for(const m of modules){
    let node=root
    root.size+=m.size
    const leaf=moduleKey(m)
    for(const name of [...modulePath(m),leaf]){
      if(!node.children.has(name))node.children.set(name,{name,size:0,children:new Map()})
      node=node.children.get(name)!;node.size+=m.size
    }
    node.mod=m
  }
  return root
}

function Branch({node,open}:{node:Node;open:(f:SymbolFilter)=>void}){
  const children=[...node.children.values()].sort((a,b)=>b.size-a.size||(a.name<b.name?-1:1))
  return <ul>{children.map(child=><li key={child.name}>{child.mod
    ?<button title={[child.mod.source,child.mod.archive,child.mod.member,child.mod.object].filter(Boolean).join('\n')}
        disabled={child.mod.kind!=='input'} onClick={()=>open({module:child.name,moduleLabel:moduleLabel(child.mod!)})}>
        {child.mod.source?child.mod.source.split('/').pop():moduleLabel(child.mod)}　{bytes(child.size)} B</button>
    :<details open={node.name===''&&child.name==='未知归属'}><summary>{child.name}　{bytes(child.size)} B</summary><Branch node={child} open={open}/></details>}</li>)}</ul>
}

export function Modules({r,open}:{r:Report;open:(f:SymbolFilter)=>void}){
  const root=useMemo(()=>tree(r.modules),[r])
  const sum=(kind:string)=>r.contributions.filter(p=>p.kind===kind).reduce((t,p)=>t+p.size,0)
  const sectionTotal=r.sections.filter(s=>s.alloc).reduce((t,s)=>t+s.size,0)
  const unknown=r.contributions.filter(p=>p.kind==='unknown')
  const balanced=root.size+sum('fill')+sum('reserved')===sectionTotal
  const ranked=useMemo(()=>r.modules.filter(m=>m.kind==='input').slice().sort((a,b)=>b.size-a.size).slice(0,10),[r])
  const top=ranked[0]?.size??1
  return <section><h2>实际链接贡献 <small>按 MAP 输入行归属；点击叶节点查看该模块的符号</small></h2>
    <p className={balanced?undefined:'bad'}>模块 {bytes(root.size)} B + 填充 {bytes(sum('fill'))} B + 预留 {bytes(sum('reserved'))} B
      {balanced?' = ':' ≠ '}已分配 Section 合计 {bytes(sectionTotal)} B</p>
    {unknown.length>0&&<p>未知归属 {unknown.length} 段：{[...new Set(unknown.map(p=>p.reason))].join('、')}（contested=多个归属竞争，uncovered=MAP 未覆盖）。</p>}
    {ranked.length>0&&<div className="module-ranking" aria-label="模块占用排行">{ranked.map(m=><div key={moduleKey(m)}
      title={m.source??m.object??undefined}><button onClick={()=>open({module:moduleKey(m),moduleLabel:moduleLabel(m)})}>{moduleLabel(m)}</button>
      <span className="module-bar"><i style={{width:100*m.size/top+'%'}}/></span><span>{bytes(m.size)} B</span></div>)}</div>}
    <Branch node={root} open={open}/></section>
}
