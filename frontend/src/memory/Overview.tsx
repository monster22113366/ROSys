import {bytes,hex,partitionLabel} from './model'
import type {Region,Report} from './types'

const STATUS:Record<string,string>={fixed:'物理',confirmed:'已确认',unknown:'未确认'}
function capacity(x:Region){
  return x.capacity==null?<span title="共享池划分未确认；只给出合法范围">{bytes(x.min)}–{bytes(x.max)} <em>未确认</em></span>
    :<span>{bytes(x.capacity)} <em>{STATUS[x.capacity_status]}</em></span>
}

export function Overview({r,go}:{r:Report;go:(region:string)=>void}){
  const errors=r.diagnostics.filter(d=>d.level==='error').length
  const cards:[string,string][]=[['芯片',r.chip],['物理总容量',bytes(r.physical_bytes)+' B'],
    ['ITCM / AXI 划分',partitionLabel(r,r.confirmed_partition)],['统计完整性',r.complete?'完整':`不完整（${errors} 个错误）`],
    ['ELF/MAP 身份',r.identity.proven?'已证实同一构建':'布局一致，身份未证实']]
  return <>
    <div className="cards">{cards.map(([k,v])=><article key={k}><small>{k}</small><strong>{v}</strong></article>)}</div>
    <section><h2>物理区域 <small>单位 B；点击区域名进入地址布局</small></h2><div className="scroll"><table>
      <thead><tr>{['区域','容量','链接声明','Section 已分配','含 PT_LOAD 占用','其中预留','声明内静态未分配','超出容量'].map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{r.regions.map(x=><tr key={x.name}><td><button onClick={()=>go(x.name)}>{x.name}</button></td><td>{capacity(x)}</td>
        {[x.declared,x.allocated,x.occupied,x.reserved,x.unallocated].map((v,i)=><td key={i}>{bytes(v)}</td>)}
        <td className={x.over_capacity?'bad':undefined}>{x.capacity_status==='unknown'?'见共享划分':bytes(x.over_capacity)}</td></tr>)}</tbody></table></div>
      <p>“声明内静态未分配”只计算链接声明内、且在已确认（或所有合法划分都保证）容量内未被 Section 与 PT_LOAD 覆盖的字节。它不是运行时可用内存，堆栈实际用量无法从 ELF/MAP 得出。</p></section>
    {r.feasibility.applicable&&<section><h2>共享 SRAM 划分可行性 <small>一个划分必须同时容纳所有共享区域</small></h2><div className="scroll"><table>
      <thead><tr><th>划分</th><th>可行</th><th>原因</th></tr></thead>
      <tbody>{r.feasibility.options.map(o=><tr key={o.index}><td>{partitionLabel(r,o.option)}{r.confirmed_partition&&JSON.stringify(o.option)===JSON.stringify(r.confirmed_partition)?'（已确认）':''}</td>
        <td className={o.feasible?undefined:'bad'}>{o.feasible?'是':'否'}</td><td>{o.reasons.join('；')||'—'}</td></tr>)}</tbody></table></div></section>}
    <details open={r.diagnostics.some(d=>d.level!=='info')}><summary>解析诊断 · {r.diagnostics.length}</summary>
      <ul className="diagnostics">{r.diagnostics.map((d,i)=><li key={i} className={d.level}><b>{d.level}</b> <code>{d.code}</code> {d.message}</li>)}</ul></details>
    <details><summary>ELF/MAP 身份证据</summary><p>{r.identity.note}</p>
      <p>匹配 Section {r.identity.matched_sections} 个，全局符号地址 {r.identity.matched_symbols} 个。</p></details>
    <details><summary>PT_LOAD 与 Section 区间统计</summary>
      <pre>{r.segments.map(s=>`VMA ${hex(s.vma)}   LMA ${hex(s.lma)}   filesz ${s.filesz}   memsz ${s.memsz}`).join('\n')}</pre>
      <div className="scroll"><table><thead><tr>{['区域','视图','Section 和','并集','跨度','间隙','重叠'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{r.regions.flatMap(x=>(['runtime','image'] as const).map(k=><tr key={x.name+k}><td>{x.name}</td><td>{k==='runtime'?'运行 VMA':'镜像 LMA'}</td>
          {[x[k].sum,x[k].union,x[k].span,x[k].gaps,x[k].overlap].map((v,i)=><td key={i}>{bytes(v)}</td>)}</tr>))}</tbody></table></div></details>
    <details><summary>输入指纹</summary><p>分析时间 {r.metadata.analyzed_at}</p>
      {Object.entries(r.metadata.inputs).map(([k,v])=><pre key={k}>{k}　{v.path}{'\n'}SHA-256　{v.sha256}</pre>)}</details>
  </>
}
