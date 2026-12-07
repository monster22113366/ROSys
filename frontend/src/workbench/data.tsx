import {useEffect,useState} from 'react'
import {api,token,type Experiment} from './api'
import {useWorkspaceState} from '../shared/WorkspaceState'

export const post=(body:unknown={})=>({method:'POST',body:JSON.stringify(body)})
export const err=(x:unknown)=>x instanceof Error?x.message:String(x)
export const Err=({error}:{error:string})=>error?<p className="banner bad" role="alert">{error}</p>:null
export const namePath=encodeURIComponent
export function useGet<T>(path:string|null,ms=0){
  const [result,setResult]=useState<{path:string;value?:T;error?:string}>()
  const [revision,reload]=useState(0)
  useEffect(()=>{
    let active=true, timer=0
    const fetchValue=async()=>{
      try{if(path){const value=await api<T>(path);if(active)setResult({path,value})}}
      catch(x){if(active&&path)setResult({path,error:err(x)})}
      if(active&&ms)timer=window.setTimeout(fetchValue,ms)
    }
    fetchValue()
    return ()=>{active=false;clearTimeout(timer)}
  },[path,ms,revision])
  return {value:result?.path===path?result.value:undefined,error:result?.path===path?result.error??'':'',reload:()=>reload(x=>x+1)}
}
const EXPERIMENTS_CHANGED='rosys:experiments'
export function experimentsChanged(){window.dispatchEvent(new Event(EXPERIMENTS_CHANGED))}
export function useExperiments(){
  const result=useGet<Experiment[]>('/experiments',2800)
  const reload=result.reload
  useEffect(()=>{
    window.addEventListener(EXPERIMENTS_CHANGED,reload)
    return ()=>window.removeEventListener(EXPERIMENTS_CHANGED,reload)
  },[reload])
  return {...result,reload:experimentsChanged}
}
export function useExperimentSelection(key:string,initial?:string,fallback?:string){
  const [stored,save]=useWorkspaceState<string|undefined>(key,fallback)
  const [changed,markChanged]=useState(false)
  useEffect(()=>{if(initial!==undefined)save(initial)},[initial,save])
  function choose(name:string){save(name);markChanged(true)}
  return [changed?stored:initial??stored,choose] as const
}
export function Picker({items,value,change,label='实验',blank=false}:{items:Experiment[];value:string;change:(s:string)=>void;label?:string;blank?:boolean}){
  return <label>{label}<select value={value} onChange={e=>change(e.target.value)}>
    {(blank||!items.length||!items.some(x=>x.name===value))&&<option value="">请选择</option>}
    {items.map(x=><option key={x.name} value={x.name}>{x.label||x.name}</option>)}
  </select></label>
}
export async function download(path:string,name:string){
  const response=await fetch('/api/v1'+path,{headers:{Authorization:'Bearer '+token(),'X-ROSys-Project':sessionStorage.getItem('rosys.profile')??''}})
  if(!response.ok)throw new Error('读取失败 '+response.status)
  const url=URL.createObjectURL(await response.blob())
  const a=document.createElement('a');a.href=url;a.download=name;a.click()
  window.setTimeout(()=>URL.revokeObjectURL(url),1500)
}
export function Artifact({kind,name,file,label}:{kind:string;name:string;file:string;label?:string}){
  const [error,setError]=useState('')
  const path=`/artifacts/${kind}/${namePath(name)}/${file.split('/').map(namePath).join('/')}`
  return <><button onClick={()=>download(path,file.split('/').at(-1)!).catch(x=>setError(err(x)))}>{label??file}</button><Err error={error}/></>
}
export function Archive({kind,name}:{kind:string;name:string}){
  const [error,setError]=useState('')
  return <><button onClick={()=>download(`/export/${kind}/${namePath(name)}`,kind+'__'+name+'.zip').catch(x=>setError(err(x)))}>导出 ZIP</button><Err error={error}/></>
}
