import {useCallback,useEffect,useMemo,useRef,useState} from 'react'
import * as echarts from 'echarts/core'
import {LineChart} from 'echarts/charts'
import {GridComponent,LegendComponent,TooltipComponent} from 'echarts/components'
import {CanvasRenderer} from 'echarts/renderers'
import {Terminal} from '@xterm/xterm'
import {FitAddon} from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import {api,socket,type Experiment,type Operation,type Status} from './api'
import {MemoryViews,MEMORY_TABS,type MemoryTab} from '../memory/MemoryApp'
import {memoryContract} from '../memory/contract'
import {require as requireModel} from '../shared/contract'
import {MotionPlayer} from '../motion/MotionApp'
import {ProfileViews,PROFILE_TABS,type Tab as ProfileTab} from '../profiler/ProfileApp'
import type {Report} from '../memory/types'
import type {MotionDoc} from '../motion/types'
import type {Profile} from '../profiler/types'
echarts.use([LineChart,GridComponent,LegendComponent,TooltipComponent,CanvasRenderer])

const ACTIONS:[string,string][]=[['build','构建'],['flash','烧录'],['reset','复位'],['capture_start','开始采集'],['capture_stop','停止采集']]
const REAL_ACTIONS=new Set(['build','flash','reset','capture_start'])
const REAL_CONFIRM:Record<string,string>={
  build:'这会在配置的工程目录执行真实构建。',
  flash:'这会改写 MCU 固件并可能复位。仅在台架安全、调试器已释放且确认固件正确时执行。',
  reset:'这会复位 MCU 并运行当前板上固件，不检查它是否与所选 ELF 相同。确认台架安全且调试器已释放。',
  capture_start:'这会读取真实目标的 RTT 数据。确认台架和采集链路已准备。',
}
const Err=({e}:{e:string})=>e?<p role="alert">{e}</p>:null
function useExperiments(){
  const [list,setList]=useState<Experiment[]>([]),[error,setError]=useState('')
  const reload=useCallback(()=>api<Experiment[]>('/experiments').then(setList,e=>setError(e.message)),[])
  useEffect(()=>{reload();const t=setInterval(reload,3000);return ()=>clearInterval(t)},[reload])
  return {list,error,reload}
}

export function ProjectPanel(){
  const [p,setP]=useState<{data:{name:string};root:string;sha256:string;notes:string[];checks:{key:string;path:string;exists:boolean}[];hardware_enabled:boolean}>()
  const [e,setE]=useState('')
  useEffect(()=>{api<typeof p>('/project').then(setP,x=>setE(x.message))},[])
  if(!p)return <div className="panel"><Err e={e}/>加载中…</div>
  return <div className="panel"><h2>{p.data.name}</h2><p>根目录 {p.root}</p><p>配置 SHA-256 {p.sha256.slice(0,16)} · 硬件动作 {p.hardware_enabled?'已在配置中启用':'禁用（mock）'}</p>
    {p.notes.map(n=><p key={n}>{n}</p>)}
    <table><thead><tr><th>配置项</th><th>路径</th><th>存在</th></tr></thead><tbody>{p.checks.map(c=><tr key={c.key}><td>{c.key}</td><td title={c.path}>{c.path.split('/').slice(-3).join('/')}</td><td className={c.exists?undefined:'bad'}>{c.exists?'是':'否'}</td></tr>)}</tbody></table></div>
}

export function ControlPanel(){
  const [s,setS]=useState<Status>(),[e,setE]=useState(''),[ask,setAsk]=useState<{action:string;label:string;token:string;warning:string|null}>()
  const [proposals,setProposals]=useState<{id:string;action:string;reason:string;status:string}[]>([])
  const refresh=useCallback(()=>{api<Status>('/status').then(setS,x=>setE(x.message));api<typeof proposals>('/ai/proposals').then(setProposals,()=>{})},[])
  useEffect(()=>{refresh();const t=setInterval(refresh,500);return ()=>clearInterval(t)},[refresh])
  async function request(action:string,label:string){
    try{const c=await api<{token:string;warning:string|null}>(`/actions/${action}/confirm`,{method:'POST'});setAsk({action,label,token:c.token,warning:c.warning});setE('')}catch(x){setE((x as Error).message)}
  }
  async function confirm(){
    if(!ask)return
    try{await api(`/actions/${ask.action}`,{method:'POST',body:JSON.stringify({confirm:ask.token})});setE('')}catch(x){setE((x as Error).message)}
    setAsk(undefined);refresh()
  }
  const running=(s?.operations??[]).filter(o=>o.state==='running'||o.state==='pending')
  return <div className="panel"><p className="banner">后端 {s?.backend??'…'} · 硬件 {s?.hardware_allowed?'允许':'禁用'} · {s?.note}</p>
    <div className="toolbar">{ACTIONS.map(([a,l])=><button key={a}
      disabled={!s||(s.backend!=='mock'&&REAL_ACTIONS.has(a)&&!s.hardware_allowed)}
      onClick={()=>request(a,l)}>{l}</button>)}</div>
    {ask&&<div className="confirm" role="dialog" aria-label="确认动作"><p>确认执行「{ask.label}」？此确认只对这一次动作有效。</p>
      {(s?.backend!=='mock'&&REAL_CONFIRM[ask.action]||ask.warning)&&<p className="bad">{s?.backend!=='mock'&&REAL_CONFIRM[ask.action]||ask.warning}</p>}
      <button onClick={confirm}>确认执行</button> <button onClick={()=>setAsk(undefined)}>放弃</button></div>}
    <Err e={e}/>
    {proposals.filter(p=>p.status==='pending').map(p=><div key={p.id} className="confirm"><p>AI 提议：{p.action}（{p.reason}）</p>
      <button onClick={()=>api(`/ai/proposals/${p.id}/approve`,{method:'POST'}).then(refresh,x=>setE(x.message))}>批准并执行</button> <button onClick={()=>api(`/ai/proposals/${p.id}/reject`,{method:'POST'}).then(refresh)}>拒绝</button></div>)}
    {s?.capture&&<p>{s.capture.running?'采集中：':'采集结束：'}{String(s.capture.bytes_received)} B，帧 {JSON.stringify(s.capture.frames)}，解码错误 {JSON.stringify(s.capture.decoder_errors)}
      {s.capture.identity!=null&&<>，身份 {String(s.capture.identity)}</>}
      {s.capture.end_reason!=null&&<>，结束原因 {String(s.capture.end_reason)}</>}
      {s.capture.archive_error!=null&&<>，归档错误 {String(s.capture.archive_error)}</>}</p>}
    <table><thead><tr><th>动作</th><th>状态</th><th>信息</th><th></th></tr></thead><tbody>{[...(s?.operations??[])].reverse().slice(0,12).map((o:Operation)=><tr key={o.id}>
      <td>{o.action}</td><td className={o.state==='failed'||o.state==='timed_out'?'bad':undefined}>{o.state}</td><td>{o.error??o.log.at(-1)?.line??''}</td>
      <td>{running.includes(o)&&<button onClick={()=>api(`/operations/${o.id}/cancel`,{method:'POST'}).then(refresh)}>取消</button>}</td></tr>)}</tbody></table></div>
}

/** O01 live curves: bounded ring per signal; drops reported by the server are displayed. */
export function LivePanel(){
  const ref=useRef<HTMLDivElement>(null)
  const [status,setStatus]=useState('未连接'),[dropped,setDropped]=useState(0),[signal,setSignal]=useState('roll'),[group,setGroup]=useState('imu')
  const ring=useRef<Map<string,[number,number][]>>(new Map())
  const [names,setNames]=useState<string[]>([])
  useEffect(()=>{
    const chart=echarts.init(ref.current!),ro=new ResizeObserver(()=>chart.resize());ro.observe(ref.current!)
    let ws:WebSocket|undefined,closed=false,timer=0
    const connect=()=>{
      ws=socket('/live');setStatus('连接中')
      ws.onmessage=ev=>{const m=JSON.parse(ev.data)
        if(m.type==='idle'){setStatus('无运行中的采集');return}
        if(m.type==='end'){setStatus('采集已结束');return}
        setStatus('实时');setDropped(m.dropped)
        for(const f of m.frames)for(const [k,v] of Object.entries(f.fields as Record<string,number>)){
          const key=f.group+'/'+k;let r=ring.current.get(key);if(!r){r=[];ring.current.set(key,r)}
          r.push([f.t_us/1e6,v]);if(r.length>3000)r.splice(0,r.length-3000)}
      }
      ws.onclose=()=>{if(!closed){setStatus('已断开，3 s 后重连');timer=window.setTimeout(connect,3000)}}
    }
    connect()
    const draw=setInterval(()=>{setNames([...ring.current.keys()].sort())
      const data=ring.current.get(group+'/'+signal)??[]
      chart.setOption({animation:false,textStyle:{color:'#c0caf5'},grid:{left:50,right:10,top:10,bottom:30},xAxis:{type:'value',scale:true,name:'s'},yAxis:{type:'value',scale:true},
        series:[{type:'line',data,showSymbol:false,sampling:'lttb',lineStyle:{width:1}}]})},250)
    return ()=>{closed=true;clearTimeout(timer);clearInterval(draw);ws?.close();ro.disconnect();chart.dispose()}
  },[signal,group])
  return <div className="panel"><div className="toolbar"><span>{status} · 本连接丢弃 {dropped}（显示侧，原始记录不受影响）</span>
    <label>信号<select value={group+'/'+signal} onChange={e=>{const [g,...s]=e.target.value.split('/');setGroup(g);setSignal(s.join('/'))}}>
      {[group+'/'+signal,...names.filter(n=>n!==group+'/'+signal)].map(n=><option key={n}>{n}</option>)}</select></label></div>
    <div className="chart small" ref={ref} role="img" aria-label="实时曲线"/></div>
}

export function MemoryPanel(){
  const {list,reload}=useExperiments()
  const reports=list.filter(x=>x.kind==='memory_reports')
  const [name,setName]=useState<string>(),[r,setR]=useState<Report>(),[tab,setTab]=useState<MemoryTab>('内存总览'),[e,setE]=useState(''),[busy,setBusy]=useState(false)
  useEffect(()=>{if(!name&&reports.length)setName(reports[reports.length-1].name)},[reports,name])
  useEffect(()=>{if(name)api(`/memory/${name}`).then(x=>{setR(requireModel<Report>(memoryContract,x));setE('')},x=>setE(x.message))},[name])
  async function run(){setBusy(true);try{const x=await api<{name:string}>('/memory/analyze',{method:'POST'});await reload();setName(x.name)}catch(x){setE((x as Error).message)}setBusy(false)}
  return <div className="panel"><div className="toolbar"><button disabled={busy} onClick={run}>{busy?'分析中…':'分析当前构建'}</button>
    <label>报告<select value={name??''} onChange={e=>setName(e.target.value)}>{reports.map(x=><option key={x.name}>{x.name}</option>)}</select></label>
    <nav className="tabs">{MEMORY_TABS.map(t=><button key={t} aria-current={t===tab?'page':undefined} onClick={()=>setTab(t)}>{t}</button>)}</nav></div>
    <Err e={e}/>{r&&<MemoryViews r={r} tab={tab} select={setTab}/>}</div>
}

export function MotionPanel(){
  const {list}=useExperiments()
  const caps=list.filter(x=>x.kind==='captures'&&x.files.includes('schema.json'))
  const [name,setName]=useState<string>(),[doc,setDoc]=useState<MotionDoc>(),[e,setE]=useState('')
  useEffect(()=>{if(name)api<MotionDoc>(`/motion/${name}`).then(d=>{setDoc(d);setE('')},x=>{setDoc(undefined);setE(x.message)})},[name])
  return <div className="panel"><div className="toolbar"><label>实验<select value={name??''} onChange={e=>setName(e.target.value)}><option value="">选择实验</option>
    {caps.map(x=><option key={x.name}>{x.name}</option>)}</select></label></div><Err e={e}/>{doc&&<MotionPlayer key={name} doc={doc}/>}</div>
}

export function ProfilePanel(){
  const {list}=useExperiments()
  const items=list.filter(x=>x.kind==='analysis'&&x.files.includes('profile.json'))
  const [name,setName]=useState<string>(),[p,setP]=useState<Profile>(),[tab,setTab]=useState<ProfileTab>('函数表'),[e,setE]=useState('')
  useEffect(()=>{if(name)api<Profile>(`/analysis/${name}/profile`).then(x=>{setP({...x,calls:x.calls.slice(0,200000),t0:Math.min(...x.calls.filter(c=>c.begin!=null).map(c=>c.begin!))} as Profile);setE('')},x=>setE(x.message))},[name])
  return <div className="panel"><div className="toolbar"><label>分析<select value={name??''} onChange={e=>setName(e.target.value)}><option value="">选择</option>{items.map(x=><option key={x.name}>{x.name}</option>)}</select></label>
    <nav className="tabs">{PROFILE_TABS.map(t=><button key={t} aria-current={t===tab?'page':undefined} onClick={()=>setTab(t)}>{t}</button>)}</nav></div>
    <Err e={e}/>{p&&<ProfileViews p={p} tab={tab}/>}</div>
}

export function HistoryPanel(){
  const {list,reload,error}=useExperiments()
  const [e,setE]=useState('')
  async function download(x:Experiment){
    try{const r=await fetch(`/api/v1/export/${x.kind}/${x.name}`,{headers:{Authorization:'Bearer '+sessionStorage.getItem('rosys.token')}})
      if(!r.ok)throw new Error((await r.json()).error);const url=URL.createObjectURL(await r.blob())
      const a=document.createElement('a');a.href=url;a.download=`${x.kind}__${x.name}.zip`;a.click();URL.revokeObjectURL(url)}catch(x){setE((x as Error).message)}
  }
  return <div className="panel"><div className="toolbar"><label>导入 ROSys ZIP<input type="file" accept=".zip" onChange={async ev=>{const f=ev.target.files?.[0];if(!f)return
    const fd=new FormData();fd.append('file',f);try{await api('/import',{method:'POST',body:fd});setE('');reload()}catch(x){setE((x as Error).message)}}}/></label></div>
    <Err e={e||error}/>
    <table><thead><tr><th>类别</th><th>名称</th><th>大小</th><th>来源</th><th></th></tr></thead><tbody>{list.map(x=><tr key={x.kind+x.name}>
      <td>{x.kind}</td><td>{x.name}</td><td>{x.bytes.toLocaleString()} B</td><td className={x.synthetic?'bad':undefined}>{x.synthetic?'合成/mock':'实测或分析'}</td>
      <td><button onClick={()=>download(x)}>导出 ZIP</button></td></tr>)}</tbody></table></div>
}

export function TerminalPanel(){
  const host=useRef<HTMLDivElement>(null),[state,setState]=useState('启动中'),[e,setE]=useState('')
  useEffect(()=>{
    const term=new Terminal({fontSize:13,theme:{background:'#1f2335',foreground:'#c0caf5'},convertEol:false}),fit=new FitAddon()
    term.loadAddon(fit);term.open(host.current!);fit.fit()
    let ws:WebSocket|undefined,sid='',disposed=false
    api<{id:string;cwd:string}>('/terminals',{method:'POST',body:JSON.stringify({cols:term.cols,rows:term.rows})}).then(s=>{
      if(disposed){api(`/terminals/${s.id}`,{method:'DELETE'});return}
      sid=s.id;ws=socket(`/terminals/${s.id}/ws`);ws.binaryType='arraybuffer'
      ws.onopen=()=>setState(`工作目录 ${s.cwd}`)
      ws.onmessage=ev=>{if(typeof ev.data==='string'){const m=JSON.parse(ev.data);if(m.type==='exit')setState('进程已退出 '+(m.code??''))}else term.write(new Uint8Array(ev.data))}
      ws.onclose=()=>setState(s=>s.startsWith('进程')?s:'连接已断开（服务端将在宽限期后结束进程）')
      term.onData(d=>ws?.readyState===1&&ws.send(new TextEncoder().encode(d)))
      term.onResize(({cols,rows})=>ws?.readyState===1&&ws.send(JSON.stringify({type:'resize',cols,rows})))
    },x=>setE(x.message))
    const ro=new ResizeObserver(()=>{try{fit.fit()}catch{}});ro.observe(host.current!)
    return ()=>{disposed=true;ro.disconnect();ws?.close();if(sid)api(`/terminals/${sid}`,{method:'DELETE'}).catch(()=>{});term.dispose()}
  },[])
  return <div className="panel term"><p className="banner">{state} · 关闭此面板会结束终端进程</p><Err e={e}/><div className="xterm-host" ref={host}/></div>
}

export const PANELS={project:['工程',ProjectPanel],control:['实验控制',ControlPanel],live:['O01 实时曲线',LivePanel],memory:['O02 静态内存',MemoryPanel],
  motion:['O03 运动',MotionPanel],profile:['O04 性能',ProfilePanel],history:['数据与历史',HistoryPanel],terminal:['终端',TerminalPanel]} as const
export type PanelId=keyof typeof PANELS
export const usePanelIds=()=>useMemo(()=>Object.keys(PANELS) as PanelId[],[])
