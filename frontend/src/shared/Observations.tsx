import {createContext,useContext,useEffect,useId,useMemo,useRef} from 'react'
import {useWorkspaceState} from './WorkspaceState'
import {envelope,seriesDomain,type Curve} from './series'
import {duration,fileSize,frequency} from './units'
export type {Curve} from './series'
import * as echarts from 'echarts/core'
import {LineChart, BarChart} from 'echarts/charts'
import {DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'

echarts.use([LineChart, BarChart, DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, CanvasRenderer])
export const palette=['#7aa2f7','#bb9af7','#9ece6a','#e0af68','#7dcfff','#f7768e','#ff9e64']
export const fmt=(n:number|null|undefined,digits=1)=>n==null?'—':n.toLocaleString('en-US',{maximumFractionDigits:digits})
export const pct=(n:number|null|undefined)=>n==null?'—':fmt(n*100,2)+'%'
export const elapsed=(us:number)=>fmt(us,3)+' µs'

function axisValue(value:number,unit:string){
  if(unit==='µs'||unit==='us')return duration(value)
  if(unit==='B')return fileSize(value)
  if(unit==='Hz')return frequency(value)
  return fmt(value,4)
}

export function Ring({name,ratio,fraction,caption,onClick,quality=false}:{name:string;ratio:number|null;fraction:string;caption:string;quality?:boolean;onClick?:()=>void}){
  const color=ratio==null?'#737aa2':quality?(ratio===1?'#9ece6a':'#e0af68'):ratio>=.85?'#f7768e':ratio>=.60?'#e0af68':'#7aa2f7'
  const value=pct(ratio)
  const content=<><strong>{name}</strong><svg viewBox="0 0 140 140" aria-hidden="true">
    <circle cx="70" cy="70" r="52" fill="none" stroke="#414868" strokeWidth="10"/>
    {ratio!=null&&<circle cx="70" cy="70" r="52" fill="none" stroke={color}
      strokeWidth="10" strokeLinecap="round" pathLength="100" strokeDasharray={`${Math.max(0,Math.min(100,ratio*100))} 100`}
      transform="rotate(-90 70 70)"/>}
    <text x="70" y="74" textAnchor="middle" className="ring-value">{value}</text>
    <text x="70" y="92" textAnchor="middle" className="ring-caption">{caption}</text>
  </svg><b>{fraction}</b></>
  return onClick?<button className="resource-ring" onClick={onClick} aria-label={name+' '+value+' '+fraction}>{content}</button>:
    <article className="resource-ring" aria-label={name+' '+value+' '+fraction}>{content}</article>
}

export type TimeRange=[number,number]
const ChartTime=createContext<{range:TimeRange|null;set:(r:TimeRange|null)=>void}|null>(null)

export function useChartTime(key:string){
  const [range,set]=useWorkspaceState<TimeRange|null>(key,null)
  return {range,set}
}
export const ChartTimeProvider=ChartTime.Provider

export function Chart({series,label,xUnit='s',cursor,onCursor,zoom=true,range,yRange,bar=false,id,heading,controls=true}:{
  series:Curve[];label:string;xUnit?:string;cursor?:number;onCursor?:(x:number)=>void;zoom?:boolean;
  range?:TimeRange;yRange?:[number|undefined,number|undefined];bar?:boolean;id?:string;heading?:string;controls?:boolean
}){
  const instance=useId(),key=id??label
  const host=useRef<HTMLDivElement>(null)
  const current=useRef<echarts.EChartsType|null>(null)
  const linked=useContext(ChartTime)
  const [local,change]=useWorkspaceState<TimeRange|null>(key+'/zoom',null)
  const [height,setHeight]=useWorkspaceState(key+'/height',290)
  const [folded,fold]=useWorkspaceState(key+'/folded',false)
  const [legend,setLegend]=useWorkspaceState<Record<string,boolean>>(key+'/legend',{})
  const selected=linked?linked.range:local
  const setSelected=linked?linked.set:change
  const domain=useMemo(()=>range??seriesDomain(series),[range,series])
  const ready=series.length>0&&!folded
  const handlers=useRef({onCursor,setSelected,setLegend,domain})
  handlers.current={onCursor,setSelected,setLegend,domain}
  useEffect(()=>{
    if(!ready||!host.current)return
    const element=host.current
    const chart=echarts.init(element)
    current.current=chart
    const observer=new ResizeObserver(()=>{if(element.clientWidth&&element.clientHeight)chart.resize()})
    observer.observe(element)
    chart.getZr().on('click',e=>{
      if(!chart.containPixel('grid',[e.offsetX,e.offsetY]))return
      const x=chart.convertFromPixel({xAxisIndex:0},e.offsetX)
      if(typeof x==='number'&&Number.isFinite(x))handlers.current.onCursor?.(x)
    })
    chart.on('legendselectchanged',event=>handlers.current.setLegend((event as unknown as {selected:Record<string,boolean>}).selected))
    chart.on('datazoom',event=>{
      const raw=event as unknown as {start?:number;end?:number;batch?:{start?:number;end?:number}[]}
      const limits=raw.batch?.[0]??raw
      const d=handlers.current.domain
      if(!d||limits.start==null||limits.end==null)return
      const width=d[1]-d[0]
      handlers.current.setSelected(limits.start<=0&&limits.end>=100?null:[
        d[0]+width*limits.start/100,d[0]+width*limits.end/100])
    })
    return ()=>{observer.disconnect();chart.dispose();current.current=null}
  },[ready])
  const xMin=domain?.[0],xMax=domain?.[1]
  const min=yRange?.[0],max=yRange?.[1]
  useEffect(()=>{
    if(!ready)return
    const units=[...new Set(series.map(s=>s.unit||'原始值'))]
    const zoomRange=selected&&xMin!=null&&xMax!=null?[Math.max(xMin,selected[0]),Math.min(xMax,selected[1])]:null
    const valid=zoomRange&&zoomRange[0]<zoomRange[1]
    const window=valid?{startValue:zoomRange[0],endValue:zoomRange[1],rangeMode:['value','value']}:{start:0,end:100,rangeMode:['percent','percent']}
    current.current?.setOption({
      animation:false,color:palette,textStyle:{color:'#c0caf5'},
      legend:{textStyle:{color:'#a9b1d6'},type:'scroll',top:4,selected:legend},
      grid:{left:62,right:24+Math.max(0,units.length-1)*48,top:49,bottom:zoom?58:38},
      tooltip:{trigger:'axis',renderMode:'richText',axisPointer:{type:'cross'},confine:true},
      xAxis:{type:'value',name:xUnit,nameLocation:'middle',nameGap:22,scale:true,min:xMin,max:xMax,
        axisLabel:{color:'#a9b1d6'},splitLine:{lineStyle:{color:'#32384f'}}},
      yAxis:units.map((unit,i)=>({id:unit,type:'value',name:unit,scale:true,position:i?'right':'left',offset:Math.max(0,i-1)*44,
        min:units.length===1?min:undefined,max:units.length===1?max:undefined,
        axisLabel:{color:'#a9b1d6',formatter:(value:number)=>axisValue(value,unit)},splitLine:{show:i===0,lineStyle:{color:'#32384f'}}})),
      dataZoom:zoom?[{id:'inside',type:'inside',filterMode:'none',...window},{id:'slider',type:'slider',filterMode:'none',height:15,bottom:7,showDetail:false,...window}]:[],
      series:series.map(s=>({id:s.name,type:bar?'bar':'line',name:s.name,yAxisIndex:units.indexOf(s.unit||'原始值'),
        data:bar?s.data:envelope(s.data,12000),showSymbol:false,connectNulls:false,
        lineStyle:{width:1.6,type:s.style??'solid'},itemStyle:s.color?{color:s.color}:undefined}))
    },{replaceMerge:['series','yAxis'],silent:true})
  },[series,xMin,xMax,min,max,zoom,xUnit,bar,selected,ready,legend])
  useEffect(()=>{
    if(!ready)return
    current.current?.setOption({series:[{id:series[0].name,markLine:{silent:true,symbol:'none',
      label:{show:false},lineStyle:{color:'#e0af68'},data:cursor==null?[]:[{xAxis:cursor}]}}]},{lazyUpdate:true,silent:true})
  },[cursor,ready,series])
  if(!series.length)return <p className="empty">暂无可绘制数据</p>
  return <div className="chart-workspace">
    {(controls||heading)&&<div className="chart-controls">{heading&&<strong>{heading}</strong>}
      {controls&&<><button onClick={()=>fold(v=>!v)}>{folded?'展开图表':'折叠图表'}</button>
        {zoom&&!folded&&<button onClick={()=>setSelected(null)} disabled={!selected}>恢复全局范围</button>}
        {!folded&&<label>高度<select aria-label={label+'高度'} value={height} onChange={e=>setHeight(Number(e.target.value))}>
          <option value={210}>紧凑</option><option value={290}>标准</option><option value={430}>展开</option>
        </select></label>}</>}
    </div>}
    {!folded&&<div className="chart observation-chart" role="img" aria-label={label} ref={host}
      data-chart={instance} data-domain={domain?.join(',')} data-window={selected?.join(',')??'all'} style={{height}}/>}
  </div>
}
