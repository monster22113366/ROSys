import {EXECUTION_TABS,ExecutionViews,type ExecutionTab} from './ExecutionViews'
import {useEffect,useMemo,useRef,useState} from 'react'
import type {ColumnDef} from '@tanstack/react-table'
import * as echarts from 'echarts/core'
import {BarChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,DataZoomComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {Shell} from '../shared/Shell'
import {Grid} from '../shared/Grid'
import {histogram} from './histogram'
import {ctxName,type Profile,type Stat} from './types'
echarts.use([BarChart,GridComponent,TooltipComponent,DataZoomComponent,CanvasRenderer])

const TABS=['函数表','分布','时间线','调用关系','说明与预算'] as const
export type Tab=typeof TABS[number]
const f2=(v?:number|null)=>v==null?'—':v.toFixed(2)
const columns:ColumnDef<Stat,any>[]=[{accessorKey:'zone',header:'区间'},{accessorKey:'count',header:'完整次数'},{accessorKey:'incomplete',header:'不完整'},
  {accessorKey:'mean_us',header:'平均 µs',cell:c=>f2(c.getValue())},{accessorKey:'p50_us',header:'中位 µs',cell:c=>f2(c.getValue())},
  {accessorKey:'min_us',header:'最小 µs',cell:c=>f2(c.getValue())},{accessorKey:'max_us',header:'最大 µs',cell:c=>f2(c.getValue())},
  {accessorKey:'total_us',header:'合计 µs',cell:c=>f2(c.getValue())},{accessorKey:'exclusive_mean_us',header:'独占平均 µs',cell:c=>f2(c.getValue())},
  {accessorKey:'preempted_total_us',header:'被抢占 µs',cell:c=>c.getValue()==null?'未知':f2(c.getValue())},{id:'ctx',header:'上下文',accessorFn:s=>s.contexts.map(c=>typeof c==='number'?ctxName(c):c).join(', ')}]

function useChart(option:echarts.EChartsCoreOption){
  const ref=useRef<HTMLDivElement>(null)
  useEffect(()=>{const c=echarts.init(ref.current!);c.setOption(option);const ro=new ResizeObserver(()=>c.resize());ro.observe(ref.current!)
    return ()=>{ro.disconnect();c.dispose()}},[option])
  return ref
}

function Distribution({p}:{p:Profile}){
  const zones=Object.keys(p.stats).filter(z=>p.stats[z].count>0)
  const [zone,setZone]=useState(zones[0]??'')
  const option=useMemo(()=>{
    const us=1e6/p.clock_hz
    const h=histogram(p.calls.filter(c=>c.zone===zone&&c.complete).map(c=>c.inclusive!*us))
    return {animation:false,textStyle:{color:'#c0caf5'},grid:{left:56,right:16,top:20,bottom:40},tooltip:{trigger:'axis',renderMode:'richText'},
      xAxis:{type:'category',name:'µs',data:h.counts.map((_,i)=>h.edges[i].toFixed(1))},yAxis:{type:'value',name:'次数'},
      series:[{type:'bar',data:h.counts,itemStyle:{color:'#7aa2f7'}}]}},[p,zone])
  const ref=useChart(option)
  return <><div className="toolbar"><label>区间<select value={zone} onChange={e=>setZone(e.target.value)}>{zones.map(z=><option key={z}>{z}</option>)}</select></label>
    <span>包含时间（inclusive）分布；不完整调用不计入</span></div><div className="chart" ref={ref} role="img" aria-label="耗时分布"/></>
}

function Timeline({p}:{p:Profile}){
  return <section><h2>CPU 实际执行时间线</h2><p>旧 RPRF 只提供已插桩调用事件。整个观察窗口的 CPU 执行状态未知。</p>
    <div className="cpu-unknown" role="img" aria-label="整段 CPU 执行未知">未知 · {p.budget.span_s==null?'跨段时长未知':(p.budget.span_s*1e6).toLocaleString()+' µs'}</div></section>
}

export const PROFILE_TABS=TABS
export function ProfileViews({p,tab}:{p:Profile;tab:Tab}){
  const stats=useMemo(()=>Object.values(p.stats),[p])
  const measured=p.source==='measured'
  return <>
    {!measured&&<p className="banner synthetic">数据来源：{p.source}。不是 MCU 实测，不能代表真实开销或 500 Hz 控制影响。</p>}
    {tab==='函数表'&&<Grid rows={stats} columns={columns} label="区间统计"/>}
    {tab==='分布'&&<Distribution p={p}/>}
    {tab==='时间线'&&<Timeline p={p}/>}
    {tab==='调用关系'&&<section><h2>父 → 子（同上下文嵌套）</h2><table><thead><tr><th>父</th><th>子</th><th>次数</th><th>子合计 µs</th></tr></thead>
      <tbody>{p.edges.map(e=><tr key={e.parent+e.child}><td>{e.parent}</td><td>{e.child}</td><td>{e.count}</td><td>{e.total_us.toFixed(2)}</td></tr>)}</tbody></table></section>}
    {tab==='说明与预算'&&<>
      <section><h2>语义</h2><ul className="diagnostics">{Object.entries(p.semantics).map(([k,v])=><li key={k}><code>{k}</code> {v}</li>)}</ul></section>
      <section><h2>丢弃与错误</h2><p>丢弃记录 {p.dropped_total}（溢出 {p.overflows.length} 次）；配对问题 {JSON.stringify(p.problems)}；解码错误 {JSON.stringify(p.decode_errors)}</p></section>
      <section><h2>带宽与开销</h2>{p.common_time_axis===false&&<p>包段之间无法对齐。Perfetto 按独立时间段导出。</p>}<p>{p.budget.records} 条记录 / {p.budget.span_s?.toFixed(3)??'未知'} s = {p.budget.bytes_per_s?.toFixed(0)??'—'} B/s
        {p.budget.link_fraction!=null?`，占链路 ${(p.budget.link_fraction*100).toFixed(1)}%`:''}</p>
        <p>每对 begin/end 开销 {p.overhead.pair_cycles??'未知'} 周期（{f2(p.overhead.pair_us)} µs）。{p.overhead.note}</p>
        <p>时钟关联：{p.clock_sync?`${p.clock_sync.points} 个同步点，速率比 ${p.clock_sync.rate_ratio?.toFixed(6)}。${p.clock_sync.note}`:'无 CLOCK 记录，无法与外部时间轴关联'}</p>
        <p>输入 SHA-256 {p.input_sha256}。完整 Perfetto 轨迹见同目录 trace.perfetto.json（可在 ui.perfetto.dev 打开）。</p></section></>}
  </>
}

export function ProfileApp({p}:{p:Profile}){
  const [tab,select]=useState<Tab>('函数表')
  const [execution,selectExecution]=useState<ExecutionTab>('性能总览')
  const [other,compare]=useState<Profile>(),[error,fail]=useState('')
  if(p.execution_model)return <Shell feature={{id:'O04',title:'动态性能分析'}} tabs={EXECUTION_TABS} tab={execution}
    select={selectExecution} project={p.experiment??'性能记录'}>
    {execution==='性能对比'&&<div className="toolbar"><label>本地性能数据 profile.json<input type="file" accept=".json,application/json" onChange={async e=>{
      const file=e.currentTarget.files?.[0];if(!file)return
      try{
        if(file.size>256*1024*1024)throw Error('文件超过 256 MiB')
        const value=JSON.parse(await file.text()) as Profile
        if(value?.execution_model!==p.execution_model||typeof value.stats!=='object'||!value.stats||!value.cpu||!Array.isArray(value.intervals)||!Array.isArray(value.calls)||
          !Number.isFinite(value.cpu.duration_us)||value.cpu.duration_us<=0)throw Error('请选择 ROSys 同契约性能归档中的 profile.json')
        compare(value);fail('')
      }catch(x){compare(undefined);fail(x instanceof Error?x.message:String(x))}
    }}/></label>{other&&<button onClick={()=>compare(undefined)}>移除比较记录</button>}</div>}
    {error&&<p className="banner bad" role="alert">{error}</p>}
    <ExecutionViews p={p} tab={execution} select={selectExecution} other={other}/></Shell>
  return <Shell feature={{id:'O04',title:'动态性能分析'}} tabs={TABS} tab={tab} select={select} project={`${p.clock_hz/1e6} MHz`}
    status={p.source==='measured'?undefined:<span className="bad">{p.source==='synthetic'?'合成数据':'宿主模拟'}，非 MCU 实测</span>}>
    <ProfileViews p={p} tab={tab}/></Shell>
}
