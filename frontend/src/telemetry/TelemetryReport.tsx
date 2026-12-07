import {useMemo,useState} from 'react'
import {Chart,ChartTimeProvider,fmt,useChartTime} from '../shared/Observations'
import {groupCurves,seriesDomain,type Curve} from '../shared/series'
import {WorkspaceScope,useWorkspaceState} from '../shared/WorkspaceState'
import {fileSize,localTime} from '../shared/units'

export interface TelemetryDocument {
  model:'rosys.telemetry.report/1';origin_us:number|null;metadata:Record<string,unknown>
  groups:{group:string;hz:number;t:number[];fields:{name:string;unit:string|null;value:(number|null)[]}[]}[]
}
export function TelemetryReport({doc}:{doc:TelemetryDocument}){
  return <WorkspaceScope id="telemetry-report"><Signals doc={doc}/></WorkspaceScope>
}
function Signals({doc}:{doc:TelemetryDocument}){
  const columns=useMemo(()=>doc.groups.flatMap(g=>g.fields.map(f=>({g,f,id:g.group+'/'+f.name}))),[doc])
  const [selected,choose]=useWorkspaceState('selection',()=>{
    const names=['imu/roll','legs/q.LF.hip','motor_shs/fb.torque.LF_hip','ctrl/exec_us']
    const matches=names.filter(name=>columns.some(c=>c.id===name))
    return matches.length?matches:columns.slice(0,3).map(c=>c.id)
  })
  const [query,search]=useState(''),[unit,setUnit]=useState('relative'),[overlay,setOverlay]=useState(false)
  const [begin,setBegin]=useState(''),[end,setEnd]=useState(''),[range,setRange]=useState<[number|null,number|null]>([null,null])
  const [cursor,setCursor]=useState<number>()
  const linked=useChartTime('linked')
  const origin=doc.origin_us??0
  const base=unit==='device'?0:origin,scale=unit==='device'?1:1e6
  const data=useMemo(()=>columns.filter(c=>selected.includes(c.id)).map(({g,f,id})=>{
    const curve:Curve={group:g.group,name:id,unit:f.unit??'原始值',data:[]}
    let count=0,sum=0,min=Infinity,max=-Infinity
    for(let i=0;i<g.t.length;i++){
      const stamp=g.t[i]
      if((range[0]!=null&&stamp<range[0])||(range[1]!=null&&stamp>range[1]))continue
      const value=f.value[i]
      curve.data.push([(stamp-base)/scale,value])
      if(value===null||!Number.isFinite(value))continue
      count++;sum+=value;min=Math.min(min,value);max=Math.max(max,value)
    }
    return {curve,count,min:count?min:null,max:count?max:null,mean:count?sum/count:null}
  }),[columns,selected,range,base,scale])
  const curves=useMemo(()=>data.map(x=>x.curve),[data])
  const domain=useMemo(()=>seriesDomain(curves),[curves])
  const buckets=useMemo(()=>groupCurves(curves,overlay),[curves,overlay])
  const quality=doc.metadata.offline_export as {frames?:Record<string,number>;errors?:Record<string,number>;sequence_gaps?:Record<string,number>}|undefined
  return <div className="telemetry-report">
    <h1>{String(doc.metadata.name??'遥测实验')}</h1>
    <p className="banner">{String(doc.metadata.source??'未知')} · {String(doc.metadata.mode??'Capture')} ·
      {localTime(doc.metadata.start_utc??doc.metadata.generated_at)} · 原始数据 {fileSize(Number(doc.metadata.bytes_received??NaN))}</p>
    <p>实验原点 {fmt(doc.origin_us,0)} µs · {String(doc.metadata.clock_domain??'设备时钟')}</p>
    <div className="telemetry-grid"><section><h2>归档信号 · {columns.length}</h2>
      <input aria-label="搜索归档信号" value={query} onChange={e=>search(e.target.value)} placeholder="搜索结构或字段"/>
      <div className="signal-tree">{doc.groups.map(g=>{
        const fields=g.fields.filter(f=>(g.group+'/'+f.name).toLowerCase().includes(query.toLowerCase()))
        return fields.length>0&&<details key={g.group} open={!!query||g.group==='imu'}><summary>{g.group} · {fields.length} · {g.hz} Hz</summary>
          {fields.map(f=>{const key=g.group+'/'+f.name;return <label key={key}>
            <input type="checkbox" checked={selected.includes(key)} onChange={e=>choose(v=>e.target.checked?[...v,key]:v.filter(x=>x!==key))}/>
            {f.name} · {f.unit??'原始值'}</label>})}</details>
      })}</div>
    </section><div>
      <form className="toolbar" onSubmit={e=>{e.preventDefault();setRange([begin===''?null:Number(begin),end===''?null:Number(end)]);linked.set(null);setCursor(undefined)}}>
        <label>时间轴<select value={unit} onChange={e=>{setUnit(e.target.value);linked.set(null);setCursor(undefined)}}>
          <option value="relative">实验相对秒</option><option value="device">设备 µs</option></select></label>
        <label>设备起点 µs<input type="number" step="1" value={begin} onChange={e=>setBegin(e.target.value)}/></label>
        <label>设备终点 µs<input type="number" step="1" value={end} min={begin||undefined} onChange={e=>setEnd(e.target.value)}/></label>
        <button>统计选区</button><label><input type="checkbox" checked={overlay} onChange={e=>setOverlay(e.target.checked)}/>跨结构叠加</label>
      </form>
      {cursor!=null&&<p>光标 {fmt(cursor,6)} {unit==='device'?'µs':'s'}</p>}
      <ChartTimeProvider value={linked}>{buckets.map(([key,series])=><Chart key={key} id={key} heading={key} label={key}
          series={series} range={domain} cursor={cursor} onCursor={setCursor} xUnit={unit==='device'?'设备 µs':'实验相对 s'}/>)}</ChartTimeProvider>
      <section className="scroll"><h2>选区统计 · 全部有效样本</h2><table><thead><tr><th>信号</th><th>样本</th><th>最小</th><th>均值</th><th>最大</th></tr></thead>
        <tbody>{data.map(s=><tr key={s.curve.name}><td>{s.curve.name} · {s.curve.unit}</td>
          <td>{s.count}</td><td>{fmt(s.min,5)}</td><td>{fmt(s.mean,5)}</td><td>{fmt(s.max,5)}</td></tr>)}</tbody></table></section>
    </div></div>
    <section><h2>数据质量</h2><p>解码错误 {Object.entries(quality?.errors??{}).map(([k,v])=>k+' '+v).join(' · ')||'—'}</p>
      <div className="scroll"><table><thead><tr><th>结构</th><th>已解码帧</th><th>内部缺帧</th></tr></thead><tbody>{doc.groups.map(g=>
        <tr key={g.group}><td>{g.group}</td><td>{quality?.frames?.[g.group]??'—'}</td><td>{quality?.sequence_gaps?.[g.group]??'—'}</td></tr>)}</tbody></table></div>
    </section>
    <details><summary>完整元数据与质量</summary><pre>{JSON.stringify(doc.metadata,null,2)}</pre></details>
  </div>
}
