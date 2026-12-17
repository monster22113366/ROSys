import {useCallback,useEffect,useMemo,useRef,useState} from 'react'
import {Shell} from '../shared/Shell'
import {Scene} from './Scene'
import {useWorkspaceState} from '../shared/WorkspaceState'
import {Curves} from './Curves'
import {advance,frameAt,seek as seekClock,step,SPEEDS,type Clock} from './timeline'
import type {MotionDoc} from './types'

const TABS=['回放','数据语义与来源'] as const
type Tab=typeof TABS[number]
const DEFAULT_SIGNALS=['q.LF.hip','q.LF.knee','p.LF.z','p_ref.LF.z','roll','pitch']
const STATUS:Record<string,string>={measured:'实测','unknown:not-zeroed':'未知（未零位）','unknown:non-finite':'未知（非有限值）',stale:'过期',missing:'无样本','unknown:imu-not-ok':'未知（IMU 未就绪）'}
const fmtT=(us:number,t0:number)=>((us-t0)/1e6).toFixed(3)+' s'

export function useSceneControls(){
  const [targets,setTargets]=useWorkspaceState('targets',true),[forces,setForces]=useWorkspaceState('vectors',false)
  const [actual,setActual]=useWorkspaceState('actual',true),[trajectory,setTrajectory]=useWorkspaceState('trajectory',false)
  const [point,setPoint]=useWorkspaceState('trajectory node',0),[trailLength,setLength]=useWorkspaceState('trajectory seconds',3)
  const [offset,setOffset]=useWorkspaceState<[number,number,number]>('trajectory offset',[0,0,0])
  return {view:{showTargets:targets,showForces:forces,showActual:actual,trajectory:trajectory?point:undefined,offset,trailLength},
    point,setPoint,setTargets,setForces,setActual,setTrajectory,setLength,setOffset}
}

export function SceneSettings({doc,controls}:{doc:MotionDoc;controls:ReturnType<typeof useSceneControls>}){
  const {view,point,setPoint,setTargets,setForces,setActual,setTrajectory,setLength,setOffset}=controls
  return <div className="scene-settings">
    <label><input type="checkbox" checked={view.showActual} onChange={e=>setActual(e.target.checked)}/>实际模型 · 实体</label>
    <label><input type="checkbox" checked={view.showTargets} onChange={e=>setTargets(e.target.checked)}/>目标模型 · 绿色线框</label>
    {doc.robot.legs.length>0&&<label><input type="checkbox" checked={view.showForces} onChange={e=>setForces(e.target.checked)}/>空间矢量（虚拟力 N）</label>}
    {!!doc.scene.vectors?.length&&<label><input type="checkbox" checked={view.showForces} onChange={e=>setForces(e.target.checked)}/>
      空间矢量 · {doc.scene.vectors.map(v=>v.name+' ('+v.unit+')').join('、')}</label>}
    <label><input type="checkbox" checked={view.trajectory!==undefined} onChange={e=>setTrajectory(e.target.checked)}/>空间点轨迹</label>
    {view.trajectory!==undefined&&<><label>局部点所属节点<select aria-label="轨迹对象" value={point} onChange={e=>setPoint(Number(e.target.value))}>
      {doc.scene.bodies.map((name,k)=><option value={k} key={name}>{name}</option>)}</select></label>
      <div className="point-offset">{(['X','Y','Z'] as const).map((axis,k)=><label key={axis}>{axis} m
        <input type="number" step=".01" aria-label={axis+' 局部偏移 (m)'} value={view.offset[k]} onChange={e=>{
          const value=Number(e.target.value);if(!Number.isFinite(value))return
          setOffset(current=>{const next:[number,number,number]=[...current];next[k]=value;return next})
        }}/></label>)}</div>
      <label>轨迹长度 (s)<input type="number" min=".1" max="30" step=".1" value={view.trailLength} onChange={e=>setLength(Math.min(30,Math.max(.1,+e.target.value)))}/></label>
      <p>青色为跟踪点和轨迹。节点局部偏移以 m 表示，世界系 +Z 向上。</p></>}
  </div>
}

export function MotionPlayer({doc}:{doc:MotionDoc}){
  const times=doc.frames.t,t0=times[0],t1=times[times.length-1]
  const origin=doc.capture.time_origin_us??t0
  const [clock,setClock]=useWorkspaceState<Clock>('replay clock',{t:t0,playing:false,speed:1,start:t0,end:t1})
  const [names,setNames]=useWorkspaceState('spatial signals',()=>DEFAULT_SIGNALS.filter(n=>doc.signals.some(s=>s.name===n)))
  const controls=useSceneControls()
  const last=useRef<number|undefined>(undefined)
  useEffect(()=>{
    if(!clock.playing){last.current=undefined;return}
    let raf=0
    const tick=(now:number)=>{const dt=last.current===undefined?0:now-last.current;last.current=now
      setClock(c=>advance(c,dt));raf=requestAnimationFrame(tick)}
    raf=requestAnimationFrame(tick)
    return ()=>{cancelAnimationFrame(raf);last.current=undefined}
  },[clock.playing,setClock])
  const i=Math.max(0,frameAt(times,clock.t))
  const seek=useCallback((t:number)=>setClock(c=>seekClock({...c,playing:false},t)),[setClock])
  const mode=doc.frames.mode[i],modeName=mode==null?'未知':doc.capture.enums.legs_mode?.[String(mode)]??String(mode)
  const validity=doc.frames.q_status[i]
  const unknown=validity.filter(x=>x!=='measured').length
  const groups=useMemo(()=>[...new Set(doc.signals.map(s=>s.group))],[doc])
  return <>
    <div className="banner-row">
      {doc.capture.synthetic&&<p className="banner synthetic" role="status">Synthetic · 合成数据{doc.capture.note&&!doc.capture.note.startsWith('合成数据')?'':doc.capture.note?'：'+doc.capture.note.replace(/^合成数据[：:]/,''):''}</p>}
      <p className="banner">根位置与 yaw 未测量（示意）· {doc.robot.disclaimer.split('.')[0]}</p>
      {doc.frames.thinned&&<p className="banner">位姿帧已按均匀网格抽取以控制体积；曲线保持原始分辨率。</p>}
    </div>
    <div className="motion-grid">
      <Scene doc={doc} frame={i} {...controls.view}/>
      <section className="motion-status"><h2>t = {fmtT(clock.t,origin)} <small>帧 {i+1}/{times.length}</small></h2>
        <p>{doc.robot.legs.length>0&&<>模式 {modeName} · </>}姿态 <b className={doc.frames.attitude[i]==='measured'?undefined:'bad'}>{doc.capture.synthetic&&doc.frames.attitude[i]==='measured'?'合成有效':STATUS[doc.frames.attitude[i]]??doc.frames.attitude[i]}</b></p>
        {validity.length>0&&<p data-state={validity[0]} className="geometry-quality">
          位姿映射 {validity.length-unknown}/{validity.length} 有效{unknown>0&&' · '+(STATUS[validity.find(x=>x!=='measured')!]??'未知')}
        </p>}
        <details><summary>场景对象</summary><ul>{doc.scene.bodies.map(body=><li key={body}>{body}</li>)}</ul></details>
        <SceneSettings doc={doc} controls={controls}/>
      </section>
    </div>
    <div className="transport">
      <button onClick={()=>setClock(c=>({...c,playing:!c.playing,t:c.t>=c.end?c.start:c.t}))}>{clock.playing?'暂停':'播放'}</button>
      <button onClick={()=>setClock(c=>step(c,times,-1))} aria-label="上一帧">◀ 帧</button>
      <button onClick={()=>setClock(c=>step(c,times,1))} aria-label="下一帧">帧 ▶</button>
      <label>倍速<select value={clock.speed} onChange={e=>setClock(c=>({...c,speed:Number(e.target.value)}))}>{SPEEDS.map(s=><option key={s} value={s}>{s}×</option>)}</select></label>
      <input aria-label="时间定位" type="range" min={t0} max={t1} step={1000} value={clock.t} onChange={e=>seek(Number(e.target.value))}/>
      <span>{fmtT(clock.t,origin)} / {fmtT(t1,origin)}</span>
    </div>
    <section><div className="toolbar"><label>曲线信号<select multiple size={6} value={names} onChange={e=>setNames([...e.target.selectedOptions].map(o=>o.value).slice(0,8))}>
      {groups.map(g=><optgroup key={g} label={g}>{doc.signals.filter(s=>s.group===g).map(s=><option key={s.name} value={s.name}>{s.name} · {s.kind}</option>)}</optgroup>)}</select></label>
      <p>实线显示反馈与推导量，虚线显示命令和虚拟量。点击曲线可定位时间。最多 8 条。</p></div>
      <Curves doc={doc} names={names} t={clock.t} t0={origin} seek={seek}/></section>
  </>
}

export function Semantics({doc}:{doc:MotionDoc}){
  return <>
    <section><h2>数据语义</h2><ul className="diagnostics">{Object.entries(doc.semantics).map(([k,v])=><li key={k}><code>{k}</code> {v}</li>)}</ul></section>
    <section><h2>坐标与模型</h2><ul className="diagnostics">{Object.entries(doc.robot.frames).map(([k,v])=><li key={k}><code>{k}</code> {v}</li>)}</ul>
      <p>{doc.robot.disclaimer}</p><p>MJCF SHA-256 {doc.scene.mjcf_sha256}</p>
      {Object.entries(doc.robot.sources).map(([k,v])=><pre key={k}>{k}　{v.path}{'\n'}SHA-256　{v.sha256}</pre>)}</section>
    <section><h2>实验</h2><p>{doc.capture.name} · schema {doc.capture.schema_fingerprint.slice(0,16)} · ELF {doc.capture.elf_sha256?.slice(0,16)??'—'}</p>
      <table><thead><tr><th>组</th><th>样本</th><th>配置 Hz</th><th>无效时间戳</th></tr></thead><tbody>
        {Object.entries(doc.groups).map(([g,v])=><tr key={g}><td>{g}</td><td>{v.count}</td><td>{v.hz}</td><td>{v.invalid_timestamps}</td></tr>)}</tbody></table>
      <p>帧统计：{Object.entries(doc.counts).map(([k,v])=>`${k}=${v}`).join('，')}</p></section>
  </>
}

export function MotionApp({doc}:{doc:MotionDoc}){
  const [tab,select]=useState<Tab>('回放')
  return <Shell feature={{id:'O03',title:'运动可视化'}} tabs={TABS} tab={tab} select={select} project={doc.capture.name}
    status={doc.capture.synthetic?<span className="bad">合成数据</span>:undefined}>
    {tab==='回放'?<MotionPlayer doc={doc}/>:<Semantics doc={doc}/>}</Shell>
}
