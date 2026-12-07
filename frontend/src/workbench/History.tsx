import {useState} from 'react'
import {api,type Experiment} from './api'
import {Archive,Artifact,Err,err,post,useExperiments} from './data'
import {duration,fileSize,localTime} from '../shared/units'
import {pct} from '../shared/Observations'
import {useWorkspaceState} from '../shared/WorkspaceState'

export const KINDS:Record<string,string>={captures:'遥测 / 空间',memory_reports:'静态内存',analysis:'动态性能'}
const stamp=(x:Experiment)=>x.metadata.start_utc??x.metadata.analyzed_at??x.metadata.generated_at??x.metadata.end_utc
const label=(x:Experiment)=>x.label||x.name
const key=(x:Experiment)=>x.kind+'/'+x.name
const source=(x:Experiment)=>String(x.metadata.source??(x.synthetic?'Synthetic':'未知'))
function category(file:string){
  if(file==='raw.bin'||file==='execution.json')return '原始输入'
  if(file==='metadata.json'||file.includes('manifest'))return '元数据与完整性'
  if(file.includes('schema')||file.includes('config'))return '配置'
  if(file.endsWith('.html'))return 'HTML 报告'
  if(file.endsWith('.csv'))return '解码数据'
  if(/^profile|^memory|^summary|perfetto/.test(file))return '分析结果'
  return '其他文件'
}
export function History({tab,chosen,select,open}:{tab:string;chosen?:{kind:string;name:string};select:(e:Experiment)=>void;open:(page:string,name:string)=>void}){
  const history=useExperiments()
  const [find,setFind]=useWorkspaceState('search',''),[kind,setKind]=useWorkspaceState('kind',''),[origin,setOrigin]=useWorkspaceState('source',''),[sort,setSort]=useWorkspaceState('sort','time')
  const [selected,pick]=useWorkspaceState<string[]>('selected items',[])
  const [ask,confirm]=useState<{mode:'hide'|'delete';items:Experiment[]}>()
  const [renaming,rename]=useState<string>(),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const items=history.value??[]
  const sources=[...new Set(items.map(source))]
  const visible=items.filter(x=>(!kind||x.kind===kind)&&(!origin||source(x)===origin)&&label(x).toLowerCase().includes(find.toLowerCase()))
    .sort((a,b)=>sort==='name'?label(a).localeCompare(label(b)):sort==='module'?a.kind.localeCompare(b.kind):sort==='size'?b.bytes-a.bytes:String(stamp(b)??'').localeCompare(String(stamp(a)??'')))
  const detail=items.find(x=>x.kind===chosen?.kind&&x.name===chosen.name)
  const checked=items.filter(x=>selected.includes(key(x)))
  const act=(mode:'hide'|'delete',rows:Experiment[])=>confirm({mode,items:rows})
  async function mutate(path:string,body:unknown){
    setBusy(true)
    try{await api(path,post(body));setError('');history.reload();return true}
    catch(x){setError(err(x));return false}
    finally{setBusy(false)}
  }
  const raw=detail?.file_sizes?.['raw.bin']??(typeof detail?.metadata.bytes_received==='number'?detail.metadata.bytes_received:undefined)
  const start=detail?.metadata.start_utc,end=detail?.metadata.end_utc
  const timespan=typeof detail?.metadata.duration_us==='number'?detail.metadata.duration_us:
    typeof detail?.metadata.seconds==='number'?detail.metadata.seconds*1e6:
      typeof start==='string'&&typeof end==='string'?(Date.parse(end)-Date.parse(start))*1000:undefined
  const quality=detail?.metadata.quality as {coverage?:number;unknown_us?:number;dropped?:number}|undefined
  const decode=detail?.metadata.offline_export as {frames?:Record<string,number>;errors?:Record<string,number>}|undefined
  const groupNames=Object.keys(decode?.frames??{})
  const qualitySummary=quality?.coverage!=null?'覆盖 '+pct(quality.coverage)+' · 未知 '+duration(quality.unknown_us):
    decode?.errors?'解码问题 '+Object.values(decode.errors).reduce((a,b)=>a+b,0):Array.isArray(detail?.metadata.warnings)?'诊断 '+detail.metadata.warnings.length+' 项':'未知'
  const classified=[...new Set(detail?.files.map(category))]
  return <><Err error={error||history.error}/>
    {tab==='实验详情'?(detail?<section><h2>{label(detail)}</h2>
      <div className="status-grid">
        {Object.entries({'工程':detail.metadata.project_name??detail.metadata.project??'当前工程','实验类型':KINDS[detail.kind],'来源':source(detail),
          '开始时间':localTime(start),'结束时间':localTime(end),'处理时间':localTime(stamp(detail)),'时长':duration(timespan),
          '分析状态':detail.metadata.analysis_status??(detail.files.includes('report.html')?'已有报告':'未分析'),'原始数据':fileSize(raw),'归档占用':fileSize(detail.bytes),
          'ZIP 容量':fileSize(detail.archive_bytes),'数据分组':groupNames.join('、')||'见分析数据','数据质量':qualitySummary,
          '构建指纹':String(detail.metadata.elf_sha256??detail.metadata.build??'未知').slice(0,16)}).map(([name,value])=><article key={name}><small>{name}</small><strong>{String(value)}</strong></article>)}
      </div>
      {typeof detail.metadata.analysis_error==='string'&&<Err error={detail.metadata.analysis_error}/>}
      <div className="toolbar"><button onClick={()=>open(detail.kind==='captures'?'telemetry':detail.kind==='analysis'?'performance':'memory',detail.name)}>打开观测数据</button>
        {detail.kind==='captures'&&<button onClick={()=>open('motion',detail.name)}>空间回放</button>}
        <button onClick={()=>rename(label(detail))}>重命名</button><button onClick={()=>act('hide',[detail])}>移除记录</button>
        <button disabled={!detail.managed} onClick={()=>act('delete',[detail])}>删除实验</button>
        <button onClick={()=>api('/open-directory',post({kind:detail.kind,name:detail.name})).catch(x=>setError(err(x)))}>打开实验目录</button>
        <Archive kind={detail.kind} name={detail.name}/></div>
      {renaming!==undefined&&<form className="toolbar" onSubmit={async e=>{e.preventDefault();if(await mutate('/experiments/rename',{kind:detail.kind,name:detail.name,label:renaming}))rename(undefined)}}>
        <label>实验名称<input maxLength={120} value={renaming} onChange={e=>rename(e.target.value)}/></label><button disabled={busy||!renaming.trim()}>保存名称</button><button type="button" onClick={()=>rename(undefined)}>取消</button></form>}
      <h2>实验产物</h2>{classified.map(group=><div className="toolbar" key={group}><strong>{group}</strong>
        {detail.files.filter(file=>category(file)===group).map(file=><Artifact key={file} kind={detail.kind} name={detail.name} file={file}/>)}</div>)}
      <details><summary>UTC、精确大小、数据质量及技术元数据</summary><p>存储 ID {detail.name} · 本地文件 {detail.bytes.toLocaleString()} B · 原始 {raw?.toLocaleString()??'—'} B · ZIP {detail.archive_bytes?.toLocaleString()??'—'} B</p>
        <pre>{JSON.stringify(detail.metadata,null,2)}</pre></details>
    </section>:<p className="empty">当前记录不可用，请从实验列表选择一条记录。</p>):<>
      <div className="toolbar"><label>搜索<input value={find} onChange={e=>setFind(e.target.value)}/></label>
        <label>类别<select value={kind} onChange={e=>setKind(e.target.value)}><option value="">全部模块</option>{Object.entries(KINDS).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        <label>来源<select value={origin} onChange={e=>setOrigin(e.target.value)}><option value="">全部来源</option>{sources.map(x=><option key={x}>{x}</option>)}</select></label>
        <label>排序<select value={sort} onChange={e=>setSort(e.target.value)}><option value="time">最新时间</option><option value="name">实验名称</option><option value="module">模块</option><option value="size">最大文件</option></select></label>
        <label>{busy?'正在处理…':'导入 ROSys / O01 ZIP'}<input type="file" accept=".zip" disabled={busy} onChange={async e=>{
          const file=e.currentTarget.files?.[0];if(!file)return
          const fd=new FormData();fd.append('file',file);e.currentTarget.value='';setBusy(true)
          try{await api('/import',{method:'POST',body:fd});setError('');history.reload()}catch(x){setError(err(x))}finally{setBusy(false)}
        }}/></label></div>
      <div className="toolbar"><button disabled={!visible.length} onClick={()=>pick(visible.map(key))}>选中筛选结果</button>
        <button disabled={!checked.length} onClick={()=>pick([])}>取消选择</button><span>已选 {checked.length} 项 · 可释放 {fileSize(checked.reduce((n,x)=>n+(x.managed_bytes??0),0))}</span>
        <button disabled={!checked.length} onClick={()=>act('hide',checked)}>批量移除记录</button>
        <button disabled={!checked.length||!checked.every(x=>x.managed)} onClick={()=>act('delete',checked)}>批量删除实验</button></div>
      <section className="scroll"><table><thead><tr><th>选择</th><th>实验</th><th>模块</th><th>来源</th><th>本地时间</th><th>本地文件</th><th>操作</th></tr></thead><tbody>
        {visible.map(x=><tr key={key(x)}><td><input type="checkbox" aria-label={'选择 '+label(x)} checked={selected.includes(key(x))} onChange={e=>pick(v=>e.target.checked?[...v,key(x)]:v.filter(k=>k!==key(x)))}/></td>
          <td>{label(x)}</td><td>{KINDS[x.kind]}</td><td>{source(x)}</td><td>{localTime(stamp(x))}</td><td>{fileSize(x.bytes)}</td>
          <td><button onClick={()=>select(x)}>详情</button> <Archive kind={x.kind} name={x.name}/></td></tr>)}</tbody></table>
        {!visible.length&&<p className="empty">未找到实验。</p>}</section>
    </>}
    {ask&&<div className="confirm" role="dialog" aria-label="确认实验操作"><p>{ask.mode==='hide'?'从本工程索引移除记录，保留文件。':'永久删除 ROSys 管理的实验文件。'} 已选 {ask.items.length} 项 · 可释放 {fileSize(ask.mode==='delete'?ask.items.reduce((n,x)=>n+(x.managed_bytes??0),0):0)}</p>
      <button disabled={busy} onClick={async()=>{if(await mutate('/experiments/remove',{mode:ask.mode,confirmed:true,items:ask.items.map(({kind,name})=>({kind,name}))})){pick([]);confirm(undefined)}}}>{ask.mode==='hide'?'确认移除记录':'确认删除文件'}</button>
      <button onClick={()=>confirm(undefined)}>取消</button></div>}
  </>
}
