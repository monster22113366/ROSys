import {useEffect,useMemo,useRef,useState} from 'react'
import {Chart,ChartTimeProvider,Ring,elapsed,fmt,pct,useChartTime,type Curve} from '../shared/Observations'
import {WorkspaceScope,useWorkspaceState} from '../shared/WorkspaceState'
import {duration,fileSize,frequency} from '../shared/units'
import {aggregateCpu,firstInterval as first} from './cpu'
import {histogram} from './histogram'
import type {Interval,Profile} from './types'

export const EXECUTION_TABS=['性能总览','函数性能','执行追踪','性能对比','动态内存','实时性'] as const
export type ExecutionTab=typeof EXECUTION_TABS[number]
type Range=[number,number]
const names={task:'任务',function:'函数',isr:'中断',idle:'空闲',unknown:'未知'}
const seconds=(t:number,p:Profile)=>(t-p.t0)/1e6

function selection(rows:Interval[],a:number,b:number){
  const by=new Map<string,Interval&{us:number}>()
  let busy=0,idle=0,unknown=0
  for(let i=first(rows,a);i<rows.length&&rows[i].start_us<b;i++){
    const r=rows[i],us=Math.min(b,r.end_us)-Math.max(a,r.start_us)
    if(r.kind==='idle')idle+=us
    else if(r.kind==='unknown')unknown+=us
    else busy+=us
    const key=JSON.stringify([r.context,r.kind,r.name])
    const row=by.get(key)
    if(row)row.us+=us
    else by.set(key,{...r,us})
  }
  unknown+=Math.max(0,b-a-busy-idle-unknown)
  return {busy,idle,unknown,by:[...by.values()].sort((x,y)=>y.us-x.us)}
}
function restrict([a,b]:Range,full:Range):Range{
  const length=Math.max(1,Math.min(full[1]-full[0],b-a))
  const start=Math.max(full[0],Math.min(Math.round(a),full[1]-length))
  return [start,start+length]
}
function intervalColor(r:Interval){
  if(r.kind==='idle')return '#43516f'
  if(r.kind==='unknown')return '#777489'
  let hash=0
  for(const c of r.name+' '+r.context)hash=(hash*31+c.charCodeAt(0))>>>0
  return `hsl(${hash%360} 76% 73%)`
}

function CpuTrack({p,rows,range,change,full}:{p:Profile;rows:Interval[];range:Range;change:(r:Range)=>void;full:Range}){
  const canvas=useRef<HTMLCanvasElement>(null)
  const gesture=useRef<{t:number;pan:boolean;range:Range}|null>(null)
  const [hover,setHover]=useState<Interval>()
  const [picked,setPicked]=useWorkspaceState<Interval|undefined>('selected execution',undefined)
  const [dense,setDense]=useState(false)
  const [a,b]=range
  const width=b-a
  useEffect(()=>{
    const el=canvas.current!
    const paint=()=>{
      const px=el.clientWidth
      if(px===0)return
      const dpr=Math.min(2,devicePixelRatio)
      el.width=px*dpr;el.height=88*dpr
      const ctx=el.getContext('2d')!
      ctx.scale(dpr,dpr)
      ctx.fillStyle='#1a1b26';ctx.fillRect(0,0,px,88)
      ctx.font='12px monospace'
      const initial=first(rows,a), after=first(rows,b)
      const dense=after-initial>px*2
      setDense(dense)
      if(dense){
        aggregateCpu(rows,a,b,px).forEach((bin,x)=>{
          const d=bin.end-bin.start
          const busy=36*bin.busy/d,unknown=36*bin.unknown/d
          ctx.fillStyle='#43516f';ctx.fillRect(x,17,1,36)
          ctx.fillStyle='#7aa2f7';ctx.fillRect(x,53-busy,1,busy)
          if(bin.unknown>0){
            ctx.fillStyle='#c6a6e3';ctx.fillRect(x,17,1,Math.max(unknown,1.5))
          }
        })
      }else for(let i=initial;i<rows.length&&rows[i].start_us<b;i++){
        const r=rows[i],x=(Math.max(a,r.start_us)-a)*px/width,d=(Math.min(b,r.end_us)-Math.max(a,r.start_us))*px/width
        ctx.fillStyle=intervalColor(r);ctx.fillRect(x,17,d,36)
        if(r.kind==='unknown'){
          ctx.save();ctx.beginPath();ctx.rect(x,17,d,36);ctx.clip()
          ctx.strokeStyle='#e5c6fa';ctx.lineWidth=1;ctx.beginPath()
          for(let line=x-35;line<x+d;line+=7){ctx.moveTo(line,53);ctx.lineTo(line+36,17)}
          ctx.stroke();ctx.restore()
        }
        if(picked===r){ctx.strokeStyle='#e0af68';ctx.strokeRect(x,17,d,36)}

        if(d>ctx.measureText(r.name).width+12){ctx.fillStyle='#151621';ctx.fillText(r.name,x+5,39,d-8)}
      }
      ctx.fillStyle='#f7768e'
      for(const task of p.realtime??[])for(const job of task.samples){
        if(job.missed&&job.t_us>=a&&job.t_us<b)ctx.fillRect((job.t_us-a)*px/width,12,2,4)
      }
      ctx.fillStyle='#a9b1d6'
      for(let tick=0;tick<=4;tick++){
        const x=tick*px/4
        const label=duration(a-p.t0+tick*width/4)
        ctx.fillText(label,Math.min(Math.max(0,x-16),px-ctx.measureText(label).width),75)
      }
    }
    const observer=new ResizeObserver(paint);observer.observe(el);paint()
    return ()=>observer.disconnect()
  },[p,rows,a,b,width,picked])
  useEffect(()=>{
    const el=canvas.current!
    const wheel=(event:WheelEvent)=>{
      event.preventDefault()
      const box=el.getBoundingClientRect(),part=Math.max(0,Math.min(1,(event.clientX-box.left)/box.width))
      const anchor=a+part*width,span=Math.max(1,width*Math.exp(Math.sign(event.deltaY)*.24))
      change(restrict([anchor-part*span,anchor+(1-part)*span],full))
    }
    el.addEventListener('wheel',wheel,{passive:false})
    return ()=>el.removeEventListener('wheel',wheel)
  },[a,width,change,full])
  function at(e:{clientX:number;currentTarget:HTMLCanvasElement}){
    const box=e.currentTarget.getBoundingClientRect()
    return Math.round(a+width*Math.max(0,Math.min(1,(e.clientX-box.left)/box.width)))
  }
  const move=(fraction:number)=>change(restrict([a+width*fraction,b+width*fraction],full))
  function locate(type:'unknown'|'deadline'|'cycle'){
    const task=p.realtime?.[0]
    const forward=(values:number[])=>values.find(t=>t>a)??values[0]
    const t=type==='unknown'?forward(rows.filter(r=>r.kind==='unknown').map(r=>r.start_us)):
      forward((task?.samples??[]).filter(job=>type==='cycle'||job.missed).map(job=>job.t_us))
    if(t!=null)change(restrict([t,t+(task?.period_us??4000)],full))
  }
  const zoom=(factor:number)=>{const center=(a+b)/2;change(restrict([center-width*factor/2,center+width*factor/2],full))}
  return <section>
    <div className="toolbar"><button onClick={()=>zoom(.25)}>放大</button><button onClick={()=>zoom(4)}>缩小</button>
      <button onClick={()=>move(-.75)}>向左平移</button><button onClick={()=>move(.75)}>向右平移</button>
      <button onClick={()=>change(full)}>重置时间线</button><button onClick={()=>change(restrict([a,a+4000],full))}>查看 4 ms</button>
      <button onClick={()=>locate('cycle')} disabled={!p.realtime?.[0]?.count}>下个控制周期</button>
      <button onClick={()=>locate('unknown')} disabled={!p.cpu?.unknown}>定位未知</button>
      <button onClick={()=>locate('deadline')} disabled={!p.realtime?.[0]?.missed}>定位超期</button></div>
    <p className="muted">{dense?'宏观比例 · 蓝色已知忙，灰蓝空闲，紫色标记未知':'精确执行区间 · 灰蓝空闲，斜线未知'} · 红色标记超期 · 相对设备原点</p>
    <canvas className="cpu-track" ref={canvas} aria-label="单核 CPU 实际执行时间线" data-mode={dense?'aggregate':'exact'} data-range={range.join(',')} role="img" onPointerDown={e=>{
      gesture.current={t:at(e),pan:!e.shiftKey,range};e.currentTarget.setPointerCapture(e.pointerId)
    }} onPointerMove={e=>setHover(dense?undefined:rows[first(rows,at(e))])} onPointerLeave={()=>setHover(undefined)} onPointerUp={e=>{
      const g=gesture.current;if(!g)return
      gesture.current=null
      const t=at(e)
      if(Math.abs(t-g.t)<width/Math.max(1,e.currentTarget.clientWidth)*3){if(!dense)setPicked(rows[first(rows,t)]);return}
      if(g.pan){const d=g.t-t;change(restrict([g.range[0]+d,g.range[1]+d],full))}
      else if(Math.abs(t-g.t)>=1)change(restrict([Math.min(t,g.t),Math.max(t,g.t)],full))
    }}/>
    <p className="track-tooltip">{hover?`${names[hover.kind]} · ${hover.name} · ${hover.context} · ${elapsed(hover.start_us-p.t0)} – ${elapsed(hover.end_us-p.t0)} · 时长 ${elapsed(hover.end_us-hover.start_us)}`:
      '滚轮以光标为中心缩放，拖动平移，Shift + 拖动选区。'}</p>
    {picked&&<p className="banner">已选 {picked.name} · {names[picked.kind]} · 设备 {fmt(picked.start_us,0)} – {fmt(picked.end_us,0)} µs · {duration(picked.end_us-picked.start_us)}</p>}
  </section>
}

function RangeEditor({p,range,full,change}:{p:Profile;range:Range;full:Range;change:(r:Range)=>void}){
  const [start,setStart]=useState(String(range[0]-p.t0)),[end,setEnd]=useState(String(range[1]-p.t0))
  useEffect(()=>{setStart(String(range[0]-p.t0));setEnd(String(range[1]-p.t0))},[range,p.t0])
  return <form className="toolbar" onSubmit={e=>{e.preventDefault();change(restrict([Number(start)+p.t0,Number(end)+p.t0],full))}}>
    <label>起点 µs<input type="number" required step="1" min="0" value={start} onChange={e=>setStart(e.target.value)}/></label>
    <label>终点 µs<input type="number" required step="1" min={Number(start)+1} value={end} onChange={e=>setEnd(e.target.value)}/></label>
    <button type="submit">应用选区</button><button type="button" onClick={()=>change(full)}>全实验</button>
    <span className="muted">相对起点 {fmt(p.t0,0)} µs · {p.clock_domain}</span>
  </form>
}

function SelectedCpu({p,range,full,change,track}:{p:Profile;range:Range;full:Range;change:(r:Range)=>void;track:boolean}){
  const rows=p.intervals??[]
  const [a,b]=range,d=b-a
  const totals=useMemo(()=>selection(rows,a,b),[rows,a,b])
  const utilization=totals.unknown===0?totals.busy/d:null
  const graph=useMemo(()=>(['busy','idle','unknown'] as const).map((key,i)=>({
    name:['忙','空闲','未知'][i],unit:'%',data:(p.cpu_trend??[]).map(row=>[seconds(row.start_us,p),100*row[key]/row.duration_us] as [number,number])
  })),[p])
  return <>
    <RangeEditor p={p} range={range} full={full} change={change}/>
    {track?<CpuTrack p={p} rows={rows} range={range} full={full} change={change}/>:<>
      <div className="ring-grid">
        <Ring name="CPU 总占用" ratio={utilization} caption={utilization==null?'覆盖不完整':'已知互斥区间'} fraction={utilization==null?`${pct(totals.busy/d)} – ${pct(1-totals.idle/d)}`:elapsed(totals.busy)+' / '+elapsed(d)}/>
        <Ring name="已知空闲" ratio={totals.idle/d} caption="占所选时间" fraction={elapsed(totals.idle)+' / '+elapsed(d)}/>
        <Ring name="测量覆盖" quality ratio={1-totals.unknown/d} caption="忙 + 空闲" fraction={'未知 '+elapsed(totals.unknown)}/>
      </div>
      <Chart series={graph} label="全实验 CPU 负载、空闲及未知趋势"/>
      <div className="cards">{(p.realtime??[]).map(t=><article key={t.id}><small>{t.id} · 全实验</small><strong>{fmt(t.frequency_hz,2)} Hz</strong>
        <small>CPU 平均 {fmt(t.mean_cpu_us)} / {fmt(t.period_us)} µs · 违约 {fmt(t.missed,0)}</small></article>)}</div>
    </>}
    <section className="scroll"><h2>选区独占时间 · {elapsed(d)}</h2><p>已知忙 {elapsed(totals.busy)} · 空闲 {elapsed(totals.idle)} · 未知 {elapsed(totals.unknown)}</p>
      <table><thead><tr><th>执行对象</th><th>上下文</th><th>类别</th><th>独占 µs</th><th>占比</th></tr></thead><tbody>
        {totals.by.map(r=><tr key={r.kind+r.context+r.name}><td><i className="color-key" style={{background:intervalColor(r)}}/>{r.name}</td><td>{r.context}</td>
          <td>{names[r.kind]}</td><td>{fmt(r.us,0)}</td><td>{pct(r.us/d)}</td></tr>)}
      </tbody></table>
    </section>
  </>
}

export function FunctionPerformance({p,locate}:{p:Profile;locate?:(start:number)=>void}){
  const [zone,choose]=useWorkspaceState('function',Object.keys(p.stats)[0]??'')
  const [filter,setFilter]=useWorkspaceState('function filter','')
  const [sort,setSort]=useWorkspaceState<'total_us'|'exclusive_total_us'|'max_us'>('function sort','total_us')
  const ordered=useMemo(()=>Object.values(p.stats).filter(row=>row.zone.toLowerCase().includes(filter.toLowerCase())).sort((a,b)=>(b[sort]??0)-(a[sort]??0)),[p,sort,filter])
  const values=useMemo(()=>{
    const us=1e6/p.clock_hz
    return p.calls.filter(c=>c.zone===zone&&c.complete&&c.inclusive!=null).sort((a,b)=>a.begin!-b.begin!).map(c=>({
      t:(c.begin!-p.t0)*us/1e6,wall:c.inclusive!*us,self:c.exclusive==null?null:c.exclusive*us,
      preempt:c.preempted==null?null:c.preempted*us
    }))
  },[p,zone])
  const series:Curve[]=([['包含墙钟','wall'],['独占执行','self'],['已知抢占','preempt']] as const).map(([name,k])=>({
    name,unit:'µs',data:values.map(v=>[v.t,v[k]])
  }))
  const hist=histogram(values.map(v=>v.wall))
  return <><section className="scroll"><div className="toolbar">
    <label>筛选函数<input value={filter} onChange={e=>setFilter(e.target.value)}/></label><label>排行<select value={sort} onChange={e=>setSort(e.target.value as typeof sort)}>
      <option value="total_us">包含总时间</option><option value="exclusive_total_us">独占总时间</option><option value="max_us">最大观测耗时</option>
    </select></label></div>
    <table><thead><tr>{['函数','调用记录','完整次数','不完整','包含合计 µs','独占合计 µs','最小','平均','最大观测','P50','P95','P99','抢占合计 µs','完整调用独占 / 已知忙'].map(x=><th key={x}>{x}</th>)}</tr></thead>
      <tbody>{ordered.map(s=><tr key={s.zone} aria-selected={zone===s.zone}><td><button onClick={()=>choose(s.zone)}>{s.zone}</button></td>
        {[s.count+s.incomplete,s.count,s.incomplete,s.total_us,s.exclusive_total_us,s.min_us,s.mean_us,s.max_us,s.p50_us,s.p95_us,s.p99_us].map((v,i)=><td key={i}>{fmt(v,3)}</td>)}
        <td>{s.preempted_total_us==null?'未知':fmt(s.preempted_total_us,3)}{Boolean(s.preempted_unknown)&&<small> · {s.preempted_observed}/{s.count} 已观测</small>}</td>
        <td>{p.cpu?.busy&&s.exclusive_total_us!=null?pct(s.exclusive_total_us/p.cpu.busy):'—'}</td></tr>)}</tbody></table>
    {!ordered.length&&<p className="empty">没有可用的函数记录</p>}
    <p>包含统计基于完整调用的墙钟耗时。P50 为中位数，P95、P99 采用 nearest rank。最大值为已观察样本值。</p>
    {(p.calls_truncated||p.calls.length>200_000)&&<p>函数曲线与直方图显示最多 200,000 条调用，表格保留完整统计。</p>}</section>
    {values.length>0&&<><section><h2>{zone} · 耗时曲线</h2>{locate&&<button onClick={()=>locate(Math.round(p.t0+values[0].t*1e6))}>在 CPU 轨定位首个有效调用</button>}<Chart series={series} label="函数耗时曲线"/></section>
      <section><h2>包含时间分布</h2><Chart bar xUnit="µs" label="函数耗时分布"
        series={[{name:zone,unit:'次数',data:hist.counts.map((v,i)=>[hist.edges[i],v])}]}/></section></>}
    <details><summary>{zone||'函数'} · 同上下文调用关系</summary><ul>{p.edges.filter(e=>e.parent===zone||e.child===zone).map(e=><li key={e.parent+e.child}>{e.parent} → {e.child} · {e.count} 次 · {elapsed(e.total_us)}</li>)}</ul></details>
  </>
}

function DynamicMemory({p}:{p:Profile}){
  const pools=p.memory??[]
  const [id,choose]=useWorkspaceState('pool',pools[0]?.id??'')
  const pool=pools.find(x=>x.id===id)??pools[0]
  if(!pool)return <p className="empty">该记录未提供动态内存测量。</p>
  return <>
    <div className="ring-grid">{pools.map(m=><Ring name={m.name} key={m.id} ratio={m.latest&&m.capacity_bytes?m.latest.peak_bytes/m.capacity_bytes:null}
      caption="峰值使用率" fraction={`当前 ${fileSize(m.latest?.used_bytes)} · 峰值 ${fileSize(m.latest?.peak_bytes)} / ${fileSize(m.capacity_bytes)}`} onClick={()=>choose(m.id)}/>)}</div>
    <section><h2>{pool.name} · {pool.peak_method==='sampled'?'采样最大值':'高水位'}</h2>
      <div className="cards">{[['峰值',pool.latest?.peak_bytes],['峰值余量',pool.latest&&pool.capacity_bytes!=null?pool.capacity_bytes-pool.latest.peak_bytes:null],
        ['分配累计',pool.latest?.allocations],['释放累计',pool.latest?.frees],['分配失败',pool.latest?.failures]].map(([name,v])=><article key={String(name)}><small>{name}</small><strong>{fmt(v as number|undefined,0)}{typeof v==='number'&&String(name).includes('峰值')?' B':''}</strong></article>)}</div>
      <Chart label={pool.name+'动态内存趋势'} series={(['used_bytes','peak_bytes'] as const).map((key,i)=>({
        name:i?'峰值':'已用',unit:'B',data:pool.samples.map(s=>[seconds(s.t_us,p),s[key]])
      }))}/></section>
  </>
}

function RealTime({p}:{p:Profile}){
  const [id,choose]=useWorkspaceState('periodic task',p.realtime?.[0]?.id??'')
  const clock=useChartTime('realtime viewport')
  const [cursor,setCursor]=useWorkspaceState<number|undefined>('realtime cursor',undefined)
  const task=p.realtime?.find(x=>x.id===id)
  if(!task)return <p className="empty">该记录未提供控制周期数据。</p>
  const jitter=histogram(task.samples.flatMap(s=>s.jitter_us==null?[]:[s.jitter_us]))
  const extent:Range|undefined=p.cpu?[seconds(p.cpu.start_us,p),seconds(p.cpu.end_us,p)]:undefined
  return <>
    <label>周期任务<select value={id} onChange={e=>choose(e.target.value)}>{p.realtime?.map(t=><option key={t.id}>{t.id}</option>)}</select></label>
    <div className="cards">{[['目标周期',elapsed(task.period_us)],['实际频率',frequency(task.frequency_hz)],
      ['截止时间',elapsed(task.deadline_us)],['已知违约',`${fmt(task.missed,0)} / ${task.count} · ${pct(task.miss_fraction)}`],
      ['最大观测响应',duration(task.max_response_us)],['P95 响应',duration(task.p95_response_us)],
      ['P95 绝对抖动',duration(task.p95_abs_jitter_us)],['估计缺失周期',fmt(task.estimated_gap_cycles,0)]].map(([n,v])=><article key={n}><small>{n}</small><strong>{v}</strong></article>)}</div>
    {((p.cpu?.unknown??0)>0||Boolean(p.problems.incomplete_calls)||Boolean(task.estimated_gap_cycles))&&<p className="banner synthetic">覆盖或周期记录不完整。仅统计已记录的周期，整个实验的超期数未确认。</p>}
    <ChartTimeProvider value={clock}>
    <Chart label="周期响应及剩余预算" range={extent} cursor={cursor} onCursor={setCursor} series={(['response_us','cpu_us','slack_us'] as const).map((key,i)=>({
      name:['完成响应','实际执行','截止余量'][i],unit:'µs',data:task.samples.map(s=>[seconds(s.t_us,p),s[key]])
    }))}/>
    <Chart label="实测与目标周期" range={extent} cursor={cursor} onCursor={setCursor} series={[
      {name:'实测周期',unit:'µs',data:task.samples.map(s=>[seconds(s.t_us,p),s.observed_period_us??(s.jitter_us==null?null:task.period_us+s.jitter_us)])},
      {name:'目标周期',unit:'µs',style:'dashed',data:task.samples.map(s=>[seconds(s.t_us,p),task.period_us])}]}/>
    <Chart label="周期抖动趋势" range={extent} cursor={cursor} onCursor={setCursor} series={[{name:'周期抖动',unit:'µs',data:task.samples.map(s=>[seconds(s.t_us,p),s.jitter_us])}]}/>
    </ChartTimeProvider>
    <Chart label="周期抖动分布" xUnit="µs" bar series={[{name:'释放间隔 − 目标周期',unit:'次数',data:jitter.counts.map((v,i)=>[jitter.edges[i],v])}]}/>
  </>
}

export function ComparePerformance({p,other}:{p:Profile;other?:Profile}){
  if(!other)return <p className="empty">请选择另一份性能记录进行对比。</p>
  const compatible=p.execution_model===other.execution_model&&p.project===other.project&&p.source===other.source
  const comparable=p.realtime?.some(a=>other.realtime?.some(b=>a.id===b.id&&a.period_us===b.period_us&&a.deadline_us===b.deadline_us))
  const rows:{name:string;a?:number|null;b?:number|null;unit:string}[]=[
    {name:'CPU 总占用',a:p.cpu?.utilization==null?null:p.cpu.utilization*100,b:other.cpu?.utilization==null?null:other.cpu.utilization*100,unit:'百分点'},
    {name:'CPU 占用下界',a:p.cpu&&p.cpu.lower*100,b:other.cpu&&other.cpu.lower*100,unit:'百分点'},
    {name:'CPU 占用上界',a:p.cpu&&p.cpu.upper*100,b:other.cpu&&other.cpu.upper*100,unit:'百分点'},
    {name:'覆盖率',a:p.cpu&&p.cpu.coverage*100,b:other.cpu&&other.cpu.coverage*100,unit:'百分点'},
    {name:'未知占比',a:p.cpu?p.cpu.unknown/p.cpu.duration_us*100:null,b:other.cpu?other.cpu.unknown/other.cpu.duration_us*100:null,unit:'百分点'},
    ...Object.entries(p.stats).flatMap(([n,s])=>other.stats[n]?(['mean_us','p95_us','max_us'] as const).map((key,i)=>({name:n+' '+['包含均值','包含 P95','包含峰值'][i],a:s[key],b:other.stats[n][key],unit:'µs'})):[]),
    ...(p.memory??[]).flatMap(m=>{const b=other.memory?.find(x=>x.id===m.id&&x.peak_method===m.peak_method&&x.capacity_bytes===m.capacity_bytes)
      return b?[{name:m.name+' 峰值',a:m.latest?.peak_bytes,b:b.latest?.peak_bytes,unit:'B'}]:[]}),
    ...(p.realtime??[]).flatMap(t=>{const b=other.realtime?.find(x=>x.id===t.id&&x.period_us===t.period_us&&x.deadline_us===t.deadline_us)
      return b?[{name:t.id+' 最大响应',a:t.max_response_us,b:b.max_response_us,unit:'µs'},
        {name:t.id+' P95 绝对抖动',a:t.p95_abs_jitter_us,b:b.p95_abs_jitter_us,unit:'µs'},
        {name:t.id+' 违约比例',a:t.miss_fraction==null?null:t.miss_fraction*100,b:b.miss_fraction==null?null:b.miss_fraction*100,unit:'百分点'}]:[]})
  ]
  return <section className="scroll">
    <p>{p.experiment??'A'} {p.build?.slice(0,12)} · {other.experiment??'B'} {other.build?.slice(0,12)}</p>
    {(!compatible||!comparable)&&<p className="banner synthetic">项目、来源、契约或周期配置存在差异。仅展示能够对应的指标，来源或契约不符时隐藏增量。</p>}
    {compatible&&p.cpu&&other.cpu&&<div className="compare-cpu">
      {([['A',p.cpu],['B',other.cpu]] as const).map(([name,cpu])=>{
        return <div key={name}><b>{name}</b> <span>{pct(cpu.lower)}{cpu.unknown>0?' – '+pct(cpu.upper):''}</span>
          <div className="cpu-share" title={'已知忙 '+pct(cpu.lower)+' · 已知空闲 '+pct(cpu.idle/cpu.duration_us)+' · 未知 '+pct(cpu.unknown/cpu.duration_us)}>
            <i style={{width:pct(cpu.lower),background:'#7aa2f7'}}/><i style={{width:pct(cpu.idle/cpu.duration_us),background:'#43516f'}}/>
            <i style={{width:pct(cpu.unknown/cpu.duration_us),background:'#c6a6e3'}}/>
          </div></div>
      })}<small>蓝色已知忙 · 灰蓝已知空闲 · 紫色未知</small>
    </div>}
    <table><thead><tr><th>全实验指标</th><th>A</th><th>B</th><th>B − A</th><th>单位</th></tr></thead><tbody>
      {rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{fmt(r.a,2)}</td><td>{fmt(r.b,2)}</td>
        <td>{compatible&&r.a!=null&&r.b!=null?fmt(r.b-r.a,2):'—'}</td><td>{r.unit}</td></tr>)}
    </tbody></table>
  </section>
}

export function ExecutionViews(props:{p:Profile;tab:ExecutionTab;other?:Profile;select?:(t:ExecutionTab)=>void}){
  return <WorkspaceScope key={props.p.input_sha256} id={props.p.input_sha256||props.p.experiment||'profile'}>
    <ExecutionData {...props}/>
  </WorkspaceScope>
}
function ExecutionData({p,tab,other,select}:{p:Profile;tab:ExecutionTab;other?:Profile;select?:(t:ExecutionTab)=>void}){
  const full:Range=useMemo(()=>[p.cpu?.start_us??p.t0,p.cpu?.end_us??p.t0+Math.max(1,(p.budget.span_s??0)*1e6)],[p])
  const [range,change]=useWorkspaceState('CPU window',full)
  return <>
    <p className="banner">来源 {p.source} · {p.experiment??'未提供实验 ID'} · {p.clock_domain??'时钟域未提供'} · 丢弃 {fmt(p.dropped_total,0)} · 对齐误差 {p.quality?.sync_error_us==null?'未知':elapsed(p.quality.sync_error_us)}
      {p.problems.incomplete_calls!=null?' · 不完整调用 '+p.problems.incomplete_calls:''}</p>
    {(tab==='性能总览'||tab==='执行追踪')&&(p.cpu?<SelectedCpu p={p} range={range} full={full} change={change} track={tab==='执行追踪'}/>:
      <p className="empty">旧 RPRF 仅提供已插桩调用。该观察窗口的 CPU 执行覆盖未知。</p>)}
    {tab==='函数性能'&&<FunctionPerformance key={p.input_sha256} p={p} locate={p.cpu&&select?(t=>{change(restrict([t,t+4000],full));select('执行追踪')}):undefined}/>}
    {tab==='动态内存'&&<DynamicMemory p={p}/>}
    {tab==='实时性'&&<RealTime p={p}/>}
    {tab==='性能对比'&&<ComparePerformance p={p} other={other}/>}
  </>
}
