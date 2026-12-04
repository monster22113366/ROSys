import {useMemo,useState} from 'react'
import type {ColumnDef} from '@tanstack/react-table'
import {Grid} from '../shared/Grid'
import {require as requireModel} from '../shared/contract'
import {CHANGE_LABEL,compatibility,diffIndex,type Change} from './model'
import {memoryContract} from './contract'
import type {Report} from './types'

const KIND:Record<string,string>={region:'区域',section:'Section',module:'模块',symbol:'符号'}
const columns:ColumnDef<Change,any>[]=[{accessorKey:'kind',header:'层级',cell:c=>KIND[c.getValue()]??c.getValue()},
  {accessorKey:'name',header:'名称'},{id:'changes',header:'变化',accessorFn:c=>c.changes.map(t=>CHANGE_LABEL[t]??t).join('、')},
  {accessorKey:'delta',header:'差值 B',cell:c=>{const v=c.getValue<number>();return v>0?'+'+v:String(v)}}]

/** Baseline comparison runs the same algorithm as `rosys memory diff` (A26). */
export function Difference({r}:{r:Report}){
  const [base,setBase]=useState<{name:string;report:Report}>(),[error,fail]=useState(''),[detail,show]=useState<Change>(),[kind,setKind]=useState('')
  const rows=useMemo(()=>base?diffIndex(base.report.comparison,r.comparison):undefined,[base,r])
  const visible=useMemo(()=>rows?.filter(c=>!kind||c.kind===kind),[rows,kind])
  const compat=base?compatibility(base.report,r):undefined
  return <>
    <section><label>选择基线 memory.json，与本报告比较<input type="file" accept=".json,application/json" onChange={async e=>{
      const file=e.target.files?.[0];if(!file)return
      try{
        let parsed:unknown
        try{parsed=JSON.parse(await file.text())}catch(err){throw new Error('不是合法 JSON：'+(err as Error).message)}
        setBase({name:file.name,report:requireModel<Report>(memoryContract,parsed)});show(undefined);fail('')
      }catch(err){setBase(undefined);show(undefined);fail((err as Error).message)}
    }}/></label>
    {base&&<p>基线 {base.name}（{base.report.metadata.analyzed_at}）→ 当前 {r.metadata.analyzed_at}</p>}</section>
    {error&&<p role="alert">{error}</p>}
    {compat&&!compat.comparable&&<p role="status" className="bad">可比性受限：{compat.notes.join('；')}</p>}
    {compat&&compat.comparable&&compat.notes.length>0&&<p role="status">{compat.notes.join('；')}</p>}
    {visible&&<><div className="toolbar"><label>层级<select value={kind} onChange={e=>setKind(e.target.value)}><option value="">全部</option>{Object.entries(KIND).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label></div>
      <Grid rows={visible} columns={columns} select={show} selected={detail} empty="两份报告没有差异" label="构建差异"/></>}
    {detail&&<section><h2>{detail.name}</h2>{detail.ambiguous&&<p>歧义组：局部符号作用域未知或同一身份出现多次，不做一一配对。</p>}
      <pre>{JSON.stringify({before:detail.before,after:detail.after},null,2)}</pre></section>}
  </>
}
