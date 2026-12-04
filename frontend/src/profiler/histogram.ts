/** Fixed-width histogram of durations (µs). Pure, tested in node. */
export function histogram(values:number[],bins=30):{edges:number[];counts:number[]}{
  if(!values.length)return {edges:[],counts:[]}
  const lo=Math.min(...values),hi=Math.max(...values),w=(hi-lo)/bins||1
  const counts=new Array(bins).fill(0)
  for(const v of values)counts[Math.min(bins-1,Math.floor((v-lo)/w))]++
  return {edges:Array.from({length:bins+1},(_,i)=>lo+i*w),counts}
}
