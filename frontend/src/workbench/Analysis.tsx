import {useEffect,useMemo,useState} from 'react'
import {MemoryViews,type MemoryTab} from '../memory/MemoryApp'
import {Difference} from '../memory/Difference'
import type {Report} from '../memory/types'
import {MotionPlayer,SceneSettings,Semantics,useSceneControls} from '../motion/MotionApp'
import {Scene} from '../motion/Scene'
import type {MotionDoc} from '../motion/types'
import {ExecutionViews,type ExecutionTab} from '../profiler/ExecutionViews'
import type {Profile} from '../profiler/types'
import {fmt,type Curve} from '../shared/Observations'
import {api} from './api'
import {Archive,Artifact,Err,Picker,download,err,namePath,post,useExperimentSelection,useExperiments,useGet} from './data'
import {useCaptureFeed,useLive} from './Telemetry'
import {MotionCurves} from '../motion/Curves'
import {ModelConfig} from './ModelConfig'
import {WorkspaceScope,useWorkspaceState} from '../shared/WorkspaceState'

export const MEMORY_VIEWS=['内存总览','地址布局','模块分析','符号分析','构建对比','分析报告'] as const
type MemoryView=typeof MEMORY_VIEWS[number]
const mapped:Record<MemoryView,MemoryTab>={'内存总览':'内存总览','地址布局':'地址布局','模块分析':'Treemap','符号分析':'符号浏览器','构建对比':'构建差异','分析报告':'内存总览'}
export function Memory({tab,go,initial}:{tab:MemoryView;go:(tab:string)=>void;initial?:string}){
  const history=useExperiments()
  const items=(history.value??[]).filter(x=>x.kind==='memory_reports')
  const [name,pick]=useExperimentSelection('report',initial),[base,baseline]=useWorkspaceState('baseline','Normal'),[other,subview]=useWorkspaceState<MemoryTab>('memory view','Treemap')
  const [preview,setPreview]=useState(false),[previewTab,setPreviewTab]=useState<MemoryTab>('内存总览')
  const [busy,wait]=useState(false),[error,fail]=useState('')
  const target=name===undefined?(items.find(x=>x.name==='Normal')??items.at(-1)):items.find(x=>x.name===name)
  const current=useGet<Report>(target?`/memory/${namePath(target.name)}`:null)
  const comparison=useGet<Report>(tab==='构建对比'&&items.some(x=>x.name===base)?`/memory/${namePath(base)}`:null)
  const [independent,setIndependent]=useState(false)
  const [inputs,setInputs]=useState({elf:'',map:'',chip:''})
  async function run(){
    wait(true)
    try{
      const r=await api<{name:string}>('/memory/analyze',independent?post(inputs):post())
      history.reload();pick(r.name);fail('')
    }catch(x){fail(err(x))}
    finally{wait(false)}
  }
  function change(t:MemoryTab){
    if(t==='Treemap'||t==='模块树'){subview(t);go('模块分析')}
    else go(Object.keys(mapped).find(k=>mapped[k as MemoryView]===t)??'内存总览')
  }
  return <>
    <div className="toolbar"><Picker items={items} value={target?.name??''} change={pick} label={tab==='构建对比'?'当前构建 B':'报告'}/>
      {tab==='构建对比'&&<Picker items={items} value={base} change={baseline} label="基线 A"/>}
      {current.value&&<span>{current.value.chip} · Static Analysis</span>}</div>
    {tab==='分析报告'&&<><div className="toolbar"><button onClick={run} disabled={busy||independent&&(!inputs.elf||!inputs.map)}>{busy?'分析中…':independent?'分析选定文件':'分析当前构建'}</button>
      <button onClick={()=>setIndependent(x=>!x)}>{independent?'当前工程分析':'独立 ELF/MAP 分析'}</button>
      {target&&<><button onClick={()=>setPreview(v=>!v)}>{preview?'关闭报告预览':'预览离线报告'}</button>
        <Artifact kind={target.kind} name={target.name} file="report.html" label="下载离线 HTML"/><Archive kind={target.kind} name={target.name}/></>}</div>
      {independent&&<div className="toolbar">{(['elf','map','chip'] as const).map(k=><label key={k}>{k.toUpperCase()} 路径<input value={inputs[k]} onChange={e=>setInputs(v=>({...v,[k]:e.target.value}))}/></label>)}</div>}</>}
    <Err error={error||current.error||comparison.error}/>
    {tab==='模块分析'&&<div className="toolbar"><button onClick={()=>subview('Treemap')}>Treemap</button><button onClick={()=>subview('模块树')}>模块排行</button></div>}
    {current.value&&target?<WorkspaceScope key={target.name} id={target.name}>
      {tab==='分析报告'?(preview?<section aria-label="静态内存报告预览"><div className="toolbar">
        {(['内存总览','地址布局','Treemap','符号浏览器','模块树'] as MemoryTab[]).map(view=><button key={view} onClick={()=>setPreviewTab(view)} aria-current={previewTab===view?'page':undefined}>{view}</button>)}
        </div><MemoryViews r={current.value} tab={previewTab} select={setPreviewTab}/></section>:null):
      tab==='构建对比'?<Difference r={current.value} baseline={comparison.value?{name:base,report:comparison.value}:undefined}/>:
      <MemoryViews r={current.value} tab={tab==='模块分析'?other:mapped[tab]} select={change}/>}
    </WorkspaceScope>:<p className="empty">{target?'正在读取报告…':name?'当前报告已移除，请选择其他报告。':'缺少内存报告。可在分析报告中分析当前构建或指定 ELF/MAP。'}</p>}
  </>
}

export function Performance({tab,initial,select}:{tab:ExecutionTab;initial?:string;select:(tab:ExecutionTab)=>void}){
  const history=useExperiments()
  const reports=(history.value??[]).filter(x=>x.kind==='analysis'&&x.files.includes('profile.json'))
  const [name,pick]=useExperimentSelection('profile',initial),[other,chooseOther]=useWorkspaceState('comparison','Stress')
  const [error,fail]=useState('')
  const target=name===undefined?(reports.find(x=>x.name==='Normal')??reports[0]):reports.find(x=>x.name===name)
  const p=useGet<Profile>(target?`/analysis/${namePath(target.name)}/profile`:null)
  const b=useGet<Profile>(tab==='性能对比'&&reports.some(x=>x.name===other)?`/analysis/${namePath(other)}/profile`:null)
  return <><div className="toolbar"><Picker items={reports} value={target?.name??''} change={pick} label="性能记录 A"/>
    {tab==='性能对比'&&<Picker items={reports} value={other} change={chooseOther} label="性能记录 B"/>}
    {target&&<button onClick={()=>download('/analysis/'+namePath(target.name)+'/perfetto',target.name+'.perfetto.json').catch(x=>fail(err(x)))}>导出 Perfetto</button>}
    {target?.files.includes('report.html')&&<Artifact kind="analysis" name={target.name} file="report.html" label="下载离线报告"/>}{target&&<Archive kind="analysis" name={target.name}/>}</div>
    <Err error={error||p.error||b.error}/>{p.value?<WorkspaceScope key={target?.name} id={target?.name??''}><ExecutionViews p={p.value} tab={tab} other={b.value} select={select}/></WorkspaceScope>:
      <p className="empty">{target?'载入性能记录…':name?'当前记录已移除，请选择其他实验。':'工程未提供性能记录。'}</p>}</>
}

export function Motion({tab,initial}:{tab:string;initial?:string}){
  const history=useExperiments()
  const items=(history.value??[]).filter(x=>x.kind==='captures'&&x.files.includes('schema.json'))
  const [name,pick]=useExperimentSelection('replay',initial)
  const [alternate,model]=useWorkspaceState('model',false),[isLive,setLive]=useWorkspaceState('live',false)
  const target=name===undefined?(items.find(x=>x.name==='Normal')??items.at(-1)):items.find(x=>x.name===name)
  const doc=useGet<MotionDoc>(target&&(!isLive||tab==='模型配置')?'/motion/'+namePath(target.name)+'?alternate='+alternate:null)
  useEffect(()=>{if(initial)setLive(false)},[initial,setLive])
  return <><div className="toolbar">
    <Picker items={items} value={target?.name??''} change={v=>{pick(v);setLive(false)}} label="回放实验"/>
    <label>模型<select value={alternate?'rigid':'project'} onChange={e=>model(e.target.value==='rigid')}>
      <option value="project">工程模型</option><option value="rigid">刚体姿态台</option></select></label>
    {tab==='空间工作区'&&<label><input type="checkbox" checked={isLive} onChange={e=>setLive(e.target.checked)}/>实时重建</label>}
  </div><Err error={doc.error}/>
  {tab==='模型配置'?<><ModelConfig key={String(alternate)} alternate={alternate} doc={doc.value} onSave={doc.reload}/>{doc.value&&<Semantics doc={doc.value}/>}</>:
    <WorkspaceScope key={String(alternate)} id={'model/'+alternate}>
      {isLive?<LiveMotion alternate={alternate}/>:doc.value?<WorkspaceScope key={target?.name} id={target?.name??''}><MotionPlayer doc={doc.value}/></WorkspaceScope>:
        <p className="empty">{target?'载入空间帧…':name?'当前实验已移除，请选择其他回放源。':'没有可回放的实验'}</p>}
    </WorkspaceScope>}</>
}

type Mapping={source_group:string;roll:string;pitch:string;unit?:string;valid?:string;target?:Omit<Mapping,'target'|'curves'>;
  curves?:{source_group:string;field:string;name:string;unit:string;valid?:string}[]}
function LiveMotion({alternate}:{alternate:boolean}){
  const {feed,status}=useCaptureFeed()
  const id=String(status?.capture?.name??'')
  const running=Boolean(status?.capture?.running)
  const current=useLive(running,true,alternate,id)
  const scene=useGet<Pick<MotionDoc,'robot'|'scene'>&{mapping:Mapping|null}>('/motion/scene?alternate='+alternate)
  const controls=useSceneControls()
  const template=useMemo(()=>scene.value?({...scene.value,frames:{poses:[]}} as unknown as MotionDoc):undefined,[scene.value])
  const mappings=scene.value?.mapping??{source_group:'imu',roll:'roll',pitch:'pitch',valid:'ok'}
  type LiveSignal={key:string;group:string;unit:string;target?:boolean;factor?:number;name?:string}
  const options:LiveSignal[]=[...(['roll','pitch'] as const).map(axis=>({key:mappings.source_group+'/'+mappings[axis],group:mappings.source_group,unit:'rad',factor:mappings.unit==='deg'?Math.PI/180:1}))]
  if(mappings.target){const target=mappings.target
    options.push(...(['roll','pitch'] as const).map(axis=>({key:target.source_group+'/'+target[axis],group:target.source_group,unit:'rad',target:true,factor:target.unit==='deg'?Math.PI/180:1})))}
  options.push(...(mappings.curves??[]).map(s=>({key:s.source_group+'/'+s.field,group:s.source_group,unit:s.unit,name:s.name})))
  const [signals,choose]=useWorkspaceState<string[]>('live motion curves',[])
  const preview:Curve[]=options.filter(s=>!signals.length||signals.includes(s.key)).map(s=>({...s,name:s.name??s.key+(s.target?' · 目标':' · 实际'),style:s.target?'dashed':'solid',
    color:s.target?'#9ece6a':undefined,data:(feed.data.current.get(s.key)??[]).slice(-1200).map(([t,v])=>[(t-feed.times.current.start)/1e6,v==null?null:v*(s.factor??1)])}))
  const [held,hold]=useWorkspaceState<number|null>('live cursor/'+id,null)
  const pose=held==null?current.pose:current.poses.reduce((best,row)=>Math.abs(Number(row.t)-held)<Math.abs(Number(best?.t??Infinity)-held)?row:best,current.pose)
  return <><Err error={scene.error}/><p className="banner">实时重建 · {running?current.state:'采集已停止 · 保留最后有效画面'} · {String(status?.capture?.source??current.source??'来源待定')}
    {pose&&' · '+fmt(Number(pose.t),0)+' µs · '+(pose.attitude==='measured'?'输入有效':String(pose.attitude))}</p>
    {template&&pose?<div className="motion-grid"><Scene doc={template} frame={0} liveFrame={pose}
      liveFrames={held==null?current.poses:current.poses.filter(p=>Number(p.t)<=Number(pose.t))} {...controls.view}/>
      <section className="motion-status"><p>{template.robot.disclaimer}</p><SceneSettings doc={template} controls={controls}/></section></div>:<p className="empty">等待有效姿态帧。可在实时遥测启动采集。</p>}
    <div className="toolbar"><label>关联信号<select multiple value={signals.length?signals:options.map(s=>s.key)} onChange={e=>choose([...e.target.selectedOptions].map(o=>o.value))}>
      {[...new Set(options.map(s=>s.key))].map(key=><option key={key}>{key}</option>)}</select></label>
      <button disabled={held===null} onClick={()=>hold(null)}>恢复跟随</button></div>
    <MotionCurves curves={preview} cursor={pose?(Number(pose.t)-feed.times.current.start)/1e6:undefined}
      seek={s=>hold(s*1e6+feed.times.current.start)}/></>
}
