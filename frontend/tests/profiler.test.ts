import {test} from 'node:test'
import assert from 'node:assert/strict'
import {histogram} from '../src/profiler/histogram.ts'

test('histograms are bounded for large and empty reports',()=>{
  const large=Array.from({length:220_000},(_,i)=>i%300-150)
  const result=histogram(large)
  assert.equal(result.edges[0],-150)
  assert.equal(result.edges.at(-1),149)
  assert.equal(result.counts.reduce((sum,n)=>sum+n,0),220_000)
  assert.deepEqual(histogram([]),{edges:[],counts:[]})
})
