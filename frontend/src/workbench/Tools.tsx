import {useEffect,useRef,useState} from 'react'
import {Terminal} from '@xterm/xterm'
import {FitAddon} from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import {api,socket,type Status} from './api'
import {Err,err,post,useGet} from './data'
import {useWorkspaceState} from '../shared/WorkspaceState'

type Session={id:string;cwd:string;alive:boolean;pid:number;persistent:boolean}
export function Terminals({defaultSession=false}:{defaultSession?:boolean}={}){
  const {value,reload,error}=useGet<Session[]>('/terminals',1500)
  const sessions=value??[]
  const [id,pick]=useWorkspaceState('terminal selection',sessionStorage.getItem('rosys.terminal')??''),[problem,fail]=useState('')
  const [closing,ask]=useState(false)
  const attempted=useRef(false)
  const active=sessions.find(s=>s.id===id)??sessions.at(-1)
  async function create(){
    try{
      const session=await api<Session>('/terminals',post({persistent:true}))
      pick(session.id);sessionStorage.setItem('rosys.terminal',session.id);reload()
    }catch(x){fail(err(x))}
  }
  async function close(){
    if(!active)return
    try{await api('/terminals/'+active.id,{method:'DELETE'});pick('');sessionStorage.removeItem('rosys.terminal');ask(false);reload()}
    catch(x){fail(err(x))}
  }
  useEffect(()=>{
    if(defaultSession&&value?.length===0&&!attempted.current){
      attempted.current=true
      void create()
    }
  },[defaultSession,value])
  return <div className="terminal-workspace">
    <div className="toolbar"><button onClick={create}>新建终端</button>
      {sessions.map((s,i)=><button key={s.id} onClick={()=>{pick(s.id);sessionStorage.setItem('rosys.terminal',s.id);ask(false)}}
        aria-current={s.id===active?.id?'page':undefined} title={s.cwd}>Shell {i+1} · {s.pid}</button>)}
      {active&&<button onClick={()=>ask(true)}>关闭会话</button>}</div>
    <Err error={error||problem}/>
    {closing&&active&&<div className="confirm" role="dialog" aria-label="结束终端会话">
      <p>结束 Shell {active.pid} 及其进程组？</p><button onClick={close}>确认关闭</button> <button onClick={()=>ask(false)}>取消</button></div>}
    {active?<TerminalView key={active.id} session={active}/>:<p className="empty">没有终端会话。新会话使用当前工程目录。</p>}
  </div>
}

function TerminalView({session}:{session:Session}){
  const host=useRef<HTMLDivElement>(null),termApi=useRef<Terminal>(null)
  const [state,setState]=useState('连接中'),[error,fail]=useState('')
  useEffect(()=>{
    const term=new Terminal({fontSize:13,fontFamily:'"JetBrains Mono Nerd Font","JetBrains Mono","Noto Sans Mono CJK SC",monospace',
      theme:{background:'#1a1b26',foreground:'#c0caf5'},scrollback:3000})
    termApi.current=term
    const fit=new FitAddon()
    term.loadAddon(fit);term.open(host.current!)
    let ws:WebSocket,closed=false,timer=0,closedNormally=false
    const send=(x:unknown)=>ws?.readyState===1&&ws.send(JSON.stringify(x))
    const connect=()=>{
      ws=socket(`/terminals/${session.id}/ws`);ws.binaryType='arraybuffer'
      ws.onopen=()=>{term.reset();setState('已连接 · 持久会话');fit.fit();send({type:'resize',cols:term.cols,rows:term.rows})}
      ws.onmessage=event=>{
        if(typeof event.data==='string'){
          const msg=JSON.parse(event.data);if(msg.type==='exit'){closedNormally=true;setState('进程已退出 '+(msg.code??''))}
        }else term.write(new Uint8Array(event.data))
      }
      ws.onclose=e=>{
        if(closed||closedNormally)return
        if(e.code===4404||e.code===4401){setState('会话不可用');return}
        setState('连接中断 · 重试');timer=window.setTimeout(connect,1000)
      }
    }
    connect()
    const input=term.onData(data=>send({type:'input',data}))
    const resize=term.onResize(({cols,rows})=>send({type:'resize',cols,rows}))
    const observer=new ResizeObserver(()=>{if(host.current?.clientWidth)fit.fit()})
    observer.observe(host.current!)
    return ()=>{closed=true;clearTimeout(timer);observer.disconnect();ws?.close();input.dispose();resize.dispose();term.dispose();termApi.current=null}
  },[session.id])
  return <><div className="toolbar"><small>{session.cwd} · {state}</small>
    <button onClick={()=>{const wrapper=host.current?.closest('.terminal-workspace');if(wrapper)(document.fullscreenElement?document.exitFullscreen():wrapper.requestFullscreen()).catch(x=>fail(err(x)))}}>终端全屏</button>
    <button onClick={()=>navigator.clipboard.writeText(termApi.current?.getSelection()??'').catch(x=>fail(err(x)))}>复制选区</button>
    <button onClick={()=>navigator.clipboard.readText().then(t=>termApi.current?.paste(t),x=>fail(err(x)))}>粘贴</button></div>
    <Err error={error}/><div className="xterm-host" ref={host}/></>
}
export type Proposal={id:string;action:string;reason:string;status:string;project:string;created:number;expires:number;error?:string;result?:{state:string;error?:string}|null}
export function ProposalTable({rows,decide}:{rows:Proposal[];decide?:(id:string,decision:'approve'|'reject')=>void}){
  const statuses:Record<string,string>={pending:'待审批',approved:'已批准',rejected:'已拒绝',expired:'已过期'}
  return <div className="scroll"><table><thead><tr><th>本地时间</th><th>工程</th><th>动作</th><th>理由</th><th>审批</th><th>结果</th>{decide&&<th>操作</th>}</tr></thead>
    <tbody>{[...rows].reverse().map(p=><tr key={p.id}><td>{new Date(p.created*1000).toLocaleString()}</td><td>{p.project}</td><td>{p.action}</td><td>{p.reason||'—'}</td>
      <td>{statuses[p.status]??p.status}</td><td>{p.result?.error??p.error??p.result?.state??'—'}</td>{decide&&<td>{p.status==='pending'&&<>
        <button onClick={()=>decide(p.id,'approve')}>批准并执行</button> <button onClick={()=>decide(p.id,'reject')}>拒绝</button></>}</td>}</tr>)}</tbody></table>
    {!rows.length&&<p className="empty">暂无操作提议。</p>}</div>
}
type McpInfo={transport:string;project:string;token_configured:boolean;tools:{name:string;permission:string;summary:string;args:string;returns:string}[];policy:string}
export function Mcp({openApproval}:{openApproval:()=>void}){
  const info=useGet<McpInfo>('/ai/tools')
  const props=useGet<Proposal[]>('/ai/proposals',1200)
  const [feedback,setFeedback]=useState('')
  const command='python -m rosys workbench mcp --url '+location.origin
  const recent=props.value?.at(-1)
  return <section><h2>MCP 状态</h2><Err error={info.error||props.error}/>
    {info.value&&<><div className="status-grid">{Object.entries({'工作台 API':'可用','接入方式':info.value.transport+' · 客户端按需连接',
      '工程':info.value.project,'工具数量':info.value.tools.length,'待审批':props.value?.filter(p=>p.status==='pending').length??'未知',
      '权限':'只读查询 / 提议','最近提议':recent?.action??'暂无','AI 令牌':info.value.token_configured?'已配置':'未配置'}).map(([k,v])=><article key={k}><small>{k}</small><strong>{v}</strong></article>)}</div>
      <p>{info.value.policy}</p>
      <table><thead><tr><th>工具</th><th>功能</th><th>权限</th><th>参数</th><th>返回</th><th>状态</th></tr></thead><tbody>
        {info.value.tools.map(tool=><tr key={tool.name}><td><code>{tool.name}</code></td><td>{tool.summary}</td><td>{tool.permission==='read'?'只读':'提议'}</td>
          <td>{tool.args}</td><td>{tool.returns}</td><td>{info.value?.token_configured?'可调用':'需配置令牌'}</td></tr>)}</tbody></table></>}
    <h2>连接配置</h2><p>连接地址 {location.origin} · 在 MCP 客户端环境中设置 <code>ROSYS_AI_TOKEN</code>，令牌来自本次服务启动输出。</p>
    <pre>{command}</pre><button onClick={()=>navigator.clipboard.writeText(command).then(()=>setFeedback('已复制连接命令'),x=>setFeedback(err(x)))}>复制连接命令</button>
    <small role="status"> {feedback}</small><p>请将 AI 令牌作为秘密保管。</p>
    <div className="toolbar"><h2>近期提议</h2><button onClick={openApproval}>进入操作审批</button></div>
    <ProposalTable rows={props.value?.slice(-8)??[]}/>
  </section>
}
export function TaskLog(){
  const status=useGet<Status>('/status',700)
  const [filter,setFilter]=useWorkspaceState('log filter','')
  return <section><h2>任务与日志</h2><Err error={status.error}/>
    <label>筛选日志<input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="动作、状态或日志文本"/></label>
    {(status.value?.operations??[]).filter(o=>!filter||[o.action,o.state,o.error,...o.log.map(l=>l.line)].join(' ').toLowerCase().includes(filter.toLowerCase())).slice().reverse().map(o=><details key={o.id} open><summary>{o.action} · {o.state}</summary>
      <pre>{o.error??''}{'\n'}{o.log.map(l=>l.line).join('\n')}</pre></details>)}
    {status.value?.capture&&<pre>{JSON.stringify(status.value.capture,null,2)}</pre>}
  </section>
}
