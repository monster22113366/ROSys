import {useEffect,useMemo,useRef,useState} from 'react'
import * as echarts from 'echarts/core'
import {TreemapChart} from 'echarts/charts'
import {TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {bytes,spanUnion,tiles,MODES,type Mode,type Tile} from './model'
import {useWorkspaceState} from '../shared/WorkspaceState'
import type {Report,Space} from './types'
import type {SymbolFilter} from './Symbols'
echarts.use([TreemapChart,TooltipComponent,CanvasRenderer])

export function Treemap({r,open}:{r:Report;open:(f:SymbolFilter)=>void}){
  const [mode,setMode]=useWorkspaceState<Mode>('treemap mode','Section'),[selected,select]=useState<Tile>(),ref=useRef<HTMLDivElement>(null)
  const [region,setRegion]=useWorkspaceState('treemap region',''),[query,search]=useWorkspaceState('treemap search','')
  const [space,setSpace]=useWorkspaceState<Space>('treemap space','vma')
  const tilesInRegion=useMemo(()=>tiles(r,mode,region,space),[r,mode,region,space])
  const data=useMemo(()=>tilesInRegion.filter(x=>x.name.toLowerCase().includes(query.toLowerCase())).sort((a,b)=>b.value-a.value),[tilesInRegion,query])
  const total=data.reduce((t,x)=>t+x.value,0)
  const denominator=total
  useEffect(()=>{
    if(!ref.current)return
    const chart=echarts.init(ref.current)
    chart.setOption({animation:false,color:['#426ba3','#675b9a','#3d7588','#536496','#426f75','#725d89'],
      tooltip:{renderMode:'richText',confine:true},series:[{type:'treemap',data,nodeClick:false,roam:true,breadcrumb:{show:false},
      left:0,right:0,top:0,bottom:0,label:{show:true,overflow:'truncate',formatter:'{b}\n{c} B'},itemStyle:{borderColor:'#232a40',borderWidth:2,gapWidth:2},
      emphasis:{itemStyle:{borderColor:'#e0af68',borderWidth:3}}}]})
    chart.on('click',p=>select(p.data as Tile))
    const observer=new ResizeObserver(()=>chart.resize());observer.observe(ref.current)
    return ()=>{observer.disconnect();chart.dispose()}
  },[data])
  const unique=mode==='符号'?spanUnion(data.flatMap(row=>row.span?[row.span]:[])):0
  return <>
    <div className="toolbar"><label>按维度查看<select value={mode} onChange={e=>{setMode(e.target.value as Mode);select(undefined)}}>{MODES.map(x=><option key={x}>{x}</option>)}</select></label>
      <label>Treemap 区域<select value={region} onChange={e=>{setRegion(e.target.value);select(undefined)}}><option value="">全部区域</option>
        {r.regions.map(r=><option key={r.name}>{r.name}</option>)}</select></label>
      <label>Treemap 地址空间<select value={space} onChange={e=>{setSpace(e.target.value as Space);select(undefined)}}><option value="vma">VMA</option><option value="lma">LMA</option></select></label>
      <label>搜索对象<input value={query} onChange={e=>{search(e.target.value);select(undefined)}}/></label>
      <span>{data.length} 块，显示 {bytes(total)} B · 百分比分母 {bytes(denominator)} B</span></div>
    <div className="chart" ref={ref} role="img" aria-label={`${mode} Treemap`}/>
    {mode==='符号'&&<p>当前 {space.toUpperCase()} 选区的符号面积合计 {bytes(total)} B，区间并集去重后 {bytes(unique)} B。</p>}
    {mode!=='符号'&&mode!=='Section'&&<p>模块面积来自 MAP 归属字节，包含链接器生成内容和未知归属，排除填充与预留。</p>}
    {selected&&<section aria-label="选中的 Treemap 对象"><h2>{selected.name}</h2><p>{bytes(selected.value)} B · {denominator?(selected.value/denominator*100).toFixed(2)+'%':'—'}</p>
      {Object.keys(selected.filter).length>0&&<button onClick={()=>open(selected.filter)}>浏览相关符号</button>}</section>}
  </>
}
