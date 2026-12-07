import {fileSize} from '../shared/units'
import {guaranteedEnd,hex,lanes} from './model'
import type {Focus} from './Layout'
import type {Report,Space} from './types'

export function GlobalMap({r,space,focus,select}:{r:Report;space:Space;focus:Focus;select:(focus:Focus)=>void}){
  const regions=[...r.regions].sort((a,b)=>b.start-a.start)
  const address=(s:Report['sections'][number])=>space==='vma'?s.vma:s.lma
  return <section className="global-memory"><h2>全局地址空间</h2>
    <p className="legend">高地址在上 · 各区域独立比例 · 结束地址不包含在区域内 <span className="memory-key used">Section</span><span className="memory-key">已知未分配</span><span className="memory-key unknown">容量未确认</span></p>
    {regions.map((region,i)=>{
      const end=region.start+region.max,known=guaranteedEnd(region)
      const sections=region.max?lanes(r.sections.filter(s=>s.alloc&&s.size>0&&address(s)!=null&&address(s)!<end&&address(s)!+s.size>region.start),
        s=>Math.max(region.start,address(s)!),s=>Math.min(end,address(s)!+s.size)):[]
      const count=Math.max(1,...sections.map(v=>v.lane+1))
      const occupied=space==='vma'?region.runtime.union:region.image.union
      const earlier=regions[i-1]
      return <div key={region.name}>
        {earlier&&earlier.start>end&&<div className="memory-gap" title={hex(end)+' – '+hex(earlier.start)}>∕∕ 地址断口</div>}
        <div className={focus.region===region.name?'memory-region selected':'memory-region'}>
          <div className="memory-address"><span>{hex(end)}</span><span>{hex(region.start)}</span></div>
          <div className="memory-band" role="group" aria-label={region.name+' 地址空间'}>
            {known<end&&<div className="memory-capacity-unknown" style={{height:(end-known)/region.max*100+'%'}}/>}
            {sections.map(({item,lane})=>{const start=Math.max(region.start,address(item)!),stop=Math.min(end,address(item)!+item.size)
              return <button type="button" key={item.id}
              className="memory-section-band" aria-label={item.name+' '+hex(start)} title={item.name+' · '+hex(start)+' – '+hex(stop)+' · '+fileSize(stop-start)}
              style={{bottom:(start-region.start)/region.max*100+'%',height:(stop-start)/region.max*100+'%',left:lane/count*100+'%',width:100/count+'%'}}
              onClick={()=>select({region:region.name,address:start,space})}/>})}
          </div>
          <button className="memory-region-label" onClick={()=>select({region:region.name,address:region.start,space})}>
            <strong>{region.name}</strong><span>{fileSize(occupied)} / {region.capacity==null?'未知':fileSize(region.capacity)}</span>
            <small>{region.capacity_status==='unknown'?'容量依据 · 共享配置待确认':region.capacity_status==='confirmed'?'容量依据 · 已确认配置':'容量依据 · 芯片物理容量'}</small>
            <small>链接声明 {fileSize(region.declared)}{region.capacity==null?' · 保证 '+fileSize(region.min):''}</small>
          </button>
        </div>
      </div>
    })}
  </section>
}
