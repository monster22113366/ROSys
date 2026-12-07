import {bytes,hex,partitionLabel} from './model'
import type {Report} from './types'
import {Ring,fmt} from '../shared/Observations'
import {fileSize} from '../shared/units'

export function Overview({r,go}:{r:Report;go:(region:string)=>void}){
  const errors=r.diagnostics.filter(d=>d.level==='error').length
  const cards:[string,string][]=[['芯片',r.chip],['物理总容量',bytes(r.physical_bytes)+' B'],
    ['ITCM / AXI 划分',partitionLabel(r,r.confirmed_partition)],['统计完整性',r.complete?'完整':`不完整（${errors} 个错误）`],
    ['ELF/MAP 身份',r.identity.proven?'已证实同一构建':'布局一致，身份未证实']]
  return <>
    <p className="muted">{r.chip} · 物理总容量 {bytes(r.physical_bytes)} B</p>
    <div className="ring-grid">{r.regions.map(region=><Ring key={region.name} name={region.name}
      ratio={region.capacity?region.occupied/region.capacity:null}
      fraction={`${fmt(region.occupied/1024,2)}${region.capacity==null?' KiB / 未确认':' / '+fmt(region.capacity/1024,2)+' KiB'}`}
      caption={region.over_capacity?'超出容量':'静态占用率'} onClick={()=>go(region.name)}/>)}</div>
    <details><summary>容量来源与已知空闲</summary><table><thead><tr><th>区域</th><th>已用</th><th>已知空闲</th><th>链接声明</th><th>容量依据</th></tr></thead>
      <tbody>{r.regions.map(region=><tr key={region.name}><td>{region.name}</td><td>{fileSize(region.occupied)}</td>
        <td>{region.capacity==null?'未确认':fileSize(Math.max(0,region.capacity-region.occupied))}</td><td>{fileSize(region.declared)}</td>
        <td>{region.capacity_status==='unknown'?'共享划分待确认 · '+fileSize(region.min)+' – '+fileSize(region.max):
          region.capacity_status==='confirmed'?'已确认划分 '+fileSize(region.capacity):'芯片物理容量 '+fileSize(region.capacity)}</td></tr>)}</tbody></table></details>
    <p className="banner">占用按 Section 与 PT_LOAD 区间并集计算。Flash 使用载入地址，RAM 使用运行地址。阈值 60% 和 85% 用于提示。动态峰值见动态性能。</p>
    <details><summary>芯片与构建身份</summary><div className="cards">{cards.map(([k,v])=><article key={k}><small>{k}</small><strong>{v}</strong></article>)}</div></details>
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
