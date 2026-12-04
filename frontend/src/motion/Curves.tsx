import {useEffect,useMemo,useRef} from 'react'
import * as echarts from 'echarts/core'
import {LineChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent,MarkLineComponent,DataZoomComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import type {MotionDoc} from './types'
echarts.use([LineChart,GridComponent,TooltipComponent,LegendComponent,MarkLineComponent,DataZoomComponent,CanvasRenderer])

const PALETTE=['#7aa2f7','#9ece6a','#e0af68','#f7768e','#bb9af7','#7dcfff','#ff9e64','#73daca']

/** Full-resolution series; ECharts LTTB thins only what is drawn (raw data untouched). */
export function Curves({doc,names,t,t0,seek}:{doc:MotionDoc;names:string[];t:number;t0:number;seek:(t:number)=>void}){
  const ref=useRef<HTMLDivElement>(null),chart=useRef<echarts.ECharts|undefined>(undefined)
  const series=useMemo(()=>names.map((name,i)=>{
    const s=doc.signals.find(x=>x.name===name&&true)!
    const times=doc.groups[s.group].t
    const data:[number,number|null][]=[]
    for(let k=0;k<times.length;k++){const tk=times[k];if(tk!==null)data.push([(tk-t0)/1e6,s.values[k]])}
    return {name:`${s.name} [${s.unit}] · ${s.kind}`,type:'line' as const,data,showSymbol:false,sampling:'lttb' as const,
      connectNulls:false,lineStyle:{width:1.2,type:s.kind==='commanded'||s.kind==='virtual'?'dashed' as const:'solid' as const},color:PALETTE[i%PALETTE.length]}
  }),[doc,names,t0])
  useEffect(()=>{
    const c=echarts.init(ref.current!);chart.current=c
    c.getZr().on('click',e=>{const [x]=c.convertFromPixel({gridIndex:0},[e.offsetX,e.offsetY]) as number[];if(Number.isFinite(x))seek(t0+x*1e6)})
    const ro=new ResizeObserver(()=>c.resize());ro.observe(ref.current!)
    return ()=>{ro.disconnect();c.dispose();chart.current=undefined}
  },[t0,seek])
  useEffect(()=>{chart.current?.setOption({animation:false,backgroundColor:'transparent',textStyle:{color:'#c0caf5'},
    grid:{left:56,right:16,top:42,bottom:54},legend:{type:'scroll',top:4,textStyle:{color:'#c0caf5'}},
    tooltip:{trigger:'axis',renderMode:'richText',confine:true},
    xAxis:{type:'value',name:'s',axisLine:{lineStyle:{color:'#565f89'}},splitLine:{show:false}},
    yAxis:{type:'value',scale:true,axisLine:{lineStyle:{color:'#565f89'}},splitLine:{lineStyle:{color:'#2a2f45'}}},
    dataZoom:[{type:'inside'},{type:'slider',height:18,bottom:8}],
    series:series.map((s,i)=>i===0?{...s,markLine:{silent:true,symbol:'none',animation:false,lineStyle:{color:'#ff9e64'},label:{show:false},data:[{xAxis:(t-t0)/1e6}]}}:s)},{replaceMerge:['series']})},[series])
  useEffect(()=>{if(series.length)chart.current?.setOption({series:[{markLine:{data:[{xAxis:(t-t0)/1e6}]}}]},{lazyUpdate:true})},[t,t0,series.length])
  return <div className="curves" ref={ref} role="img" aria-label="时间曲线"/>
}
