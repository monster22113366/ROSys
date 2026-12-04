import type {ReactNode} from 'react'

interface ShellProps<T extends string> {
  feature: {id:string; title:string}
  tabs: readonly T[]
  tab: T
  select: (tab:T)=>void
  project: string
  status?: ReactNode
  children: ReactNode
}

/** Single-feature page shell used by the offline reports (O02/O03/O04). */
export function Shell<T extends string>({feature,tabs,tab,select,project,status,children}:ShellProps<T>){
  return <div className="shell">
    <aside>
      <strong className="brand">ROSys</strong>
      <small>Robot Observation System</small>
      <div className="feature">{feature.id} <b>{feature.title}</b></div>
      <nav aria-label="视图">{tabs.map(item=>
        <button key={item} aria-current={item===tab?'page':undefined} onClick={()=>select(item)}>{item}</button>
      )}</nav>
    </aside>
    <main>
      <header><span>{feature.id} / {tab}</span>{status}<strong>{project}</strong></header>
      <h1>{tab}</h1>
      {children}
    </main>
  </div>
}
