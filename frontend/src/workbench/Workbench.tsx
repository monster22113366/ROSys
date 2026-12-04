import {useCallback,useRef,useState} from 'react'
import {DockviewReact,type DockviewApi,type DockviewReadyEvent,type IDockviewPanelProps,themeAbyss} from 'dockview-react'
import 'dockview-react/dist/styles/dockview.css'
import {api} from './api'
import {acceptLayout,LAYOUT_MODEL} from './layout'
import {PANELS,type PanelId} from './panels'

const components=Object.fromEntries(Object.entries(PANELS).map(([id,[,C]])=>[id,(_:IDockviewPanelProps)=><C/>]))

function defaultLayout(a:DockviewApi){
  a.addPanel({id:'control',component:'control',title:PANELS.control[0]})
  a.addPanel({id:'project',component:'project',title:PANELS.project[0],position:{referencePanel:'control',direction:'within'}})
  a.addPanel({id:'memory',component:'memory',title:PANELS.memory[0],position:{referencePanel:'control',direction:'right'}})
  a.addPanel({id:'motion',component:'motion',title:PANELS.motion[0],position:{referencePanel:'memory',direction:'within'}})
  a.addPanel({id:'profile',component:'profile',title:PANELS.profile[0],position:{referencePanel:'memory',direction:'within'}})
  a.addPanel({id:'live',component:'live',title:PANELS.live[0],position:{referencePanel:'control',direction:'below'}})
  a.addPanel({id:'history',component:'history',title:PANELS.history[0],position:{referencePanel:'live',direction:'within'}})
  a.getPanel('control')?.api.setActive()
  a.getPanel('memory')?.api.setActive()
}

export function Workbench(){
  const apiRef=useRef<DockviewApi|undefined>(undefined)
  const [note,setNote]=useState(''),[saved,setSaved]=useState('')
  const onReady=useCallback(async(e:DockviewReadyEvent)=>{
    apiRef.current=e.api
    let restored=false
    try{
      const layout=acceptLayout(await api('/layout'))
      if(layout){e.api.fromJSON(layout as never);restored=true}
    }catch(x){setNote('布局恢复失败，已使用默认布局：'+(x as Error).message)}
    if(!restored){e.api.clear();defaultLayout(e.api)}
    let timer=0
    e.api.onDidLayoutChange(()=>{clearTimeout(timer);timer=window.setTimeout(save,800)})
  },[])
  async function save(){
    const a=apiRef.current;if(!a)return
    try{await api('/layout',{method:'PUT',body:JSON.stringify({model:LAYOUT_MODEL,layout:a.toJSON()})});setSaved(new Date().toLocaleTimeString())}catch(x){setNote('布局保存失败：'+(x as Error).message)}
  }
  function open(id:PanelId){
    const a=apiRef.current;if(!a)return
    const existing=a.getPanel(id)
    if(existing){existing.api.setActive();return}
    a.addPanel({id:id==='terminal'?`terminal-${Date.now()}`:id,component:id,title:PANELS[id][0]})
  }
  return <div className="wb">
    <header className="wb-bar"><strong className="brand">ROSys</strong><span>Workbench</span>
      {(Object.keys(PANELS) as PanelId[]).map(id=><button key={id} onClick={()=>open(id)}>{PANELS[id][0]}</button>)}
      <button onClick={()=>{apiRef.current?.clear();defaultLayout(apiRef.current!)}}>重置布局</button>
      <span className="muted">{saved&&`布局已保存 ${saved}`}</span>{note&&<span className="bad">{note}</span>}</header>
    <div className="wb-dock"><DockviewReact components={components} onReady={onReady} theme={themeAbyss}/></div>
  </div>
}
