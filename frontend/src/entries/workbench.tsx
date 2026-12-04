import {createRoot} from 'react-dom/client'
import {Workbench} from '../workbench/Workbench'
import {token} from '../workbench/api'
import '../shared/theme.css'

token()   // move the fragment token into sessionStorage before anything renders
createRoot(document.getElementById('root')!).render(<Workbench/>)
