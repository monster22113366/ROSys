import {useEffect,useRef,useState} from 'react'
import {Shell} from '../shared/Shell'
import {Overview} from './Overview'
import {Layout,type Focus} from './Layout'
import {GlobalMap} from './GlobalMap'
import {useWorkspaceState} from '../shared/WorkspaceState'
import {Symbols,type SymbolFilter} from './Symbols'
import {Modules} from './Modules'
import {Treemap} from './Treemap'
import {Difference} from './Difference'
import {findRegion} from './model'
import type {Report,Space} from './types'

export const MEMORY_TABS=['内存总览','地址布局','Treemap','符号浏览器','模块树','构建差异'] as const
export type MemoryTab=typeof MEMORY_TABS[number]

/** The six O02 views. Embeddable: the workbench reuses it inside a dock panel. */
export function MemoryViews({r,tab,select}:{r:Report;tab:MemoryTab;select:(t:MemoryTab)=>void}){
  const [filter,setFilter]=useWorkspaceState<SymbolFilter>('symbol filter',{})
  const [focus,setFocus]=useWorkspaceState<Focus>('address focus',{region:r.regions[0].name,address:r.regions[0].start,space:'vma'})
  const carried=useRef(false)
  const open=(f:SymbolFilter)=>{carried.current=true;setFilter(f);select('符号浏览器')}
  // Sidebar navigation starts from an unfiltered symbol list; only cross-view links carry a filter.
  useEffect(()=>{if(tab==='符号浏览器'&&!carried.current)setFilter({});carried.current=false},[tab])
  function go(address:number,space:Space){
    const region=findRegion(r,address)
    if(region){setFocus({region:region.name,address,space});select('地址布局')}
  }
  return <>
    {tab==='内存总览'&&<Overview r={r} go={name=>go(r.regions.find(x=>x.name===name)!.start,'vma')}/>}
    {tab==='地址布局'&&<><GlobalMap r={r} space={focus.space} focus={focus} select={setFocus}/>
      <Layout r={r} focus={focus} setFocus={setFocus} showSymbols={section=>open({section})}/></>}
    {tab==='符号浏览器'&&<Symbols r={r} filter={filter} go={go}/>}
    {tab==='Treemap'&&<Treemap r={r} open={open}/>}
    {tab==='模块树'&&<Modules r={r} open={open}/>}
    {tab==='构建差异'&&<Difference r={r}/>}
  </>
}

export function MemoryApp({r}:{r:Report}){
  const [tab,select]=useState<MemoryTab>('内存总览')
  return <Shell feature={{id:'O02',title:'静态内存分析'}} tabs={MEMORY_TABS} tab={tab} select={select} project={r.metadata.project_name}
    status={r.complete?undefined:<span className="bad">统计不完整</span>}>
    <MemoryViews r={r} tab={tab} select={select}/></Shell>
}
