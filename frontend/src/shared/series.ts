export type Point=[number,number|null]
export interface Curve {name:string;unit:string;data:Point[];group?:string;style?:'solid'|'dashed';color?:string}

/** Linear-time extrema bucketing. Null runs and first/last samples stay visible. */
export function envelope(points:Point[],limit:number):Point[]{
  if(points.length<=limit)return points
  const size=Math.ceil(points.length/Math.max(1,Math.floor((limit-2)/3)))
  const output:Point[]=[points[0]]
  for(let start=1;start<points.length-1;start+=size){
    let low=-1,high=-1,gap=-1
    for(let i=start;i<Math.min(start+size,points.length-1);i++){
      const value=points[i][1]
      if(value===null){if(gap<0)gap=i;continue}
      if(low<0||value<points[low][1]!)low=i
      if(high<0||value>points[high][1]!)high=i
    }
    for(const i of [...new Set([low,high,gap])].filter(i=>i>=0).sort((a,b)=>a-b))output.push(points[i])
  }
  output.push(points.at(-1)!)
  return output
}

export function groupCurves(curves:Curve[],overlay:boolean){
  const groups=new Map<string,Curve[]>()
  for(const curve of curves){
    const key=overlay?'选定信号叠加':(curve.group??'其他')+' · '+(curve.unit||'原始值')
    const series=groups.get(key)??[]
    series.push(curve)
    groups.set(key,series)
  }
  return [...groups]
}

export function seriesDomain(series:Curve[]):[number,number]|undefined{
  let start=Infinity,end=-Infinity
  for(const row of series){
    if(!row.data.length)continue
    start=Math.min(start,row.data[0][0])
    end=Math.max(end,row.data.at(-1)![0])
  }
  if(!Number.isFinite(start)||!Number.isFinite(end))return undefined
  return [start,end>start?end:start+1]
}
