import {useEffect,useMemo,useRef,useState} from 'react'
import * as echarts from 'echarts/core'
import {TreemapChart} from 'echarts/charts'
import {TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {bytes,moduleKey,moduleLabel} from './model'
import {modulePath} from './Modules'
import type {Report} from './types'
import type {SymbolFilter} from './Symbols'
echarts.use([TreemapChart,TooltipComponent,CanvasRenderer])

interface Tile {name:string; value:number; filter:SymbolFilter}
const MODES=['Section','模块目录','目标文件','符号'] as const
type Mode=typeof MODES[number]

export function tiles(r:Report,mode:Mode):Tile[]{
  if(mode==='符号')return r.symbols.filter(s=>s.locatable&&s.size>0).map(s=>({name:s.name,value:s.size,filter:{text:s.name}}))
  if(mode==='Section')return r.sections.filter(s=>s.alloc&&s.size>0).map(s=>({name:s.name,value:s.size,filter:{section:s.name}}))
  if(mode==='目标文件')return r.modules.map(m=>({name:moduleLabel(m),value:m.size,filter:m.kind==='input'?{module:moduleKey(m),moduleLabel:moduleLabel(m)}:{}}))
  const groups=new Map<string,number>()
  for(const m of r.modules){const name=modulePath(m).join('/');groups.set(name,(groups.get(name)??0)+m.size)}
  return [...groups].map(([name,value])=>({name,value,filter:{}}))
}

export function Treemap({r,open}:{r:Report;open:(f:SymbolFilter)=>void}){
  const [mode,setMode]=useState<Mode>('Section'),[selected,select]=useState<Tile>(),ref=useRef<HTMLDivElement>(null)
  const data=useMemo(()=>tiles(r,mode),[r,mode])
  const total=data.reduce((t,x)=>t+x.value,0)
  useEffect(()=>{
    if(!ref.current)return
    const chart=echarts.init(ref.current)
    chart.setOption({animation:false,color:['#426ba3','#675b9a','#3d7588','#536496','#426f75','#725d89'],
      tooltip:{renderMode:'richText',confine:true},series:[{type:'treemap',data,nodeClick:false,roam:true,breadcrumb:{show:false},
      left:0,right:0,top:0,bottom:0,label:{show:true,formatter:'{b}\n{c} B'},itemStyle:{borderColor:'#232a40',borderWidth:2,gapWidth:2}}]})
    chart.on('click',p=>select(p.data as Tile))
    const observer=new ResizeObserver(()=>chart.resize());observer.observe(ref.current)
    return ()=>{observer.disconnect();chart.dispose()}
  },[data])
  const flash=r.regions.reduce((t,x)=>t+(x.symbol_union??0),0)
  return <>
    <div className="toolbar"><label>按维度查看<select value={mode} onChange={e=>{setMode(e.target.value as Mode);select(undefined)}}>{MODES.map(x=><option key={x}>{x}</option>)}</select></label>
      <span>{data.length} 块，合计 {bytes(total)} B</span></div>
    <div className="chart" ref={ref} role="img" aria-label={`${mode} Treemap`}/>
    {mode==='符号'&&<p>符号面积是 ELF st_size，不是物理占用：同址别名和重叠符号会重复计面积（面积合计 {bytes(total)} B，去重后 {bytes(flash)} B）。</p>}
    {mode!=='符号'&&mode!=='Section'&&<p>模块面积来自 MAP 输入行的唯一归属字节，已排除填充与预留；“未知归属”单独成块。</p>}
    {selected&&<section><h2>{selected.name}</h2><p>{bytes(selected.value)} B</p>
      {Object.keys(selected.filter).length>0&&<button onClick={()=>open(selected.filter)}>浏览相关符号</button>}</section>}
  </>
}
