import {useEffect,useRef,useState} from 'react'
import {EXECUTION_TABS,type ExecutionTab} from '../profiler/ExecutionViews'
import {Ring,fmt,pct} from '../shared/Observations'
import type {Report} from '../memory/types'
import type {Profile} from '../profiler/types'
import {api,type Experiment,type Status} from './api'
import {CaptureFeed,Telemetry,TELEMETRY_TABS} from './Telemetry'
import {Memory,MEMORY_VIEWS,Motion,Performance} from './Analysis'
import {ProjectManagement,type Project,type Registry} from './Projects'
import {History,KINDS} from './History'
import {Mcp,TaskLog,Terminals} from './Tools'
import {ControlPanel} from './panels'
import {WorkspaceScope} from '../shared/WorkspaceState'
import {localTime} from '../shared/units'
import {Err,err,namePath,post,useExperiments,useGet} from './data'

const menus=[
  {id:'overview',title:'工程总览',icon:'◈',tabs:[]},
  {id:'telemetry',title:'实时遥测',icon:'∿',tabs:TELEMETRY_TABS},
  {id:'memory',title:'静态内存',icon:'▥',tabs:MEMORY_VIEWS},
  {id:'motion',title:'空间可视化',icon:'◇',tabs:['空间工作区','模型配置']},
  {id:'performance',title:'动态性能',icon:'◴',tabs:EXECUTION_TABS},
  {id:'projects',title:'工程管理',icon:'▣',tabs:[]},
  {id:'history',title:'实验历史',icon:'◷',tabs:['实验列表','实验详情']},
  {id:'tools',title:'终端与 AI',icon:'⌘',tabs:['终端','日志','MCP 状态','操作审批']}
] as const
type Page=typeof menus[number]['id']
const captureStatus=(s?:Status)=>!s?'读取状态…':s.capture?.archive_error?'归档失败':
  s.capture?.running?s.capture.stage==='recording'?'采集中':'正在归档':s.capture?
    String(s.capture.end_reason).includes('error')?'连接或数据异常':'采集已结束':'空闲'

export function Workbench(){
  const [project,setProject]=useState<Project>(),[registry,setRegistry]=useState<Registry>()
  const [page,setPage]=useState<Page>('overview'),[sub,setSub]=useState(''),[experiment,setExperiment]=useState<string>()
  const working=useRef(new Map<string,unknown>())
  const lastPage=useRef(new Map<string,Page>())
  const tabKey=(path:string,id:Page)=>JSON.stringify(['tab',path,id])
  const [selected,setSelected]=useState<Experiment>(),[collapsed,collapse]=useState(false)
  const [dock,setDock]=useState(sessionStorage.getItem('rosys.dock')??''),[full,setFull]=useState(false)
  const [error,fail]=useState('')
  const status=useGet<Status>(project?'/status?profile='+project.sha256:null,550)
  async function reload(){
    try{
      const p=await api<Project>('/project')
      sessionStorage.setItem('rosys.profile',p.sha256);setProject(p)
      setRegistry(await api<Registry>('/projects'));fail('')
    }catch(x){fail(err(x))}
  }
  useEffect(()=>{sessionStorage.removeItem('rosys.profile');reload()},[])
  useEffect(()=>{sessionStorage.setItem('rosys.dock',dock)},[dock])
  async function activate(id:string){
    const p=await api<Project>('/projects/activate',post({id}))
    sessionStorage.setItem('rosys.profile',p.sha256);setProject(p);setSelected(undefined);setExperiment(undefined)
    const previous=lastPage.current.get(p.path)??'overview';setPage(previous);setSub(String(working.current.get(tabKey(p.path,previous))??''))
    await reload();status.reload()
  }
  function go(id:string,tab?:string,item?:string){
    const target=menus.find(x=>x.id===id)
    if(!target)return
    setPage(target.id)
    const key=tabKey(project?.path??'',target.id)
    const saved=working.current.get(key)
    const next=tab??(typeof saved==='string'?saved:target.tabs[0]??'')
    setSub(next);working.current.set(key,next)
    if(project)lastPage.current.set(project.path,target.id)
    setExperiment(item)
  }
  function selectTab(tab:string){
    setSub(tab)
    if(project)working.current.set(tabKey(project.path,page),tab)
  }
  const menu=menus.find(x=>x.id===page)!
  const tab=sub||menu.tabs[0]||''
  const current=registry?.projects.find(p=>p.path===project?.path)
  const statusText=captureStatus(status.value)
  const projectKey=project?.path??'initial'
  const elf=project?.checks.find(check=>check.key==='firmware.elf')
  const map=project?.checks.find(check=>check.key==='firmware.map')
  const buildText=elf?.status==='ready'&&map?.status==='ready'?'ELF / MAP 就绪':elf||map?'构建产物缺失或未配置':'构建未配置'
  const source=String(status.value?.capture?.source??(project?.data.demo?'Synthetic / Static Analysis':'等待输入'))
  return <div className={`wb v2-workbench ${collapsed?'nav-collapsed':''}`}>
    <header className="v2-top"><button aria-label={collapsed?'展开导航':'折叠导航'} onClick={()=>collapse(v=>!v)}>☰</button><strong className="brand">ROSys</strong>
      <select aria-label="当前工程" value={current?.id??''} onChange={e=>activate(e.target.value).catch(x=>fail(err(x)))}>
        {!!registry?.projects.length?registry.projects.map(p=><option disabled={!!p.error} key={p.id} value={p.id}>{p.name}</option>):<option>{project?.data.name??'载入工程'}</option>}</select>
      <span className="status-chip" title={elf?.path}>{buildText}</span>
      <div className="spacer"/>
      <span className="status-chip" data-state={statusText}>{statusText}</span>
      <span className="status-chip">{status.value?.backend??'后端连接中'} · {status.value?.hardware_allowed?'硬件已授权':'离线'}</span>
    </header>
    <div className="v2-body"><aside className="v2-nav">
      <nav aria-label="工作空间">{menus.map((item,i)=><div key={item.id}>
        {i===0&&<small>工作空间</small>}{i===5&&<small>工程工具</small>}
        <button title={item.title} aria-label={item.title} aria-current={page===item.id?'page':undefined} onClick={()=>go(item.id)}>
          <span aria-hidden="true">{item.icon}</span><span className="nav-label">{item.title}</span></button>
      </div>)}</nav></aside>
      <div className="v2-workspace">
        <main className="v2-content">
          <div className="v2-title"><div><h1>{menu.title}</h1><small>{project?.data.name??'工程未加载'}{tab&&' · '+tab}</small></div><span className="source-chip">{source}</span></div>
          {menu.tabs.length>0&&<nav className="v2-tabs" aria-label="子视图">{menu.tabs.map(t=><button key={t} onClick={()=>selectTab(t)} aria-current={t===tab?'page':undefined}>{t}</button>)}</nav>}
          <Err error={error||status.error}/>
          {!project&&!error&&<p>载入项目配置…</p>}
          {project&&<WorkspaceScope key={projectKey} id={projectKey} store={working.current}><CaptureFeed status={status.value}>
          <WorkspaceScope key={page} id={page}><div>
            {page==='overview'&&<Overview project={project} status={status.value} go={go} select={e=>{setSelected(e);go('history','实验详情')}}/>}
            {page==='telemetry'&&<Telemetry tab={tab as typeof TELEMETRY_TABS[number]} initial={experiment} key={experiment??undefined}/>}
            {page==='memory'&&<Memory tab={tab as typeof MEMORY_VIEWS[number]} go={selectTab} initial={experiment} key={experiment??undefined}/>}
            {page==='motion'&&<Motion tab={tab} initial={experiment} key={experiment??undefined}/>}
            {page==='performance'&&<Performance tab={tab as ExecutionTab} select={selectTab} initial={experiment} key={experiment??undefined}/>}
            {page==='projects'&&<ProjectManagement project={project} registry={registry} changed={reload} activate={activate}/>}
            {page==='history'&&<History tab={tab} chosen={selected} select={e=>{setSelected(e);selectTab('实验详情')}}
              open={(id,name)=>go(id,id==='telemetry'?'历史分析':undefined,name)}/>}
            {page==='tools'&&(tab==='MCP 状态'?<Mcp openApproval={()=>selectTab('操作审批')}/>:tab==='操作审批'?<ControlPanel/>:
              tab==='日志'?<TaskLog/>:<div className="terminal-page"><Terminals defaultSession/></div>)}
          </div></WorkspaceScope></CaptureFeed></WorkspaceScope>}
        </main>
        {dock&&!(page==='tools'&&((tab==='终端'&&dock==='terminal')||(tab==='日志'&&dock==='log')))&&<div className={`v2-drawer ${full?'drawer-full':''}`}><div className="drawer-bar">
          <button aria-current={dock==='terminal'?'page':undefined} onClick={()=>setDock('terminal')}>终端</button>
          <button aria-current={dock==='log'?'page':undefined} onClick={()=>setDock('log')}>日志与任务</button><div className="spacer"/>
          <button onClick={()=>setFull(v=>!v)}>{full?'退出全屏':'全屏'}</button><button onClick={()=>{setDock('');setFull(false)}}>折叠</button>
        </div><div className="drawer-content">{dock==='terminal'?<Terminals/>:<TaskLog/>}</div></div>}
      </div>
    </div>
    <footer className="v2-status"><span>ROSys 2.1 · {status.value?.backend??'—'} · {source}</span>
      <button onClick={()=>{setDock(dock?'':'terminal');setFull(false)}}>{dock?'隐藏终端 / 日志':'终端 / 日志'}</button></footer>
  </div>
}

function Overview({project,status,go,select}:{project:Project;status?:Status;go:(p:string,t?:string,n?:string)=>void;select:(e:Experiment)=>void}){
  const {value:items}=useExperiments()
  const staticItem=items?.find(x=>x.kind==='memory_reports'&&x.name==='Normal')??items?.find(x=>x.kind==='memory_reports')
  const perfItem=items?.find(x=>x.kind==='analysis'&&x.name==='Normal')??items?.find(x=>x.kind==='analysis'&&x.files.includes('profile.json'))
  const {value:memory}=useGet<Report>(staticItem?`/memory/${namePath(staticItem.name)}`:null)
  const {value:profile}=useGet<Profile>(perfItem?`/analysis/${namePath(perfItem.name)}/profile`:null)
  const task=profile?.realtime?.[0]
  const recent=(items??[]).slice().sort((a,b)=>String(b.metadata.end_utc??b.metadata.analyzed_at??b.name).localeCompare(String(a.metadata.end_utc??a.metadata.analyzed_at??a.name))).slice(0,7)
  const ready=(key:string)=>project.checks.some(check=>check.key===key&&check.status==='ready')
  const modules=[['O01 实时遥测','telemetry',ready('telemetry.tools')?'解码器就绪':project.data.telemetry.tools?'工具目录缺失':'未配置'],
    ['O02 静态内存','memory',ready('firmware.elf')&&ready('firmware.map')?'构建可分析':'待配置或补全构建'],
    ['O03 空间可视化','motion',items?.some(x=>x.kind==='captures')?'实验可回放':'等待输入'],['O04 动态性能','performance',profile?'已分析性能数据':'等待性能记录']]
  return <>
    <div className="overview-metrics">
      {memory?.regions.filter(r=>r.capacity&&r.occupied>0).slice(0,2).map(r=><Ring key={r.name} name={r.name} caption="静态占用"
        ratio={r.capacity?r.occupied/r.capacity:null} fraction={fmt(r.occupied/1024,2)+' / '+fmt((r.capacity??0)/1024,2)+' KiB'} onClick={()=>go('memory')}/>)}
      <article className="metric"><small>控制周期预算</small><strong>{task?.mean_cpu_us==null?'—':pct(task.mean_cpu_us/task.period_us)}</strong>
        <small>{task?`${fmt(task.mean_cpu_us)} / ${fmt(task.period_us)} µs · ${profile?.source}`:'等待性能分析'}</small></article>
      <article className="metric"><small>采集状态</small><strong>{captureStatus(status)}</strong><small>{status?.backend??'—'} · {String(status?.capture?.source??'等待数据')}</small>
        {status?.capture?.name!=null&&<small>{String(status.capture.name)}</small>}</article>
    </div>
    <section className="scroll"><h2>观测模块</h2><table><thead><tr><th>模块</th><th>状态</th><th>入口</th></tr></thead><tbody>
      {modules.map(([label,id,state])=><tr key={id}><td>{label}</td><td className={state.startsWith('待')?'muted':undefined}>{state}</td><td><button onClick={()=>go(id)}>打开 {label.slice(0,3)}</button></td></tr>)}</tbody></table></section>
    <section className="scroll"><h2>最近实验</h2><table><thead><tr><th>实验</th><th>模块</th><th>来源</th><th>时间</th></tr></thead><tbody>
      {recent.map(e=><tr key={e.kind+e.name}><td><button onClick={()=>select(e)}>{e.label||e.name}</button></td><td>{KINDS[e.kind]}</td>
        <td>{String(e.metadata.source??'未知')}</td><td>{localTime(e.metadata.start_utc??e.metadata.analyzed_at??e.metadata.generated_at)}</td></tr>)}</tbody></table>
      {!recent.length&&<p className="empty">暂无已登记实验。</p>}</section>
  </>
}
