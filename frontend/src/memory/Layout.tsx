import {useEffect,useMemo,useRef,useState} from 'react'
import {useWorkspaceState} from '../shared/WorkspaceState'
import {bytes,findRegion,guaranteedEnd,hex,lanes,parseAddress,partsOf,moduleLabel} from './model'
import type {Report,Section,Space} from './types'

export interface Focus {region:string; space:Space; address:number}
const LANE=22, PAGE=24
const pct=(v:number)=>`${Math.max(0,Math.min(100,v))}%`

export function Layout({r,focus,setFocus,showSymbols}:{r:Report;focus:Focus;setFocus:(f:Focus)=>void;showSymbols:(section:string)=>void}){
  const [input,setInput]=useState(hex(focus.address)),[scale,zoom]=useWorkspaceState('address zoom/'+focus.region,1),[error,fail]=useState('')
  const drag=useRef<{x:number;address:number}|null>(null)
  const [expanded,expand]=useState<number>(),[page,setPage]=useState(0)
  useEffect(()=>setInput(hex(focus.address)),[focus.address])
  const region=r.regions.find(x=>x.name===focus.region)??r.regions[0]
  const windowEnd=region.start+region.max
  const span=Math.min(region.max,Math.max(64,Math.ceil(region.max/scale)))
  const start=Math.max(region.start,Math.min(windowEnd-span,focus.address-Math.floor(span/2)))
  const end=start+span
  const pos=(s:Section)=>focus.space==='vma'?s.vma:s.lma
  function jump(n:number,space:Space){
    if(Number.isNaN(n)){fail('地址格式无效：使用 0x 前缀十六进制或十进制');return}
    const area=findRegion(r,n)
    if(!area){fail(`地址 ${hex(n)} 不在任何已知物理窗口内`);return}
    setFocus({region:area.name,address:n,space});fail('')
  }
  const visible=useMemo(()=>r.sections.filter(s=>s.alloc&&s.size>0&&pos(s)!==null&&pos(s)!<end&&pos(s)!+s.size>start),[r,start,end,focus.space])
  const placed=lanes(visible,s=>pos(s)!,s=>pos(s)!+s.size)
  const laneCount=Math.max(1,...placed.map(p=>p.lane+1))
  const capEnd=guaranteedEnd(region)
  const shade=capEnd<windowEnd?{left:pct(100*(capEnd-start)/span),width:pct(100*(windowEnd-Math.max(capEnd,start))/span)}:null

  function detail(s:Section){
    const parts=partsOf(r,s)
    return <div><p>{s.type} · {bytes(s.size)} B · 镜像 {s.image}
      　<button onClick={()=>jump(s.vma,'vma')}>VMA {hex(s.vma)}</button>
      {s.lma!==null&&<> <button onClick={()=>jump(s.lma!,'lma')}>LMA {hex(s.lma)}</button></>}
      {' '}<button onClick={()=>showSymbols(s.name)}>浏览符号</button></p>
      <div className="scroll"><table><thead><tr><th>VMA</th><th>字节</th><th>类别</th><th>归属</th><th>MAP 行</th></tr></thead>
        <tbody>{parts.slice(page*PAGE,page*PAGE+PAGE).map(p=><tr key={p.address}><td>{hex(p.address)}</td><td>{bytes(p.size)}</td>
          <td>{p.kind}{p.reason?` (${p.reason})`:''}</td><td title={p.object??''}>{p.kind==='input'?moduleLabel(p):'—'}</td><td>{p.lines.join(', ')||'—'}</td></tr>)}</tbody></table></div>
      <footer><button disabled={!page} onClick={()=>setPage(page-1)}>上一页</button><span className="page">{page+1} / {Math.max(1,Math.ceil(parts.length/PAGE))}</span>
        <button disabled={(page+1)*PAGE>=parts.length} onClick={()=>setPage(page+1)}>下一页</button></footer></div>
  }
  return <>
    <div className="toolbar">
      <label>物理区域<select value={region.name} onChange={e=>{const x=r.regions.find(y=>y.name===e.target.value)!;zoom(1);jump(x.start,focus.space)}}>{r.regions.map(x=><option key={x.name}>{x.name}</option>)}</select></label>
      <label>地址空间<select value={focus.space} onChange={e=>jump(focus.address,e.target.value as Space)}><option value="vma">VMA（运行地址）</option><option value="lma">LMA（镜像地址）</option></select></label>
      <form onSubmit={e=>{e.preventDefault();jump(parseAddress(input),focus.space)}}><label>定位地址<input value={input} onChange={e=>setInput(e.target.value)} aria-invalid={!!error}/></label><button>定位</button></form>
      <button disabled={scale<=1} onClick={()=>zoom(Math.max(1,scale/2))}>缩小</button>
      <button disabled={span<=64} onClick={()=>zoom(scale*2)}>放大</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    <section>
      <div className="axis"><span>{hex(start)}</span><span>{bytes(span)} B · {scale}× · {region.capacity_status==='unknown'?`容量未确认（保证 ${bytes(region.min)} B，最多 ${bytes(region.max)} B）`:`容量 ${bytes(region.capacity!)} B`}</span><span>{hex(end)}</span></div>
      <div className="tracks" style={{height:laneCount*LANE+10}} onWheel={e=>{
        const b=e.currentTarget.getBoundingClientRect(),anchor=start+(e.clientX-b.left)/b.width*span
        const next=Math.max(1,Math.min(region.max/Math.min(64,region.max),scale*(e.deltaY<0?1.5:1/1.5)))
        zoom(next);jump(Math.min(windowEnd-1,Math.floor(anchor)),focus.space)
      }} onPointerDown={e=>{if(e.target!==e.currentTarget)return
        drag.current={x:e.clientX,address:focus.address};e.currentTarget.setPointerCapture(e.pointerId)
      }} onPointerMove={e=>{if(!drag.current)return
        const delta=(drag.current.x-e.clientX)/e.currentTarget.clientWidth*span
        jump(Math.max(region.start,Math.min(windowEnd-1,Math.floor(drag.current.address+delta))),focus.space)
      }} onLostPointerCapture={()=>{drag.current=null}}>
        {shade&&<div className="unknown-capacity" style={shade} title={region.capacity_status==='unknown'?'该范围是否存在取决于未确认的共享划分':'超出已确认容量'}/>}
        {placed.map(({item:s,lane})=>{const a=Math.max(start,pos(s)!),b=Math.min(end,pos(s)!+s.size)
          return <button key={s.id} title={`${s.name} ${hex(pos(s))} ${bytes(s.size)} B`} aria-label={'展开 '+s.name}
            className={expanded===s.id?'active':undefined}
            style={{left:pct(100*(a-start)/span),width:`max(3px, ${100*(b-a)/span}%)`,top:5+lane*LANE,height:LANE-4}}
            onClick={()=>{expand(s.id);setPage(0)}}/>})}
        <i style={{left:pct(100*(focus.address-start)/span)}}/>
      </div>
      {laneCount>1&&<p>有 {laneCount} 条轨道：同一地址范围内的 Section 互相重叠，已分轨显示。</p>}
      <label>平移窗口<input type="range" min={region.start} max={windowEnd-1} step={Math.max(1,Math.floor(span/256))} value={Math.min(focus.address,windowEnd-1)} onChange={e=>jump(Number(e.target.value),focus.space)}/></label>
    </section>
    {visible.length===0&&<p>当前窗口没有已分配 Section。</p>}
    {visible.map(s=><section key={s.id}><button onClick={()=>{expand(expanded===s.id?undefined:s.id);setPage(0)}} aria-expanded={expanded===s.id}>
      {s.name}　{hex(pos(s))}　{bytes(s.size)} B</button>{expanded===s.id&&detail(s)}</section>)}
  </>
}
