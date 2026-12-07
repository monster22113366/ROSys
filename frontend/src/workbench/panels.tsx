import {useCallback,useEffect,useState} from 'react'
import {api,type Operation,type Status} from './api'
import {ProposalTable,type Proposal} from './Tools'
const ACTIONS:[string,string][]=[['build','构建'],['flash','烧录'],['reset','复位'],['capture_start','开始采集'],['capture_stop','停止采集']]
const REAL_ACTIONS=new Set(['build','flash','reset','capture_start'])
const REAL_CONFIRM:Record<string,string>={
  build:'这会在配置的工程目录执行真实构建。',
  flash:'这会改写 MCU 固件并可能复位。仅在台架安全、调试器已释放且确认固件正确时执行。',
  reset:'这会复位 MCU 并运行当前板上固件，不检查它是否与所选 ELF 相同。确认台架安全且调试器已释放。',
  capture_start:'这会读取真实目标的 RTT 数据。确认台架和采集链路已准备。',
}
const Err=({e}:{e:string})=>e?<p role="alert">{e}</p>:null
export function ControlPanel(){
  const [s,setS]=useState<Status>(),[e,setE]=useState(''),[ask,setAsk]=useState<{action:string;label:string;token:string;warning:string|null}>()
  const [proposals,setProposals]=useState<Proposal[]>([])
  const [decision,setDecision]=useState<{id:string;action:string}>()
  const refresh=useCallback(()=>{api<Status>('/status').then(setS,x=>setE(x.message));api<Proposal[]>('/ai/proposals').then(setProposals,x=>setE(x.message))},[])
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
    <h2>AI 操作提议</h2><ProposalTable rows={proposals} decide={(id,d)=>{
      if(d==='approve'){setDecision({id,action:proposals.find(p=>p.id===id)?.action??''});return}
      api('/ai/proposals/'+id+'/reject',{method:'POST'}).then(refresh,x=>setE(x.message))
    }}/>
    {decision&&<div className="confirm" role="dialog" aria-label="确认审批">
      <p>批准并执行 {decision.action}？{s?.backend!=='mock'&&REAL_CONFIRM[decision.action]}</p>
      <button onClick={()=>{api('/ai/proposals/'+decision.id+'/approve',{method:'POST'}).then(refresh,x=>setE(x.message));setDecision(undefined)}}>确认批准</button>
      <button onClick={()=>setDecision(undefined)}>取消</button></div>}
    {s?.capture&&<p>{s.capture.running?'采集中：':'采集结束：'}{String(s.capture.bytes_received)} B，帧 {JSON.stringify(s.capture.frames)}，解码错误 {JSON.stringify(s.capture.decoder_errors)}
      {s.capture.identity!=null&&<>，身份 {String(s.capture.identity)}</>}
      {s.capture.end_reason!=null&&<>，结束原因 {String(s.capture.end_reason)}</>}
      {s.capture.archive_error!=null&&<>，归档错误 {String(s.capture.archive_error)}</>}</p>}
    <table><thead><tr><th>动作</th><th>状态</th><th>信息</th><th></th></tr></thead><tbody>{[...(s?.operations??[])].reverse().slice(0,12).map((o:Operation)=><tr key={o.id}>
      <td>{o.action}</td><td className={o.state==='failed'||o.state==='timed_out'?'bad':undefined}>{o.state}</td><td>{o.error??o.log.at(-1)?.line??''}</td>
      <td>{running.includes(o)&&<button onClick={()=>api(`/operations/${o.id}/cancel`,{method:'POST'}).then(refresh)}>取消</button>}</td></tr>)}</tbody></table></div>
}
