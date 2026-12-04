// Pure playback logic shared by the viewer and node:test. One authoritative clock (µs, MCU time).
export function frameAt(times:number[],t:number):number{
  // Largest index with times[i] <= t (zero-order hold), -1 before the first frame.
  let lo=0,hi=times.length-1,ans=-1
  while(lo<=hi){const mid=(lo+hi)>>1;if(times[mid]<=t){ans=mid;lo=mid+1}else hi=mid-1}
  return ans
}
export interface Clock {t:number; playing:boolean; speed:number; start:number; end:number}
/** Advance by wall-clock milliseconds; stops at the end. Deterministic: same inputs → same output. */
export function advance(c:Clock,wallMs:number):Clock{
  if(!c.playing)return c
  const t=Math.min(c.end,c.t+wallMs*1000*c.speed)
  return {...c,t,playing:t<c.end}
}
export function seek(c:Clock,t:number):Clock{return {...c,t:Math.max(c.start,Math.min(c.end,t))}}
export function step(c:Clock,times:number[],dir:1|-1):Clock{
  const i=frameAt(times,c.t)
  const j=Math.max(0,Math.min(times.length-1,(i<0?0:i)+dir))
  return {...c,playing:false,t:times[j]}
}
/** Value of a group signal at t with zero-order hold; null when no sample yet or the sample is null. */
export function holdValue(times:(number|null)[],values:(number|null)[],t:number):{value:number|null; age:number|null}{
  let best=-1
  for(let i=0;i<times.length;i++){const ti=times[i];if(ti!==null&&ti<=t&&(best<0||ti>=times[best]!))best=i}
  return best<0?{value:null,age:null}:{value:values[best],age:t-times[best]!}
}
export const SPEEDS=[0.1,0.25,0.5,1,2,4] as const
