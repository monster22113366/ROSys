import type {Interval} from './types.ts'

export function firstInterval(rows:Interval[],time:number){
  let a=0,b=rows.length
  while(a<b){const i=(a+b)>>>1;if(rows[i].end_us<=time)a=i+1;else b=i}
  return a
}

/** Display buckets only. Every bucket preserves the covered proportions of the original intervals. */
export function aggregateCpu(rows:Interval[],start:number,end:number,count:number){
  let index=firstInterval(rows,start)
  const width=(end-start)/count
  return Array.from({length:count},(_,pixel)=>{
    const a=start+pixel*width,b=pixel===count-1?end:a+width
    let busy=0,idle=0,unknown=0
    for(;index<rows.length&&rows[index].start_us<b;index++){
      const row=rows[index],span=Math.max(0,Math.min(b,row.end_us)-Math.max(a,row.start_us))
      if(row.kind==='idle')idle+=span
      else if(row.kind==='unknown')unknown+=span
      else busy+=span
      if(row.end_us>b)break
    }
    unknown+=Math.max(0,b-a-busy-idle-unknown)
    return {busy,idle,unknown,start:a,end:b}
  })
}
