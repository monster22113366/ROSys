import {test} from 'node:test'
import assert from 'node:assert/strict'
import {advance,frameAt,holdValue,seek,step,type Clock} from '../src/motion/timeline.ts'

test('frameAt is zero-order hold',()=>{
  const t=[10,20,30]
  assert.equal(frameAt(t,5),-1);assert.equal(frameAt(t,10),0);assert.equal(frameAt(t,29.9),1);assert.equal(frameAt(t,99),2)
})
test('clock advance/seek/step deterministic and bounded',()=>{
  const c:Clock={t:0,playing:true,speed:2,start:0,end:1e6}
  assert.equal(advance(c,100).t,200000)
  assert.deepEqual(advance(c,100),advance(c,100))
  const end=advance(c,10000);assert.equal(end.t,1e6);assert.equal(end.playing,false)
  assert.equal(advance({...c,playing:false},100).t,0)
  assert.equal(seek(c,-5).t,0);assert.equal(seek(c,5e6).t,1e6)
  const times=[0,100,200];assert.equal(step({...c,t:100},times,1).t,200);assert.equal(step({...c,t:0},times,-1).t,0)
})
test('holdValue never extrapolates backwards and skips null times',()=>{
  assert.deepEqual(holdValue([10,null,30],[1,2,3],5),{value:null,age:null})
  assert.deepEqual(holdValue([10,null,30],[1,2,3],25),{value:1,age:15})
})
