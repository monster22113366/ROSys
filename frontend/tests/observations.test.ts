import test from 'node:test'
import assert from 'node:assert/strict'
import {aggregateCpu} from '../src/profiler/cpu.ts'
import {envelope,groupCurves,seriesDomain,type Point} from '../src/shared/series.ts'
import type {Interval} from '../src/profiler/types.ts'

test('aggregation retains busy slices and unknown in every affected pixel',()=>{
  const row=(start_us:number,end_us:number,kind:Interval['kind']):Interval=>({start_us,end_us,kind,name:kind,context:kind})
  const data=[row(0,19,'idle'),row(19,22,'isr'),row(22,55,'idle'),row(55,56,'unknown'),row(56,100,'idle')]
  const bins=aggregateCpu(data,0,100,5)
  assert.deepEqual(bins.map(x=>x.busy),[1,2,0,0,0])
  assert.deepEqual(bins.map(x=>x.unknown),[0,0,1,0,0])
  assert.equal(bins.reduce((n,x)=>n+x.idle,0),96)
})
test('curve resolution retains extrema, gaps and endpoints without altering source',()=>{
  const points:Point[]=Array.from({length:3000},(_,n)=>[5000+n,n===188?1000:n===191?-1001:n===187?null:0])
  const drawn=envelope(points,90)
  assert(drawn.length<=90)
  for(const n of [0,187,188,191,2999])assert(drawn.includes(points[n]))
  assert.equal(points.length,3000)
})
test('grouping uses both structure and unit',()=>{
  const curves=[
    {name:'a/one',group:'a',unit:'rad',data:[[15,1],[20,2]] as Point[]},
    {name:'a/two',group:'a',unit:'rad',data:[[13,1]] as Point[]},
    {name:'a/three',group:'a',unit:'m',data:[[80,1]] as Point[]},
    {name:'b/one',group:'b',unit:'rad',data:[[100,1]] as Point[]}]
  assert.deepEqual(groupCurves(curves,false).map(([key,v])=>[key,v.length]),[['a · rad',2],['a · m',1],['b · rad',1]])
  assert.equal(groupCurves(curves,true).length,1)
  assert.deepEqual(seriesDomain(curves),[13,100])
})
