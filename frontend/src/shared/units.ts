export function quantity(value:number|null|undefined,units:readonly [number,string][],digits=2){
  if(value==null||!Number.isFinite(value))return '—'
  const [divisor,unit]=units.find(([factor])=>Math.abs(value)>=factor)??units.at(-1)!
  return (value/divisor).toLocaleString(undefined,{maximumFractionDigits:digits})+' '+unit
}
export const duration=(us:number|null|undefined)=>quantity(us,[[1e6,'s'],[1e3,'ms'],[1,'µs'],[.001,'ns']],3)
export const fileSize=(bytes:number|null|undefined)=>quantity(bytes,[[2**30,'GiB'],[2**20,'MiB'],[1024,'KiB'],[1,'B']])
export const frequency=(hz:number|null|undefined)=>quantity(hz,[[1000,'kHz'],[1,'Hz']])
export const localTime=(iso:unknown)=>{
  if(typeof iso!=='string')return '—'
  const date=new Date(iso)
  return Number.isNaN(date.valueOf())?'—':date.toLocaleString()
}
