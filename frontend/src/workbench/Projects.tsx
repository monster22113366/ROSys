import {useEffect,useState} from 'react'
import {api} from './api'
import {Err,err,namePath,post,useGet} from './data'
import {fileSize} from '../shared/units'

export interface Project {path:string;sha256:string;root:string;notes:string[];checks:{key:string;path:string;status:string;expected:string}[];data:{
  name:string;root:string;chip:string|null;firmware:Record<string,string|null>;telemetry:{tools:string|null;schema:string|null;transport:string};build:{command:string[]};
  motion:{robot:string|null;alternate?:string|null};profiler:{zones:string|null};demo?:{experiments:string[]}
}}
export interface Registry {scope:string|null;active:string;projects:{id:string;name:string;root?:string;path?:string;error?:string}[]}
interface Plan {id:string;model:string;root:string;files:{path:string;before:string|null;after:string;change:boolean;diff:string;rollback:string}[];
  conflicts:string[];diff:string;installed:boolean;note:string;installed_modules:string[]}
interface Scan {elf:string[];map:string[];ld:string[];compile_commands:string[];cmake:string[];ioc:string[];telemetry:string|null;
  observations:string[];targets:string[];chips:string[];modules:string[]}
interface Folder {path:string;parent:string|null;home:string;entries:{path:string;name:string}[]}
interface Build {ok:boolean;elf?:string;map?:string;resources?:Record<string,number>;delta?:Record<string,number>;symbols?:Record<string,boolean>;logs:unknown}
const configKeys=['elf','map','ld','compile_commands'] as const

export function ProjectManagement({project,registry,changed,activate}:{
  project:Project;registry?:Registry;changed:()=>void;activate:(id:string)=>Promise<void>
}){
  const scan=useGet<Scan>('/project/scan')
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
  const entry=registry?.projects.find(p=>p.path===project.path)
  useEffect(()=>{setPreview(undefined);setResult(undefined);setConfirm(undefined);setInfo('');fail('')},[project.sha256])
  async function save(operation:string){
    wait(true);fail('')
    try{
      if(operation==='external'){
        const {id}=await api<{id:string}>('/project/register',post({path:directory,label:label||null}))
        await activate(id);changed();return
      }
      const id=operation==='edit'?entry?.id:key
      if(!id)throw new Error('请输入项目目录名')
      const settings=operation==='edit'?{name:label||project.data.name,firmware,chip:chip||null,
        telemetry:{...project.data.telemetry,tools:tools||null,schema:schema||null},motion:{...project.data.motion,robot:robot||null}}:
        label?{name:label}:{}
      await api('/projects/'+namePath(id),post({operation,settings}))
      setInfo('工程配置已保存');setEdit(false);changed()
      if(operation!=='edit')await activate(id)
    }catch(x){fail(err(x))}
    finally{wait(false)}
  }
  async function getPlan(){
    wait(true)
    try{setPreview(await api<Plan>('/deployment/preview?modules='+namePath(modules.join(','))));fail('')}
    catch(x){setPreview(undefined);fail(err(x))}
    finally{wait(false)}
  }
  async function action(action:string){
    setConfirm(undefined);wait(true);fail('')
    try{
      const value=await api<typeof result>('/deployment/'+action,post({plan_id:preview?.id,modules,confirmed:true}))
      setResult(value);setInfo(action==='verify'?(value?.ok?'ARM 生成与完整链接完成':'构建失败，展开日志查看'):'部署记录已更新')
      scan.reload();await getPlan()
    }catch(x){fail(err(x))}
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
    <section><h2>观测模块与部署</h2>
      <div className="scroll"><table><thead><tr><th>模块</th><th>当前状态</th><th>部署选择</th></tr></thead><tbody>
        {(['o01','o04'] as const).map(k=><tr key={k}><td>{k.toUpperCase()}</td>
          <td>{(preview?.installed_modules??scan.value?.modules??[]).includes(k)?'已部署':
            k==='o01'&&scan.value?.telemetry?'现有遥测工具':k==='o04'?'编译链接探针可选':'未部署'}</td>
          <td><label><input type="checkbox" checked={modules.includes(k)} onChange={e=>{
            chooseModule(v=>e.target.checked?[...v,k]:v.filter(x=>x!==k));setPreview(undefined);setConfirm(undefined)
          }}/>{k==='o04'?'编译链接探针':'V1 生成与编译接入'}</label></td></tr>)}
        <tr><td>O02</td><td>{project.data.firmware.elf&&project.data.firmware.map?'已配置构建产物':'等待 ELF/MAP'}</td><td>构建产物分析</td></tr>
        <tr><td>O03</td><td>{project.data.motion.robot||project.data.motion.alternate?'已配置模型':'使用内置模型适配'}</td><td>配置模型和数据映射</td></tr>
      </tbody></table></div>
      <div className="toolbar"><button onClick={getPlan} disabled={busy||!modules.length}>扫描并预览部署</button>
        {preview&&!preview.conflicts.length&&<button disabled={busy} onClick={()=>setConfirm('apply')}>应用预览计划</button>}
        {preview?.installed&&<><button disabled={busy} onClick={()=>setConfirm('verify')}>验证 ARM 构建</button>
          <button disabled={busy} onClick={()=>setConfirm('rollback')}>回滚部署</button></>}</div>
      {confirm&&<div className="confirm" role="dialog" aria-label="确认工程接入"><p>{({apply:'将写入预览中列出的文件',verify:'在当前隔离工程运行 ARM 构建',rollback:'将恢复部署前的 CMake 并移除归属文件'} as Record<string,string>)[confirm]}</p>
        <button onClick={()=>action(confirm)}>确认执行</button> <button onClick={()=>setConfirm(undefined)}>取消</button></div>}
      {preview&&<><p>{preview.model} · {preview.note}</p>{preview.conflicts.map(x=><p key={x} className="bad">{x}</p>)}
        <p>新增 {preview.files.filter(f=>!f.before).length} · 修改 {preview.files.filter(f=>f.before&&f.change).length} · 同版本 {preview.files.filter(f=>!f.change).length}</p>
        {['工程 CMake','公共集成','O01','O04'].map((title,i)=><details key={title} open={i===0}><summary>{title}</summary>
          {preview.files.filter(f=>i===0?f.path==='CMakeLists.txt':i===1?f.path.endsWith('observe.cmake'):i===2?f.path.includes('/telemetry/'):!f.path.includes('/telemetry/')&&!f.path.endsWith('observe.cmake')&&f.path!=='CMakeLists.txt').map(f=>
            <details key={f.path}><summary>{!f.before?'新增':f.change?'修改':'同版本'} · {f.path}</summary>
              <p>回滚 {f.rollback==='restore'?'恢复原文件':'移除归属文件'}</p><pre>{f.diff||'当前文件与计划一致'}</pre></details>)}</details>)}</>}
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
  const values:[string,string[]][]=[['构建系统',scan.cmake],['构建目标',scan.targets],['目标芯片',scan.chips],['链接脚本',scan.ld],
    ['ELF',scan.elf],['MAP',scan.map],['编译数据库',scan.compile_commands],['CubeMX 配置',scan.ioc],
    ['已有遥测工具',scan.telemetry?[scan.telemetry]:[]],['实验目录',scan.observations],['本地部署记录',scan.modules]]
  return <><div className="scroll"><table><thead><tr><th>扫描分类</th><th>识别结果</th></tr></thead><tbody>
    {values.map(([label,rows])=><tr key={label}><td>{label}</td><td className="paths">{rows.length?rows.join(' · '):'未识别 / 未配置'}</td></tr>)}</tbody></table></div>
    <details><summary>完整扫描数据</summary><pre>{JSON.stringify(scan,null,2)}</pre></details></>
}
