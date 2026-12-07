import {createContext,useCallback,useContext,useRef,useState,type Dispatch,type ReactNode,type SetStateAction} from 'react'

type Store=Map<string,unknown>
const Context=createContext<{store:Store;scope:string}|null>(null)

export function WorkspaceScope({store,id,children}:{store?:Store;id:string;children:ReactNode}){
  const parent=useContext(Context)
  const [local]=useState<Store>(()=>new Map())
  const scope=JSON.stringify([parent?.scope,id])
  return <Context.Provider value={{store:store??parent?.store??local,scope}}>{children}</Context.Provider>
}

/** Project and source-scoped working state. Browser reload discards volatile analysis state. */
export function useWorkspaceState<T>(key:string,initial:T|(()=>T)):[T,Dispatch<SetStateAction<T>>]{
  const entry=useContext(Context)
  const path=JSON.stringify([entry?.scope,key])
  const store=entry?.store
  const defaults=useRef({path,value:undefined as T|undefined,initialized:false})
  const [,refresh]=useState(0)
  if(defaults.current.path!==path||!defaults.current.initialized){
    defaults.current={path,value:typeof initial==='function'?(initial as ()=>T)():initial,initialized:true}
  }
  const fallback=defaults.current
  const value=store?.has(path)?store.get(path) as T:fallback.value as T
  const update=useCallback<Dispatch<SetStateAction<T>>>(next=>{
    const previous=store?.has(path)?store.get(path) as T:fallback.value as T
    const value=typeof next==='function'?(next as (p:T)=>T)(previous):next
    if(Object.is(previous,value))return
    if(store)store.set(path,value)
    else fallback.value=value
    refresh(revision=>revision+1)
  },[store,path,fallback])
  return [value,update]
}
