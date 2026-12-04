// Versioned layout persistence (rosys.layout/1). Invalid or foreign layouts fall back to the default.
export const LAYOUT_MODEL='rosys.layout/1'
export interface SavedLayout {model:string; layout:Record<string,unknown>|null}
export function acceptLayout(x:unknown):Record<string,unknown>|null{
  if(!x||typeof x!=='object')return null
  const v=x as SavedLayout
  if(v.model!==LAYOUT_MODEL||!v.layout||typeof v.layout!=='object')return null
  const grid=(v.layout as {grid?:unknown}).grid
  return grid&&typeof grid==='object'?v.layout:null
}
