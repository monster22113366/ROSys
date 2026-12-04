import {useCallback,useEffect,useMemo,useRef,useState} from 'react'
import {Shell} from '../shared/Shell'
import {Scene} from './Scene'
import {Curves} from './Curves'
import {advance,frameAt,seek as seekClock,step,SPEEDS,type Clock} from './timeline'
import type {MotionDoc} from './types'

const TABS=['回放','数据语义与来源'] as const
type Tab=typeof TABS[number]
const DEFAULT_SIGNALS=['q.LF.hip','q.LF.knee','p.LF.z','p_ref.LF.z','roll','pitch']
const STATUS:Record<string,string>={measured:'实测','unknown:not-zeroed':'未知（未零位）','unknown:non-finite':'未知（非有限值）',stale:'过期',missing:'无样本','unknown:imu-not-ok':'未知（IMU 未就绪）'}
const fmtT=(us:number,t0:number)=>((us-t0)/1e6).toFixed(3)+' s'

export function MotionPlayer({doc}:{doc:MotionDoc}){
  const times=doc.frames.t,t0=times[0],t1=times[times.length-1]
  const [clock,setClock]=useState<Clock>({t:t0,playing:false,speed:1,start:t0,end:t1})
  const [names,setNames]=useState(DEFAULT_SIGNALS.filter(n=>doc.signals.some(s=>s.name===n)))
  const [targets,setTargets]=useState(true),[forces,setForces]=useState(false)
  const last=useRef<number|undefined>(undefined)
  useEffect(()=>{
    if(!clock.playing){last.current=undefined;return}
    let raf=0
    const tick=(now:number)=>{const dt=last.current===undefined?0:now-last.current;last.current=now
      setClock(c=>advance(c,dt));raf=requestAnimationFrame(tick)}
    raf=requestAnimationFrame(tick)
    return ()=>cancelAnimationFrame(raf)
  },[clock.playing])
  const i=Math.max(0,frameAt(times,clock.t))
  const seek=useCallback((t:number)=>setClock(c=>seekClock({...c,playing:false},t)),[])
  const mode=doc.frames.mode[i],modeName=mode==null?'未知':doc.capture.enums.legs_mode?.[String(mode)]??String(mode)
  const groups=useMemo(()=>[...new Set(doc.signals.map(s=>s.group))],[doc])
  return <>
    <div className="banner-row">
      {doc.capture.synthetic&&<p className="banner synthetic" role="status">合成数据，不是实测{doc.capture.note&&!doc.capture.note.startsWith('合成数据')?'':doc.capture.note?'：'+doc.capture.note.replace(/^合成数据[：:]/,''):''}</p>}
      <p className="banner">根位置与 yaw 未测量（示意）· {doc.robot.disclaimer.split('.')[0]}</p>
      {doc.frames.thinned&&<p className="banner">位姿帧已按均匀网格抽取以控制体积；曲线保持原始分辨率。</p>}
    </div>
    <div className="motion-grid">
      <Scene doc={doc} frame={i} showTargets={targets} showForces={forces}/>
      <section className="motion-status"><h2>t = {fmtT(clock.t,t0)} <small>帧 {i+1}/{times.length}</small></h2>
        <p>模式 {modeName} · 姿态 <b className={doc.frames.attitude[i]==='measured'?undefined:'bad'}>{STATUS[doc.frames.attitude[i]]??doc.frames.attitude[i]}</b></p>
        <table><thead><tr><th>腿</th><th>关节角</th></tr></thead><tbody>{doc.robot.legs.map((l,k)=><tr key={l}><td>{l}</td>
          <td className={doc.frames.q_status[i][k]==='measured'?undefined:'bad'}>{STATUS[doc.frames.q_status[i][k]]??doc.frames.q_status[i][k]}</td></tr>)}</tbody></table>
        <label><input type="checkbox" checked={targets} onChange={e=>setTargets(e.target.checked)}/> 足端目标（绿框，命令）与固件足端（橙点，推导）</label>
        <label><input type="checkbox" checked={forces} onChange={e=>setForces(e.target.checked)}/> 虚拟力箭头（VMC 期望力，非实测接触力）</label>
        <p className="legend">虚影/线框腿 = 关节角未知，按折叠位姿示意，不是实测姿态。</p>
      </section>
    </div>
    <div className="transport">
      <button onClick={()=>setClock(c=>({...c,playing:!c.playing,t:c.t>=c.end?c.start:c.t}))}>{clock.playing?'暂停':'播放'}</button>
      <button onClick={()=>setClock(c=>step(c,times,-1))} aria-label="上一帧">◀ 帧</button>
      <button onClick={()=>setClock(c=>step(c,times,1))} aria-label="下一帧">帧 ▶</button>
      <label>倍速<select value={clock.speed} onChange={e=>setClock(c=>({...c,speed:Number(e.target.value)}))}>{SPEEDS.map(s=><option key={s} value={s}>{s}×</option>)}</select></label>
      <input aria-label="时间定位" type="range" min={t0} max={t1} step={1000} value={clock.t} onChange={e=>seek(Number(e.target.value))}/>
      <span>{fmtT(clock.t,t0)} / {fmtT(t1,t0)}</span>
    </div>
    <section><div className="toolbar"><label>曲线信号<select multiple size={6} value={names} onChange={e=>setNames([...e.target.selectedOptions].map(o=>o.value).slice(0,8))}>
      {groups.map(g=><optgroup key={g} label={g}>{doc.signals.filter(s=>s.group===g).map(s=><option key={s.name} value={s.name}>{s.name} · {s.kind}</option>)}</optgroup>)}</select></label>
      <p>实线 = 实测/推导；虚线 = 命令或虚拟量。点击曲线可定位时间。最多 8 条。</p></div>
      <Curves doc={doc} names={names} t={clock.t} t0={t0} seek={seek}/></section>
  </>
}

function Semantics({doc}:{doc:MotionDoc}){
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
