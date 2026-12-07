// Authenticated client for rosys/workbench/server.py. The token arrives in the URL fragment
// (never sent to the server in a URL) and is kept only in sessionStorage.
const KEY='rosys.token'
export function token():string{
  const m=/token=([^&]+)/.exec(location.hash)
  if(m){sessionStorage.setItem(KEY,decodeURIComponent(m[1]));history.replaceState(null,'',location.pathname)}
  return sessionStorage.getItem(KEY)??''
}
export class ApiError extends Error{constructor(public status:number,message:string){super(message)}}
export async function api<T=unknown>(path:string,init:RequestInit={}):Promise<T>{
  const headers=new Headers(init.headers);headers.set('Authorization','Bearer '+token())
  const project=sessionStorage.getItem('rosys.profile');if(project)headers.set('X-ROSys-Project',project)
  if(init.body&&!(init.body instanceof FormData))headers.set('Content-Type','application/json')
  const r=await fetch('/api/v1'+path,{...init,headers})
  const text=await r.text()
  const body=text?JSON.parse(text):null
  if(!r.ok)throw new ApiError(r.status,body?.error??body?.detail??r.statusText)
  return body as T
}
export function socket(path:string){
  const url=new URL('/api/v1'+path,location.href);url.protocol=url.protocol.replace('http','ws');url.searchParams.set('token',token())
  return new WebSocket(url)
}
export interface Experiment {kind:string; name:string; label?:string; managed?:boolean; managed_bytes?:number; files:string[]; file_sizes?:Record<string,number>; bytes:number;payload_bytes?:number;metadata_bytes?:number;archive_bytes?:number|null; synthetic:boolean; metadata:Record<string,unknown>}
export interface Operation {id:string; action:string; state:string; log:{t:number;line:string}[]; error:string|null; result:Record<string,unknown>|null}
export interface Status {backend:string; hardware_allowed:boolean; busy:Record<string,string>; capture:Record<string,unknown>|null; note:string; operations:Operation[]}
