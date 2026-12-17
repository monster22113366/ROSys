// node --test frontend/tests  (Node 24 strips TypeScript types natively)
// Golden files are produced by the Python suite (tests/test_memory.py), so these
// assertions prove the TypeScript logic matches the Python reference.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {lookup,diffIndex,lanes,parseAddress,partitionLabel,moduleKey,tiles} from '../src/memory/model.ts'
import {validate,require as requireModel,type Contract} from '../src/shared/contract.ts'
import type {Report} from '../src/memory/types.ts'

const golden=(name:string)=>JSON.parse(readFileSync(new URL('../../tests/golden/'+name,import.meta.url),'utf8'))
const contract:Contract=JSON.parse(readFileSync(new URL('../../rosys/assets/contracts/memory.contract.json',import.meta.url),'utf8'))

test('lookup matches Python for every golden probe',()=>{
  const r:Report=golden('lookup_report.json')
  const expected:{address:number;space:'vma'|'lma';symbols:string[]}[]=golden('lookup_expected.json')
  assert.ok(expected.length>10)
  for(const c of expected){
    const got=lookup(r,c.address,c.space).symbols.map(s=>s.name).sort()
    assert.deepEqual(got,[...c.symbols].sort(),`${c.space} ${c.address}`)
  }
})

test('diff matches Python ordering, tags and deltas',()=>{
  const before:Report=golden('diff_before.json'),after:Report=golden('diff_after.json')
  const expected=golden('diff_expected.json')
  const got=diffIndex(before.comparison,after.comparison).map(c=>({kind:c.kind,name:c.name,changes:c.changes,delta:c.delta}))
  assert.equal(diffIndex(before.comparison,before.comparison).length,0)
  assert.ok(got.length>0)
  assert.deepEqual(got,expected)
})

test('contract accepts the production fixture report and rejects broken copies',()=>{
  const r=golden('fixture_memory.json')
  assert.deepEqual(validate(contract,r),[])
  const broken=structuredClone(r)
  delete broken.regions[0].capacity_status
  broken.symbols[0].size='4'
  const problems=validate(contract,broken)
  assert.ok(problems.some(p=>p.includes('capacity_status')))
  assert.ok(problems.some(p=>p.includes('symbols[0].size')))
  assert.throws(()=>requireModel(contract,{...r,model:'rosys.memory/1'}),/不兼容/)
  assert.throws(()=>requireModel(contract,null),/不兼容/)
})

test('address parsing, lanes and explicit partition labels',()=>{
  assert.equal(parseAddress('0x10'),16)
  assert.equal(parseAddress(' 42 '),42)
  for(const bad of ['','0x','1e3','-1','0x1g','12abc'])assert.ok(Number.isNaN(parseAddress(bad)),bad)
  const placed=lanes([[0,10],[5,15],[10,20],[30,31]],x=>x[0],x=>x[1])
  const laneOf=(a:number)=>placed.find(p=>p.item[0]===a)!.lane
  assert.equal(laneOf(0),0);assert.equal(laneOf(5),1);assert.equal(laneOf(10),0);assert.equal(laneOf(30),0)
  const r=golden('fixture_memory.json')
  const label=partitionLabel(r,{AXI:327680,ITCMRAM:65536})
  assert.equal(label,'AXI 320 KiB / ITCMRAM 64 KiB')     // chip order, explicit names
  assert.equal(partitionLabel(r,null),'未确认')
  assert.equal(moduleKey({kind:'input',source:null,archive:'a.a',member:'m.o',object:'a.a(m.o)'}),'["input",null,"a.a","m.o","a.a(m.o)"]')
})

test('Treemap reconciles linker bytes by region in VMA and LMA',()=>{
  const r:Report=golden('lookup_report.json')
  // The fixture places .data at VMA 0x20000000 with its LMA in FLASH.
  // Treat those four initialized bytes as linker-generated for this oracle.
  const data=r.contributions.find(p=>p.address===0x20000000)!
  Object.assign(data,{kind:'linker',object:null,source:null})
  for(const mode of ['模块目录','目标文件'] as const){
    const sum=(region='',space:'vma'|'lma'='vma')=>tiles(r,mode,region,space).reduce((n,row)=>n+row.value,0)
    assert.equal(sum(),26)
    assert.equal(sum('FLASH'),14)
    assert.equal(sum('DTCMRAM'),12)
    assert.equal(sum('FLASH','lma'),18)
    assert.equal(sum('DTCMRAM','lma'),0)
    assert.ok(tiles(r,mode,'FLASH','lma').some(row=>row.name==='链接器生成'&&row.value===4))
  }
})
