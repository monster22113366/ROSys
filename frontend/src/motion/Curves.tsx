import {useMemo} from 'react'
import {Chart,ChartTimeProvider,useChartTime,type Curve} from '../shared/Observations'
import {groupCurves,seriesDomain} from '../shared/series'
import type {MotionDoc} from './types'

export function MotionCurves({curves,cursor,seek}:{curves:Curve[];cursor?:number;seek?:(t:number)=>void}){
  const viewport=useChartTime('spatial chart viewport')
  const domain=useMemo(()=>seriesDomain(curves),[curves])
  return <ChartTimeProvider value={viewport}><div className="curves" style={{height:'auto'}} aria-label="时间曲线">
    {groupCurves(curves,false).map(([key,series])=><Chart key={key} id={'motion '+key} series={series} range={domain}
      heading={key+(series.some(curve=>curve.data.some(([,v])=>v==null))?' · 含缺测或无效数据':'')} label={'时间曲线 '+key} cursor={cursor} onCursor={seek} xUnit="实验相对时间 (s)"/>)}
    {!curves.length&&<p className="empty">选择需要关联的信号。</p>}
  </div></ChartTimeProvider>
}

export function Curves({doc,names,t,t0,seek}:{doc:MotionDoc;names:string[];t:number;t0:number;seek:(t:number)=>void}){
  const curves=useMemo(()=>doc.signals.filter(s=>names.includes(s.name)).map(s=>{
    const command=s.kind==='commanded'||s.kind==='virtual'
    const data:Curve['data']=[]
    const group=doc.groups[s.group]
    let previous:number|undefined
    for(const [i,stamp] of group.t.entries()){
      if(stamp===null)continue
      const limit=group.stale_after_us??(group.hz?3e6/group.hz:1e6)
      if(previous!=null&&stamp-previous>limit)data.push([(previous+limit-t0)/1e6,null])
      data.push([(stamp-t0)/1e6,s.values[i]])
      previous=stamp
    }
    return {name:s.name,unit:s.unit,group:s.group,data,style:command?'dashed':'solid',color:command?'#9ece6a':undefined} as Curve
  }),[doc,names,t0])
  return <MotionCurves curves={curves} cursor={(t-t0)/1e6} seek={x=>seek(t0+x*1e6)}/>
}
