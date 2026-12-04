import {createRoot} from 'react-dom/client'
import {ProfileApp} from '../profiler/ProfileApp'
import {readEmbedded} from '../shared/embedded'
import type {Profile} from '../profiler/types'
import '../shared/theme.css'

const root=createRoot(document.getElementById('root')!)
try{
  const p=readEmbedded() as Profile
  if(p?.model!=='rosys.profile/1')throw new Error('不兼容的性能数据模型: '+JSON.stringify(p?.model??null))
  root.render(<ProfileApp p={p}/>)
}catch(err){root.render(<main className="fatal"><h1>无法打开性能报告</h1><p role="alert">{(err as Error).message}</p></main>)}
