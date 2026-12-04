import {createRoot} from 'react-dom/client'
import {MotionApp} from '../motion/MotionApp'
import {readEmbedded} from '../shared/embedded'
import type {MotionDoc} from '../motion/types'
import '../shared/theme.css'

const root=createRoot(document.getElementById('root')!)
try{
  const doc=readEmbedded() as MotionDoc
  if(doc?.model!=='rosys.motion/1')throw new Error('不兼容的运动数据模型: '+JSON.stringify(doc?.model??null))
  root.render(<MotionApp doc={doc}/>)
}catch(err){root.render(<main className="fatal"><h1>无法打开运动报告</h1><p role="alert">{(err as Error).message}</p></main>)}
