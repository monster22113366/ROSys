import {useEffect,useState} from 'react'
import {api} from './api'
import {Err,err,useGet} from './data'
import type {MotionDoc} from '../motion/types'

type Model={model:string;name:string;height?:number;size?:number[];source_group?:string;roll?:string;pitch?:string;valid?:string;unit?:string;target?:Model['source_group']|Record<string,string>;legs?:{name:string;hip:number[];sign:number[]}[]}
export function ModelConfig({alternate,doc,onSave}:{alternate:boolean;doc?:MotionDoc;onSave:()=>void}){
  const endpoint='/motion/config?alternate='+alternate
  const config=useGet<Model>(endpoint)
  const [raw,edit]=useState(''),[message,setMessage]=useState(''),[error,fail]=useState('')
  const [model,setModel]=useState<Model>()
  useEffect(()=>{if(config.value){edit(JSON.stringify(config.value,null,2));setModel(config.value);setMessage('')}},[config.value])
  function update(value:Partial<Model>){if(model){const next={...model,...value};setModel(next);edit(JSON.stringify(next,null,2))}}
  async function save(){
    try{const value=JSON.parse(raw);await api(endpoint,{method:'PUT',body:JSON.stringify(value)});setModel(value);onSave();fail('');setMessage('配置已验证并保存到当前工作台工程数据目录。')}
    catch(x){fail(err(x));setMessage('')}
  }
  function exportModel(){
    const url=URL.createObjectURL(new Blob([raw],{type:'application/json'}))
    const link=document.createElement('a');link.href=url;link.download='rosys-motion-model.json';link.click()
    window.setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <section><h2>模型与数据映射</h2><Err error={error||config.error}/>
    <div className="toolbar"><label>导入模型 JSON<input type="file" accept=".json,application/json" onChange={async e=>{
      const file=e.currentTarget.files?.[0];if(!file)return
      try{if(file.size>1024*1024)throw Error('模型文件超过 1 MiB');const content=await file.text();const value=JSON.parse(content)
        if(!value||typeof value!=='object'||Array.isArray(value))throw Error('模型必须是 JSON 对象')
        edit(content);setModel(value);setMessage('');fail('')
      }catch(x){fail(err(x))}
    }}/></label><button disabled={!raw} onClick={save}>验证并保存</button><button disabled={!raw} onClick={exportModel}>导出模型 JSON</button></div>
    {message&&<p className="banner" role="status">{message}</p>}
    {model&&<><div className="toolbar"><label>名称<input value={model.name??''} onChange={e=>update({name:e.target.value})}/></label><span>{model.model}</span></div>
      {model.model==='rosys.rigid/1'&&<div className="toolbar">
        <label>根高度 (m)<input type="number" step=".01" value={model.height??0} onChange={e=>update({height:+e.target.value})}/></label>
        {(['source_group','roll','pitch','valid'] as const).map((field,i)=><label key={field}>{['实际信号组','横滚字段','俯仰字段','有效性字段'][i]}
          <input value={model[field]??''} onChange={e=>update({[field]:e.target.value})}/></label>)}
        <label>角度单位<select value={model.unit??'rad'} onChange={e=>update({unit:e.target.value})}><option>rad</option><option>deg</option></select></label>
      </div>}
      {doc?.scene.bodies.length?<details open><summary>模型节点</summary><ul>{doc.scene.bodies.map((node,i)=><li key={node}>{i} · {node}</li>)}</ul></details>:null}
      {model.legs?.length?<details><summary>五连杆关节及映射</summary><table><thead><tr><th>节点</th><th>根偏移 (m)</th><th>关节方向</th></tr></thead>
        <tbody>{model.legs.map(leg=><tr key={leg.name}><td>{leg.name}</td><td>{leg.hip?.join(', ')}</td><td>{leg.sign?.join(', ')}</td></tr>)}</tbody></table></details>:null}
      <details><summary>模型 JSON、目标、矢量与曲线映射</summary>
        {model.model==='rosys.rigid/1'&&<p>target 配置目标姿态信号组及字段。vectors 可映射三轴字段、单位、坐标系和显示比例。curves 可映射信号组中的任意列、单位和名称。</p>}
        <textarea aria-label="模型 JSON" rows={16} style={{width:'100%',fontFamily:'monospace'}} value={raw} onChange={e=>edit(e.target.value)}/></details></>}
  </section>
}
