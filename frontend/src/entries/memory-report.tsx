import {createRoot} from 'react-dom/client'
import {MemoryApp} from '../memory/MemoryApp'
import {memoryContract} from '../memory/contract'
import {require as requireModel} from '../shared/contract'
import {readEmbedded} from '../shared/embedded'
import type {Report} from '../memory/types'
import '../shared/theme.css'

const root=createRoot(document.getElementById('root')!)
try{
  const report=requireModel<Report>(memoryContract,readEmbedded())
  root.render(<MemoryApp r={report}/>)
}catch(err){
  root.render(<main className="fatal"><h1>无法打开报告</h1><p role="alert">{(err as Error).message}</p></main>)
}
