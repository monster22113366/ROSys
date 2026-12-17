import {useEffect,useRef,useState} from 'react'
import {api} from './api'
import {Err,err,namePath,post,useGet} from './data'
import {fileSize} from '../shared/units'

const buildFields={directory:'构建目录',target:'构建目标',configuration:'构建配置',preset:'CMake Preset',toolchain:'工具链文件',integration:'集成文件'}
type BuildField=keyof typeof buildFields
type BuildConfig=Partial<Record<BuildField,string|null>>
export interface Project {path:string;sha256:string;root:string;notes:string[];checks:{key:string;path:string;status:string;expected:string}[];data:{
  name:string;root:string;chip:string|null;firmware:Record<string,string|null>;telemetry:{tools:string|null;schema:string|null;transport:string};build:{command:string[]}&BuildConfig;
  motion:{robot:string|null;alternate?:string|null};profiler:{zones:string|null};demo?:{experiments:string[]}
}}
export interface Registry {scope:string|null;active:string;projects:{id:string;name:string;root?:string;path?:string;error?:string}[]}
interface Plan {id:string;model:string;root:string;target:string|null;integration:string|null;files:{path:string;before:string|null;after:string|null;operation:"add"|"update"|"remove"|"keep";change:boolean;diff:string;rollback:string}[];
  conflicts:string[];installed:boolean;note:string;installed_modules:string[];versions:Record<string,string>;installed_versions:Record<string,string>;preserved_configs:string[]}
interface Scan {elf:string[];map:string[];ld:string[];compile_commands:string[];cmake:string[];ioc:string[];telemetry:string|null;
  observations:string[];targets:string[];chips:string[];modules:string[];diagnostics:string[];presets:string[];
  dirs:{path:string;generator:string|null;configuration:string|null;toolchain:string|null}[];
  chip_details:{value:string;source:string;field:string}[];
  selected?:{name:string;status:string;integration?:string}|null;
  target_details:{name:string;type:string;source:string;status:string;firmware:boolean;build_dir?:string;configuration?:string;integration?:string;definition?:{file:string;line:number};artifacts?:string[]}[]}
interface Folder {path:string;parent:string|null;home:string;entries:{path:string;name:string}[]}
interface Build {ok:boolean;elf?:string;map?:string;resources?:Record<string,number>;delta?:Record<string,number>;symbols?:Record<string,boolean>;logs:unknown}
const configKeys=['elf','map','ld','compile_commands'] as const

export function ProjectManagement({project,registry,changed,activate}:{
  project:Project;registry?:Registry;changed:()=>void;activate:(id:string)=>Promise<void>
}){
  const scan=useGet<Scan>('/project/scan?profile='+namePath(project.sha256))
  const [key,setKey]=useState(''),[label,setLabel]=useState(''),[error,fail]=useState(''),[info,setInfo]=useState('')
  const [directory,setDirectory]=useState(''),[candidate,setCandidate]=useState<string>(),[browse,setBrowse]=useState<string|null>(null)
  const folder=useGet<Folder>(browse==null?null:'/project/directories'+(browse?'?path='+namePath(browse):''))
  const inspected=useGet<Scan>(candidate?'/project/scan-directory?path='+namePath(candidate):null)
  const [edit,setEdit]=useState(false),[preview,setPreview]=useState<Plan>(),[confirm,setConfirm]=useState<string>(),[busy,wait]=useState(false)
  const [result,setResult]=useState<{ok?:boolean;changed?:boolean;builds?:Record<string,Build>}>()
  const [modules,chooseModule]=useState(['o01','o04'])
  const [firmware,setFirmware]=useState(project.data.firmware),[chip,setChip]=useState(project.data.chip??'')
  const [tools,setTools]=useState(project.data.telemetry.tools??''),[schema,setSchema]=useState(project.data.telemetry.schema??'')
  const [robot,setRobot]=useState(project.data.motion.robot??'')
  const [build,setBuild]=useState<BuildConfig>(project.data.build)
  const [deploymentError,setDeploymentError]=useState(''),[deploymentMessage,setDeploymentMessage]=useState('')
  const deploymentFeedback=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    if(deploymentError)deploymentFeedback.current?.scrollIntoView({block:'nearest'})
  },[deploymentError])
  const [configProof,setConfigProof]=useState<{directory:string;ok:boolean;log:{output:string};scan?:Scan}>()
  const [configureConfirm,askConfigure]=useState(false)
  const entry=registry?.projects.find(p=>p.path===project.path)
  useEffect(()=>{setPreview(undefined);setResult(undefined);setConfirm(undefined);setDeploymentError('');setDeploymentMessage('');setBuild(project.data.build)},[project.sha256])
  async function save(operation:string){
    wait(true);fail('')
    try{
      if(operation==='external'){
        const {id}=await api<{id:string}>('/project/register',post({path:directory,label:label||null}))
        await activate(id);changed();return
      }
      const id=operation==='edit'?entry?.id:key
      if(!id)throw new Error('请输入项目目录名')
      const settings=operation==='edit'?{name:label||project.data.name,firmware,chip:chip||null,build:{...project.data.build,...build},
        telemetry:{...project.data.telemetry,tools:tools||null,schema:schema||null},motion:{...project.data.motion,robot:robot||null}}:
        label?{name:label}:{}
      await api('/projects/'+namePath(id),post({operation,settings}))
      setInfo('工程配置已保存');setEdit(false);changed()
      if(operation!=='edit')await activate(id)
    }catch(x){fail(err(x))}
    finally{wait(false)}
  }
  async function getPlan(){
    wait(true);setDeploymentError('');setDeploymentMessage('')
    try{
      const plan=await api<Plan>('/deployment/preview?modules='+namePath(modules.join(',')))
      setPreview(plan)
      if(plan.conflicts.length)setDeploymentError(plan.conflicts.join(' · '))
      else setDeploymentMessage('只读预览已生成 · '+plan.target)
    }
    catch(x){setPreview(undefined);setDeploymentError(err(x))}
    finally{wait(false)}
  }
  async function action(action:string){
    setConfirm(undefined);wait(true);setDeploymentError('');setDeploymentMessage('')
    try{
      const value=await api<typeof result>('/deployment/'+action,post({plan_id:preview?.id,modules,confirmed:true}))
      scan.reload();await getPlan()
      setResult(value);setDeploymentMessage(action==='verify'?(value?.ok?'ARM 生成与完整链接完成':'构建失败，展开日志查看'):'部署记录已更新')
    }catch(x){setDeploymentError(err(x));setDeploymentMessage('');if(action==='apply')setPreview(undefined)}
    finally{wait(false)}
  }
  async function discover(){
    askConfigure(false);wait(true);fail('')
    try{const proof=await api<NonNullable<typeof configProof>>('/project/configure',post({confirmed:true}));setConfigProof(proof)}
    catch(x){fail(err(x))}
    finally{wait(false)}
  }
  function selectDirectory(value:string){
    setDirectory(value);setCandidate(value);setBrowse(null)
  }
  return <><Err error={error||scan.error}/>{info&&<p className="banner" role="status">{info}</p>}
    <section><h2>已注册工程</h2><button onClick={()=>api('/open-directory',post()).catch(x=>fail(err(x)))}>打开工程目录</button>
      <div className="scroll"><table><thead><tr><th>工程</th><th>目录</th><th>操作</th></tr></thead><tbody>
        {registry?.projects.map(x=><tr key={x.id}><td>{x.name}</td><td>{x.root??x.error}</td><td>
          <button disabled={!!x.error||x.path===project.path} onClick={()=>activate(x.id).catch(e=>fail(err(e)))}>切换</button>{' '}
          <button disabled={x.path===project.path||!!x.error} onClick={()=>{
            if(window.confirm('仅移除项目注册记录，确认继续？'))api('/projects/'+namePath(x.id),{method:'DELETE'}).then(changed,e=>fail(err(e)))
          }}>移除记录</button></td></tr>)}</tbody></table></div>
    </section>
    {registry?.scope&&<section><h2>注册项目目录</h2>
      <div className="toolbar">
        <label>本地工程绝对路径<input value={directory} onChange={e=>{setDirectory(e.target.value);setCandidate(undefined)}} placeholder="/home/… 或 ~/…"/></label>
        <button onClick={()=>setBrowse(directory||'')}>浏览本地目录</button>
        <button disabled={!directory} onClick={()=>{setCandidate(directory);inspected.reload()}}>预扫描目录</button>
        <label>工程显示名称<input value={label} onChange={e=>setLabel(e.target.value)}/></label>
        <button disabled={busy||!inspected.value||candidate!==directory} onClick={()=>save('external')}>注册外部工程</button>
      </div>
      {browse!==null&&<div className="confirm" role="dialog" aria-label="本地目录选择">
        <h3>{folder.value?.path??'打开目录…'}</h3><Err error={folder.error}/>
        <div className="toolbar"><button onClick={()=>setBrowse(folder.value?.home??'~')}>主目录</button>
          <button disabled={!folder.value?.parent} onClick={()=>setBrowse(folder.value!.parent)}>上一级</button>
          <button disabled={!folder.value} onClick={()=>selectDirectory(folder.value!.path)}>选择此目录</button>
          <button onClick={()=>setBrowse(null)}>取消浏览</button></div>
        <ul className="directory-list">{folder.value?.entries.map(dir=><li key={dir.path}>
          <button onClick={()=>setBrowse(dir.path)}>{dir.name}</button></li>)}</ul>
      </div>}
      <Err error={inspected.error}/>{inspected.value&&<ScanTable scan={inspected.value}/>}
      <details><summary>隔离 CMake 夹具与现有 Profile</summary><div className="toolbar">
        <label>注册目录中的项目名<input value={key} onChange={e=>setKey(e.target.value)}/></label>
        <button disabled={busy||!key} onClick={()=>save('create')}>新建接入配置</button>
        <button disabled={busy||!key} onClick={()=>save('import')}>导入已有 Profile</button>
        <button disabled={busy||!key} onClick={()=>save('fixture')}>创建隔离 CMake 测试工程</button>
      </div></details>
    </section>}
    <section><h2>当前工程 · {project.data.name}</h2><p>{project.root}</p>
      <div className="toolbar"><button onClick={scan.reload}>重新扫描当前工程</button><button onClick={()=>setEdit(v=>!v)}>编辑当前配置</button></div>
      {scan.value&&<ScanTable scan={scan.value}/>}
      <section aria-label="CMake 构建配置"><h3>CMake 构建配置</h3>
        <p>{scan.value?.selected?'当前目标 '+scan.value.selected.name+' · '+scan.value.selected.status:'当前工程还未确定固件目标'}</p>
        <div className="edit-profile-grid">
        {(Object.keys(buildFields) as BuildField[]).map(field=><label key={field}>{buildFields[field]}<input value={build[field]??''}
          list={field==='target'?'build-targets':field==='directory'?'build-dirs':field==='preset'?'build-presets':undefined}
          onChange={e=>setBuild(v=>({...v,[field]:e.target.value||null}))}/></label>)}
        <datalist id="build-targets">{(configProof?.scan??scan.value)?.targets.map(v=><option key={v} value={v}/>)}</datalist>
        <datalist id="build-dirs">{scan.value?.dirs.map(v=><option key={v.path} value={v.path}/>)}</datalist>
        <datalist id="build-presets">{scan.value?.presets.map(v=><option key={v} value={v}/>)}</datalist>
        </div>
        <div className="toolbar"><button disabled={!entry||busy} onClick={()=>save('edit')}>保存构建配置</button>
          <button disabled={busy} onClick={()=>askConfigure(true)}>运行独立 CMake 识别</button></div>
        {configureConfirm&&<div className="confirm"><p>使用已保存的 Preset 和工具链运行工程配置。输出位于 ROSys 管理目录，工程脚本仍以本机用户身份执行。</p>
          <button onClick={discover}>确认运行 CMake 配置</button> <button onClick={()=>askConfigure(false)}>取消</button></div>}
        {configProof&&<details open><summary>{configProof.ok?'独立配置完成':'CMake 配置失败'}</summary>
          {configProof.ok&&<button onClick={()=>setBuild(v=>({...v,directory:configProof.directory}))}>采用这个构建目录</button>}
          {configProof.scan&&<ScanTable scan={configProof.scan}/>}<pre>{configProof.log.output}</pre></details>}
      </section>
      <details><summary>路径与类型</summary><div className="scroll"><table><thead><tr><th>配置项</th><th>路径</th><th>类型</th><th>状态</th></tr></thead>
        <tbody>{project.checks.map(c=><tr key={c.key}><td>{c.key}</td><td>{c.path}</td><td>{c.expected}</td><td>{c.status}</td></tr>)}</tbody></table></div></details>
      {edit&&<><div className="edit-profile-grid">
        {configKeys.map(k=><label key={k}>{k}<input list={'candidates-'+k} value={firmware[k]??''} onChange={e=>setFirmware(v=>({...v,[k]:e.target.value||null}))}/>
          <datalist id={'candidates-'+k}>{scan.value?.[k]?.map(path=><option key={path} value={path}/>)}</datalist></label>)}
        <label>芯片描述 JSON<input value={chip} onChange={e=>setChip(e.target.value)}/></label>
        <label>遥测工具目录<input value={tools} onChange={e=>setTools(e.target.value)}/></label>
        <label>V1 Schema<input value={schema} onChange={e=>setSchema(e.target.value)}/></label>
        <label>空间模型 JSON<input value={robot} onChange={e=>setRobot(e.target.value)}/></label>
      </div><button onClick={()=>save('edit')} disabled={busy}>保存工程配置</button></>}
    </section>
    <section aria-label="部署操作区"><h2>观测模块与部署</h2>
      <div className="scroll"><table><thead><tr><th>模块</th><th>当前状态</th><th>部署选择</th></tr></thead><tbody>
        {(['o01','o04'] as const).map(k=><tr key={k}><td>{k.toUpperCase()}</td>
          <td>{(preview?.installed_modules??scan.value?.modules??[]).includes(k)?'已部署':
            k==='o01'&&scan.value?.telemetry?'现有遥测工具':k==='o04'?'编译链接探针可选':'未部署'}</td>
          <td><label><input type="checkbox" checked={modules.includes(k)} onChange={e=>{
            chooseModule(v=>e.target.checked?[...v,k]:v.filter(x=>x!==k));setPreview(undefined);setConfirm(undefined);setDeploymentError('');setDeploymentMessage('')
          }}/>{k==='o04'?'编译链接探针':'V1 生成与编译接入'}</label></td></tr>)}
        <tr><td>O02</td><td>{project.data.firmware.elf&&project.data.firmware.map?'已配置构建产物':'等待 ELF/MAP'}</td><td>构建产物分析</td></tr>
        <tr><td>O03</td><td>{project.data.motion.robot||project.data.motion.alternate?'已配置模型':'使用内置模型适配'}</td><td>配置模型和数据映射</td></tr>
      </tbody></table></div>
      <div className="toolbar"><button onClick={getPlan} disabled={busy||!modules.length}>扫描并预览部署</button>
        {preview&&!preview.conflicts.length&&<button disabled={busy} onClick={()=>setConfirm('apply')}>应用预览计划</button>}
        {preview?.installed&&<><button disabled={busy} onClick={()=>setConfirm('verify')}>验证 ARM 构建</button>
          <button disabled={busy} onClick={()=>setConfirm('rollback')}>回滚部署</button></>}</div>
      <div aria-live="polite" ref={deploymentFeedback}><Err error={deploymentError}/>{busy&&<p role="status">正在处理工程请求…</p>}
      {deploymentMessage&&<p role="status">{deploymentMessage}</p>}</div>
      {confirm&&<div className="confirm" role="dialog" aria-label="确认工程接入"><p>{({apply:'将写入预览中列出的文件',verify:'在当前隔离工程运行 ARM 构建',rollback:'将恢复部署前的 CMake 并移除归属文件'} as Record<string,string>)[confirm]}</p>
        <button onClick={()=>action(confirm)}>确认执行</button> <button onClick={()=>setConfirm(undefined)}>取消</button></div>}
      {preview&&<><p>{preview.target??'未指定目标'} · {preview.integration??'未指定集成文件'} · {Object.entries(preview.versions).map(([k,v])=>k.toUpperCase()+' '+(preview.installed_versions[k]?preview.installed_versions[k]+' → ':'')+v).join(' · ')}</p>
        <p>{preview.note}</p>{preview.preserved_configs.length>0&&<p>保留工程已修改配置 {preview.preserved_configs.join(' · ')}</p>}
        <p>{(['add','update','remove','keep'] as const).map((op,i)=>['新增','更新','移除','保留'][i]+' '+preview.files.filter(f=>f.operation===op).length).join(' · ')}</p>
        {['工程 CMake','公共集成','O01','O04'].map((title,i)=><details key={title} open={i===0}><summary>{title}</summary>
          {preview.files.filter(f=>i===0?f.path===preview.integration:i===1?/\/(observe|installed)\.cmake$/.test(f.path):i===2?f.path.includes('/telemetry/'):!f.path.includes('/telemetry/')&&!/\/(observe|installed)\.cmake$/.test(f.path)&&f.path!==preview.integration).map(f=>
            <details key={f.path}><summary>{{add:'新增',update:'更新',remove:'移除',keep:'保留'}[f.operation]} · {f.path}</summary>
              <p>{f.operation==='remove'?'更新时移除已核对的历史归属文件':f.rollback==='restore'?'完整回滚恢复原文件':'完整回滚移除归属文件'}</p><pre>{f.diff||'当前文件与计划一致'}</pre></details>)}</details>)}</>}
      {result?.builds&&<><h3>ARM 构建结果 · EM_ARM</h3><div className="scroll"><table><thead><tr><th>组合</th><th>状态</th><th>ELF / MAP</th><th>资源 (text / data / bss)</th><th>相对关闭增量</th><th>符号</th></tr></thead>
        <tbody>{Object.entries(result.builds).map(([name,b])=><tr key={name}><td>{name}</td><td>{b.ok?'通过':'失败'}</td>
          <td className="paths">{b.elf??'—'}<br/>{b.map??'—'}</td>
          <td>{b.resources?Object.values(b.resources).map(fileSize).join(' / '):'—'}</td>
          <td>{b.delta?Object.values(b.delta).map(fileSize).join(' / '):'—'}</td>
          <td>{Object.entries(b.symbols??{}).map(([key,present])=><div key={key}>{key} {present?'存在':'无'}</div>)}</td></tr>)}</tbody></table></div>
        <details><summary>构建命令、输出与错误</summary><pre>{JSON.stringify(result,null,2)}</pre></details></>}
    </section>
  </>
}
function ScanTable({scan}:{scan:Scan}){
  const values:[string,string[]][]=[['构建系统',scan.cmake],['构建目标',scan.targets],['芯片声明',scan.chip_details.map(c=>c.value+' · '+c.source+' '+c.field)],['链接脚本',scan.ld],
    ['ELF',scan.elf],['MAP',scan.map],['编译数据库',scan.compile_commands],['CubeMX 配置',scan.ioc],
    ['已有遥测工具',scan.telemetry?[scan.telemetry]:[]],['实验目录',scan.observations],['本地部署记录',scan.modules]]
  return <><div className="scroll"><table><thead><tr><th>扫描分类</th><th>识别结果</th></tr></thead><tbody>
    {values.map(([label,rows])=><tr key={label}><td>{label}</td><td className="paths">{rows.length?rows.join(' · '):'未识别 / 未配置'}</td></tr>)}</tbody></table></div>
    {!!scan.diagnostics.length&&<p className="banner">{scan.diagnostics.join(' · ')}</p>}
    {!!scan.target_details.length&&<details><summary>构建目标、类型和来源</summary><table><thead><tr><th>目标</th><th>类型</th><th>依据</th><th>定义</th><th>配置和产物</th></tr></thead><tbody>
      {scan.target_details.map((t,i)=><tr key={t.name+i}><td>{t.name}</td><td>{t.type}</td><td>{t.source} · {t.status}</td>
        <td>{t.definition? t.definition.file+' '+t.definition.line:'待确认'}</td><td>{[t.configuration,...t.artifacts??[]].filter(Boolean).join(' · ')}</td></tr>)}</tbody></table></details>}
    <details><summary>完整扫描数据</summary><pre>{JSON.stringify(scan,null,2)}</pre></details></>
}
