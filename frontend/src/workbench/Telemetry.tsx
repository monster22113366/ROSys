import {createContext,useContext,useEffect,useMemo,useRef,useState,type ReactNode} from 'react'
import {Chart,ChartTimeProvider,fmt,useChartTime,type Curve} from '../shared/Observations'
import {groupCurves,seriesDomain} from '../shared/series'
import {useWorkspaceState,WorkspaceScope} from '../shared/WorkspaceState'
import {TelemetryReport,type TelemetryDocument} from '../telemetry/TelemetryReport'
import {api,socket,type Status} from './api'
import {Archive,Artifact,Err,Picker,err,namePath,post,useExperimentSelection,useExperiments,useGet} from './data'

type Point=[number,number|null]
type Frame={group:string;t_us:number|null;fields:Record<string,number|null>}
type Group={group:string;hz:number;fields:{column:string;unit:string|null;meaning:string|null}[]}
type Stat={key:string;unit:string|null;origin_us:number|null;missing:boolean;points:Point[];stats:{count:number;min:number|null;max:number|null;mean:number|null};decimated:boolean}
type QueryRange=[number|undefined,number|undefined]
type Tab='实时观测'|'历史分析'|'实验报告'
export const TELEMETRY_TABS:Tab[]=['实时观测','历史分析','实验报告']
const defaults=['imu/roll','legs/q.LF.hip','motor_shs/fb.torque.LF_hip','ctrl/exec_us']
function fromStorage(key:string){try{const value=JSON.parse(localStorage.getItem(key)??'null');return Array.isArray(value)&&value.every(x=>typeof x==='string')?value:defaults}catch{return defaults}}
function seriesPath(name:string|undefined,keys:string[],range:QueryRange,relative=false){
  if(!name||!keys.length)return null
  const [start,end]=range
  const params=new URLSearchParams({fields:keys.join(',')})
  if(start!=null)params.set('start',String(start))
  if(end!=null)params.set('end',String(end))
  if(relative)params.set('relative','true')
  return '/telemetry/'+namePath(name)+'/series?'+params
}

export function useLive(running:boolean,motion=false,alternate=false,sessionId=''){
  const [state,setState]=useState('空闲'),[dropped,setDropped]=useState(0)
  const [source,setSource]=useState(''),[motionMissing,setMotionMissing]=useState(false)
  const [poses,setPoses]=useWorkspaceState<Record<string,unknown>[]>('live poses/'+alternate+'/'+sessionId,[])
  const [motionData,setMotionData]=useWorkspaceState<Record<string,Point[]>>('live motion points/'+alternate+'/'+sessionId,{})
  const [motionOrigin,setMotionOrigin]=useWorkspaceState<number|undefined>('live motion origin/'+sessionId,undefined)
  const [poseTick,setPoseTick]=useState(0)
  const data=useRef(new Map<string,Point[]>())
  const times=useRef({start:Infinity,end:0})
  const capture=useRef<string|undefined>(undefined)
  useEffect(()=>{
    if(!running)return
    if(sessionId&&capture.current!==sessionId){capture.current=sessionId;data.current.clear();times.current={start:Infinity,end:0}}
    let disposed=false,retry=0,ws:WebSocket
    function connect(){
      ws=socket(`/live?motion=${Number(motion)}&alternate=${Number(alternate)}`)
      setState('连接中');setMotionMissing(false)
      let terminal=false
      ws.onmessage=ev=>{
        const m=JSON.parse(ev.data)
        if(m.type==='error'){terminal=true;setState('数据无效 · '+m.message);return}
        if(m.type==='idle'||m.type==='end'){
          terminal=true
          setState(m.type==='idle'?'空闲':String(m.capture?.end_reason??'').includes('error')?'连接或源异常':'采集已结束')
          return
        }
        if(m.type==='motion_waiting'){setMotionMissing(Boolean(m.missing));return}
        if(m.type!=='frames')return
        setState('采集中');setDropped(m.dropped);setSource(m.source??'')
        for(const f of m.frames as Frame[]){
          if(f.t_us==null)continue
          times.current.start=Math.min(times.current.start,f.t_us)
          times.current.end=Math.max(times.current.end,f.t_us)
          if(motion)continue
          for(const [col,value] of Object.entries(f.fields)){
            const key=f.group+'/'+col
            let points=data.current.get(key)
            if(!points){points=[];data.current.set(key,points)}
            points.push([f.t_us,value])
            if(points.length>8192)points.splice(0,512)
          }
        }
        if(m.poses?.length){setPoses(rows=>[...rows,...m.poses].slice(-4096));setPoseTick(t=>t+1)}
        if(motion&&m.time_origin_us!=null)setMotionOrigin(m.time_origin_us)
        if(motion&&m.motion_series?.length)setMotionData(previous=>{
          const next={...previous}
          const groups=new Map<string,Point[]>()
          for(const row of m.motion_series){
            const key=row.group+'/'+row.name
            const samples=groups.get(key)??[]
            samples.push([row.t,row.value]);groups.set(key,samples)
          }
          for(const [key,samples] of groups){
            const combined=[...(previous[key]??[]),...samples]
            if(samples[0][0]<(previous[key]?.at(-1)?.[0]??-Infinity))combined.sort((a,b)=>a[0]-b[0])
            next[key]=combined.slice(-1200)
          }
          return next
        })
      }
      ws.onclose=()=>{if(!disposed&&!terminal){
        setState('连接异常 · 正在重试');retry=window.setTimeout(connect,1600)
      }}
    }
    connect()
    return ()=>{disposed=true;clearTimeout(retry);ws?.close()}
  },[running,motion,alternate,setPoses,setMotionData,setMotionOrigin,sessionId])
  return {state,dropped,source,data,times,pose:poses.at(-1),poses,capture,poseTick,motionData,motionOrigin,motionMissing}
}

const CaptureContext=createContext<{feed:ReturnType<typeof useLive>;status?:Status}|null>(null)
export function useCaptureFeed(){return useContext(CaptureContext)!}
export function CaptureFeed({status,children}:{status?:Status;children:ReactNode}){
  const feed=useLive(Boolean(status?.capture?.running),false,false,String(status?.capture?.name??''))
  return <CaptureContext.Provider value={{feed,status}}>{children}</CaptureContext.Provider>
}
function ArchivePreview({name}:{name:string}){
  const [open,setOpen]=useState(false)
  const report=useGet<TelemetryDocument>(open?`/telemetry/${namePath(name)}/report`:null)
  return <><div className="toolbar"><button onClick={()=>setOpen(v=>!v)}>{open?'关闭预览':'预览离线报告'}</button>
    <Artifact kind="captures" name={name} file="report.html" label="下载离线 HTML"/><Archive kind="captures" name={name}/></div>
    <Err error={report.error}/>{open&&(report.value?<TelemetryReport doc={report.value}/>:!report.error&&<p>正在读取归档列…</p>)}</>
}

export function Telemetry({tab,initial}:{tab:Tab;initial?:string}){
  const {value:list,reload,error:historyError}=useExperiments()
  const {status:statusValue,feed:live}=useContext(CaptureContext)!
  const status={value:statusValue,error:'',reload:()=>{}}
  const captures=(list??[]).filter(x=>x.kind==='captures'&&x.files.includes('schema.json'))
  const [selectedExperiment,pick]=useExperimentSelection('experiment',initial,'Normal')
  const activeName=selectedExperiment??''
  const dataScope=tab==='实时观测'?'live':'archive/'+activeName
  const [selection,select]=useWorkspaceState<string[]>('signals/'+dataScope,()=>fromStorage('rosys.signals.'+sessionStorage.getItem('rosys.profile')))
  const [query,filter]=useWorkspaceState('query',''),[pause,setPause]=useWorkspaceState('pause',false),[windowSec,setWindow]=useWorkspaceState('window',10)
  const [layer,setLayer]=useWorkspaceState('overlay/'+dataScope,false),[cursor,setCursor]=useWorkspaceState<number|undefined>('cursor/'+dataScope,undefined),[min,setMin]=useWorkspaceState('min/'+dataScope,''),[max,setMax]=useWorkspaceState('max/'+dataScope,'')
  const [start,setStart]=useWorkspaceState('start/'+dataScope,''),[end,setEnd]=useWorkspaceState('end/'+dataScope,''),[range,setRange]=useWorkspaceState<[number|undefined,number|undefined]>('range/'+dataScope,[undefined,undefined])
  const [copy,setCopy]=useWorkspaceState<Curve[]>('snapshot',[])
  const [error,setError]=useState(''),[busy,setBusy]=useState(false),[ask,setAsk]=useState<'start'|'stop'>()
  const running=Boolean(status.value?.capture?.running)
  const item=captures.find(x=>x.name===activeName)
  const isLive=tab==='实时观测'
  const isHistory=tab==='历史分析'
  const [compareName,compare]=useWorkspaceState('comparison/'+activeName,'')
  const alternative=isHistory?captures.find(x=>x.name===compareName&&x.name!==item?.name):undefined
  const catalog=useGet<Group[]>(item?`/telemetry/catalog?name=${namePath(item.name)}`:'/telemetry/catalog')
  const fields=useMemo(()=>Object.fromEntries((catalog.value??[]).flatMap(g=>g.fields.map(f=>[g.group+'/'+f.column,f]))),[catalog.value])
  const valid=useMemo(()=>selection.filter(key=>key in fields),[selection,fields])
  const archivePath=isHistory?seriesPath(item?.name,valid,range):null
  const archive=useGet<Stat[]>(archivePath)
  const origin=archive.value?.[0]?.origin_us
  const comparisonCatalog=useGet<Group[]>(alternative?'/telemetry/catalog?name='+namePath(alternative.name):null)
  const comparisonKeys=useMemo(()=>{
    const keys=new Set(comparisonCatalog.value?.flatMap(g=>g.fields.map(f=>g.group+'/'+f.column)))
    return valid.filter(key=>keys.has(key))
  },[comparisonCatalog.value,valid])
  const offset=(t:number|undefined)=>t==null||origin==null?undefined:t-origin
  const comparisonRange:QueryRange=[offset(range[0]),offset(range[1])]
  const comparisonPath=range.some(t=>t!=null)&&origin==null?null:seriesPath(alternative?.name,comparisonKeys,comparisonRange,true)
  const comparison=useGet<Stat[]>(comparisonPath)

  const linkedLive=useChartTime('live viewport')
  const linkedHistory=useChartTime('history viewport/'+activeName+'/'+(alternative?.name??''))
  const linked=isLive?linkedLive:linkedHistory
  const [showDevice,setDevice]=useWorkspaceState('device time/'+dataScope,false)
  const device=showDevice&&!alternative
  const [freeze,setFreeze]=useWorkspaceState('freeze at',0)
  const captureId=String(status.value?.capture?.name??'')
  const previousCapture=useRef(captureId)
  useEffect(()=>{
    if(!captureId||previousCapture.current===captureId)return
    previousCapture.current=captureId
    setCopy([]);setCursor(undefined);linkedLive.set(null);setPause(false)
  },[captureId,setCopy,setCursor,linkedLive.set,setPause])
  useEffect(()=>{
    if(!isLive)return
    const draw=()=>{
      const t0=device?0:live.times.current.start
      const scale=device?1:1e6
      if(!Number.isFinite(t0))return
      const until=pause?freeze:live.times.current.end
      setCopy(valid.map(key=>({name:key,group:key.split('/')[0],unit:fields[key]?.unit??'原始值',
        data:(live.data.current.get(key)??[]).filter(([t])=>t<=until).map(([t,v])=>[(t-t0)/scale,v])})))
    }
    if(!pause||running||!copy.length)draw()
    if(pause||!running)return
    const timer=window.setInterval(draw,450)
    return ()=>clearInterval(timer)
  },[isLive,pause,valid,fields,live.times,live.data,freeze,device,running,setCopy])
  async function action(which:'start'|'stop'){
    setAsk(undefined);setBusy(true)
    try{
      if(which==='start')await api('/telemetry/select',post({name:item?.files.includes('raw.bin')?activeName:null}))
      const action='capture_'+which
      const c=await api<{token:string}>(`/actions/${action}/confirm`,post())
      await api(`/actions/${action}`,post({confirm:c.token}))
      status.reload();reload();setError('')
    }catch(x){setError(err(x))}
    finally{setBusy(false)}
  }
  const dataset=useMemo(()=>[
    {name:item?.label||item?.name||'',role:'主实验',rows:archive.value??[]},
    ...(alternative?[{name:alternative.label||alternative.name,role:'对照',rows:comparison.value??[]}]:[])
  ],[item?.name,item?.label,archive.value,alternative?.name,alternative?.label,comparison.value])
  const history=useMemo(()=>dataset.flatMap(d=>d.rows.map(s=>({
    name:alternative?d.role+' '+d.name+' · '+s.key:s.key,group:s.key.split('/')[0],unit:s.unit??'原始值',
    data:s.points.map(([t,v])=>[device?t:(t-(s.origin_us??t))/1e6,v] as Point)
  }))),[dataset,device,alternative?.name])
  const curves=isLive?copy:history
  const charts=useMemo(()=>groupCurves(curves,layer),[curves,layer])
  const domain=useMemo(()=>{
    const d=seriesDomain(curves)
    if(!d||!isLive||linked.range)return d
    return [Math.max(d[0],d[1]-windowSec*(device?1e6:1)),d[1]] as [number,number]
  },[curves,isLive,linked.range,windowSec,device])
  const displayOrigin=isLive?live.times.current.start:origin
  return <>
    <div className="toolbar">
      <Picker items={captures} value={item?.name??''} change={pick} label={isLive?'重放源':'实验'}/>
      {isHistory&&item&&<Picker items={captures.filter(x=>x.name!==item.name)} value={alternative?.name??''} blank
        change={value=>{compare(value);setCursor(undefined)}} label="叠加对照实验"/>}
      {isLive&&<><button disabled={busy||running||!list||(captures.length>0&&!item)||status.value?.backend!=='mock'} onClick={()=>setAsk('start')}>开始模拟采集</button>
        <button disabled={busy||!running} onClick={()=>setAsk('stop')}>停止采集</button>
        <button onClick={()=>{if(!pause)setFreeze(live.times.current.end);setPause(v=>!v)}}>{pause?'恢复显示':'暂停显示'}</button>
        <button disabled={!linked.range&& !pause} onClick={()=>{linked.set(null);setPause(false)}}>恢复实时跟随</button>
        <label>窗口<select value={windowSec} onChange={e=>setWindow(Number(e.target.value))}>{[2,5,10,30,60].map(n=><option key={n} value={n}>{n} s</option>)}</select></label>
      </>}
      <span className="muted">{item?.metadata.source?String(item.metadata.source):'来源待定'}{isLive?' · Replay / Mock':''}</span>
    </div>
    <Err error={error||status.error||historyError||catalog.error||archive.error||comparisonCatalog.error||comparison.error}/>
    {ask&&<div className="confirm" role="dialog" aria-label="确认模拟采集"><p>{ask==='start'?'按时间戳重放至新采集记录':'结束主机文件采集并生成归档'}</p><button onClick={()=>action(ask)}>确认执行</button> <button onClick={()=>setAsk(undefined)}>取消</button></div>}
    {isLive&&<p className="banner" role="status">{running?live.state:captureId?(status.value?.capture?.archive_error?'归档失败':'采集已结束'):'空闲'} · {String(status.value?.capture?.stage??'等待数据')} · {fmt(Number(status.value?.capture?.bytes_received??0),0)} B · 显示队列丢弃 {live.dropped}
      {Boolean(status.value?.capture?.archive_error)&&' · '+String(status.value?.capture?.archive_error)}</p>}
    {tab==='实验报告'?(item?<section><h2>{item.label||item.name}</h2><p>来源 {String(item.metadata.source??'未知')} · {String(item.metadata.analysis_status??'归档')}</p>
      {item.files.includes('report.html')?<ArchivePreview key={activeName} name={activeName}/>:<Archive kind="captures" name={activeName}/>}
      <button disabled={busy||running} onClick={async()=>{setBusy(true);try{await api(`/telemetry/${namePath(activeName)}/reanalyze`,post());reload()}catch(x){setError(err(x))}finally{setBusy(false)}}}>重新解码并生成报告</button>
      <ul>{item.files.map(f=><li key={f}>{f}</li>)}</ul></section>:<p className="empty">没有可用的实验</p>):
      <div className="telemetry-grid"><section><h2>信号树</h2>
        <input aria-label="搜索信号" placeholder="搜索信号" value={query} onChange={e=>filter(e.target.value)}/>
        <div className="signal-tree">{(catalog.value??[]).map(g=>{
          const matches=g.fields.filter(f=>(g.group+'/'+f.column).toLowerCase().includes(query.toLowerCase()))
          return matches.length>0&&<details key={g.group} open={!!query||g.group==='imu'}><summary>{g.group} · {matches.length} · {g.hz} Hz</summary>
            {matches.map(f=>{const key=g.group+'/'+f.column;return <label key={key} title={f.meaning??key}><input type="checkbox" checked={selection.includes(key)}
               onChange={e=>select(v=>e.target.checked?[...v,key]:v.filter(x=>x!==key))}/>{f.column} {f.unit&&'· '+f.unit}</label>})}</details>
        })}</div>
        <button onClick={()=>localStorage.setItem('rosys.signals.'+sessionStorage.getItem('rosys.profile'),JSON.stringify(selection))}>保存信号布局</button> <button onClick={()=>select(fromStorage('rosys.signals.'+sessionStorage.getItem('rosys.profile')))}>恢复布局</button>
      </section><div>
        {!isLive&&<form className="toolbar" onSubmit={e=>{e.preventDefault();setRange([start?Number(start):undefined,end?Number(end):undefined])}}>
          <label>设备起点 µs<input type="number" value={start} onChange={e=>setStart(e.target.value)}/></label>
          <label>设备终点 µs<input type="number" value={end} min={start||undefined} onChange={e=>setEnd(e.target.value)}/></label><button>统计选区</button></form>}
        <div className="toolbar"><label><input type="checkbox" checked={layer} onChange={e=>setLayer(e.target.checked)}/>跨结构叠加</label>
          <label>时间轴<select value={device?'device':'relative'} onChange={e=>{setDevice(e.target.value==='device');linked.set(null);setCursor(undefined)}}><option value="relative">实验相对秒</option><option value="device" disabled={!!alternative}>设备 µs</option></select></label>
          <small>实验原点 {fmt(Number.isFinite(displayOrigin)?displayOrigin:null,0)} µs</small>
          <label>Y 下限（同单位）<input type="number" placeholder="自动" value={min} onChange={e=>setMin(e.target.value)}/></label>
          <label>Y 上限（同单位）<input type="number" placeholder="自动" value={max} onChange={e=>setMax(e.target.value)}/></label>
          {cursor!=null&&<span>游标 {fmt(cursor,6)} {device?'µs':'s'}</span>}</div>
        {valid.length>0&&<div className="chips">{valid.map(key=><button key={key} aria-label={'移除 '+key} onClick={()=>select(v=>v.filter(x=>x!==key))}>{key} ×</button>)}</div>}
        {alternative&&<p className="banner">各实验使用自己的时间原点。设备起止输入按主实验解释，对照使用对应的实验相对时间。
          对照{comparison.value?.length?'原点 '+fmt(comparison.value[0].origin_us,0)+' µs':''} ·
          已映射 {comparisonKeys.length} / {valid.length} 个选定信号。</p>}
        {((archivePath&&!archive.value&&!archive.error)||(comparisonPath&&!comparison.value&&!comparison.error))&&<p>载入信号…</p>}
        {!curves.some(c=>c.data.length)&&<p className="empty">等待有效样本。选择信号后可查看曲线。</p>}
        <WorkspaceScope key={isLive?captureId:activeName} id={isLive?'capture/'+captureId:'archive/'+activeName}>
          <ChartTimeProvider value={linked}>{charts.map(([key,group])=><Chart key={key} id={key} heading={key} series={group} label={key}
            cursor={cursor} onCursor={setCursor} range={domain} xUnit={device?'设备 µs':'实验相对 s'}
            yRange={[min===''?undefined:Number(min),max===''?undefined:Number(max)]}/>)}</ChartTimeProvider>
        </WorkspaceScope>
        {dataset.some(d=>d.rows.length>0)&&<section className="scroll"><table><thead><tr><th>实验</th><th>信号</th><th>单位</th><th>有效样本</th><th>最小</th><th>均值</th><th>最大</th></tr></thead><tbody>
          {dataset.flatMap(d=>d.rows.map(x=><tr key={d.role+x.key}><td>{d.name}</td><td>{x.key}</td><td>{x.unit??'原始值'}{x.missing&&' · 未归档'}</td><td>{fmt(x.stats.count,0)}</td><td>{fmt(x.stats.min,4)}</td><td>{fmt(x.stats.mean,4)}</td><td>{fmt(x.stats.max,4)}</td></tr>))}</tbody></table></section>}
      </div></div>}
  </>
}
