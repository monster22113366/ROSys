import {createRoot} from 'react-dom/client'
import {readEmbedded} from '../shared/embedded'
import {TelemetryReport,type TelemetryDocument} from '../telemetry/TelemetryReport'
import '../shared/theme.css'

const root=createRoot(document.getElementById('root')!)
try{
  const data=readEmbedded() as TelemetryDocument
  if(data.model!=='rosys.telemetry.report/1'||!Array.isArray(data.groups))throw new Error('遥测报告结构不受支持')
  root.render(<main><TelemetryReport doc={data}/></main>)
}catch(e){root.render(<main role="alert">无法打开遥测报告 · {String(e)}</main>)}
