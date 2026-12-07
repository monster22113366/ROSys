import {useMemo,useState} from 'react'
import type {ColumnDef} from '@tanstack/react-table'
import {Grid} from '../shared/Grid'
import {require as requireModel} from '../shared/contract'
import {CHANGE_LABEL,compatibility,diffIndex,type Change} from './model'
import {memoryContract} from './contract'
import {useWorkspaceState} from '../shared/WorkspaceState'
import {fileSize,localTime} from '../shared/units'
import type {Report} from './types'

const KIND:Record<string,string>={region:'区域',section:'Section',module:'模块',symbol:'符号'}
const columns:ColumnDef<Change,any>[]=[{accessorKey:'kind',header:'层级',cell:c=>KIND[c.getValue()]??c.getValue()},
  {accessorKey:'name',header:'名称'},{id:'changes',header:'变化',accessorFn:c=>c.changes.map(t=>CHANGE_LABEL[t]??t).join('、')},
  {accessorKey:'delta',header:'差值 B',cell:c=>{const v=c.getValue<number>();return v>0?'+'+v:String(v)}},
  {id:'percent',header:'相对基线',accessorFn:c=>{const before=c.before.reduce((n,row)=>n+row.size,0);return before?c.delta/before:null},
    cell:c=>c.getValue()==null?'—':Number(c.getValue()).toLocaleString(undefined,{style:'percent',maximumFractionDigits:2})}]

/** Baseline comparison runs the same algorithm as `rosys memory diff` (A26). */
export function Difference({r,baseline}:{r:Report;baseline?:{name:string;report:Report}}){
  const [uploaded,setBase]=useWorkspaceState<{name:string;report:Report}|undefined>('local memory baseline',undefined),[error,fail]=useState(''),[detail,show]=useState<Change>(),[kind,setKind]=useWorkspaceState('build comparison layer','')
  const base=uploaded??baseline
  const rows=useMemo(()=>base?diffIndex(base.report.comparison,r.comparison):undefined,[base,r])
  const visible=useMemo(()=>rows?.filter(c=>!kind||c.kind===kind),[rows,kind])
  const compat=base?compatibility(base.report,r):undefined
  return <>
    <section><details><summary>可选的本地基线文件</summary><label>选择基线 memory.json，与本报告比较<input type="file" accept=".json,application/json" onChange={async e=>{
      const file=e.target.files?.[0];if(!file)return
      try{
        let parsed:unknown
        try{parsed=JSON.parse(await file.text())}catch(err){throw new Error('不是合法 JSON：'+(err as Error).message)}
        setBase({name:file.name,report:requireModel<Report>(memoryContract,parsed)});show(undefined);fail('')
      }catch(err){setBase(undefined);show(undefined);fail((err as Error).message)}
    }}/></label>{uploaded&&<button onClick={()=>setBase(undefined)}>移除本地基线</button>}</details>
    {base&&<><p>基线 {base.name}（{localTime(base.report.metadata.analyzed_at)}）→ 当前 {localTime(r.metadata.analyzed_at)}</p>
      <p>ELF {base.report.metadata.inputs.elf?.sha256?.slice(0,12)??'—'} → {r.metadata.inputs.elf?.sha256?.slice(0,12)??'—'}</p></>}</section>
    {error&&<p role="alert">{error}</p>}
    {compat&&!compat.comparable&&<p role="status" className="bad">可比性受限：{compat.notes.join('；')}</p>}
    {compat&&compat.comparable&&compat.notes.length>0&&<p role="status">{compat.notes.join('；')}</p>}
    {rows&&<section><h2>物理区域占用变化</h2>
      {rows.filter(x=>x.kind==='region').map(x=><div key={x.key} className="diff-meter"><span>{x.name}</span>
        <meter min={0} max={Math.max(1,...rows.filter(y=>y.kind==='region').map(y=>Math.abs(y.delta)))} value={Math.abs(x.delta)}/>
        <strong className={x.delta>0?'warn':'good'}>{x.delta>0?'+':x.delta<0?'−':''}{fileSize(Math.abs(x.delta))}</strong></div>)}
      <p>区域、Section、模块和符号分别比较，区域条带按变化量绝对值绘制。</p></section>}
    {visible&&<><div className="toolbar"><label>层级<select value={kind} onChange={e=>setKind(e.target.value)}><option value="">全部</option>{Object.entries(KIND).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label></div>
      <Grid rows={visible} columns={columns} select={show} selected={detail} empty="两份报告没有差异" label="构建差异"/></>}
    {detail&&<section><h2>{detail.name}</h2>{detail.ambiguous&&<p>歧义组：局部符号作用域未知或同一身份出现多次，不做一一配对。</p>}
      <details><summary>构建对象明细</summary><pre>{JSON.stringify({before:detail.before,after:detail.after},null,2)}</pre></details></section>}
  </>
}
