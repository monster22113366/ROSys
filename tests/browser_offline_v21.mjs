import assert from 'node:assert/strict'
import {stat,writeFile} from 'node:fs/promises'
import {join,resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {withChrome} from './cdp.mjs'

const root=resolve(process.argv[2]),other=resolve(process.argv[3]),shot=process.argv[4]
const files=['Fault-telemetry/report.html','Normal-memory/report.html','Fault-analysis/report.html']
const url=name=>pathToFileURL(join(root,name)).href
await withChrome(async page=>{
  const now=performance.now()
  const canvas=()=>page.until(()=>page.evaluate('!!document.querySelector(".observation-chart canvas")'),'离线图表')
  await page.open(url(files[0]))
  await page.text('归档信号');await canvas()
  const count=await page.evaluate(`Number(document.querySelector('.telemetry-report section h2').textContent.split('·').at(-1))`)
  assert(count>25)
  await page.setValue('input[aria-label="搜索归档信号"]','ctrl/exec_max_us')
  await page.evaluate(`document.querySelector('.signal-tree input[type=checkbox]').click()`)
  await page.until(()=>page.evaluate(`[...document.querySelectorAll('tbody tr td')].some(e=>e.textContent.includes('ctrl/exec_max_us'))`),'动态选择非默认列')
  const axis=await page.evaluate(`(()=>{const el=document.querySelector('.observation-chart');el.scrollIntoView({block:'center'});const a=el.getBoundingClientRect();return [Math.round(a.x+a.width/2),Math.round(a.y+a.height/2)]})()`)
  await page.call('Input.dispatchMouseEvent',{type:'mouseWheel',x:axis[0],y:axis[1],deltaY:-110,deltaX:0})
  await page.until(()=>page.evaluate(`document.querySelector('.observation-chart').dataset.window!=='all'`),'离线缩放')
  await page.click('恢复全局范围')
  assert.equal(await page.evaluate(`document.querySelector('.observation-chart').dataset.window`),'all')
  if(shot)await writeFile(shot,Buffer.from((await page.call('Page.captureScreenshot',{format:'png'})).data,'base64'))
  console.log('O01 offline signals',count, 'render and interact ms',Math.round(performance.now()-now))
  await page.open(url(files[1]))
  await page.text('静态占用率');await page.click('地址布局');await page.text('全局地址空间')
  const region=await page.evaluate(`[...document.querySelectorAll('.memory-region-label')].find(el=>el.innerText.includes('FLASH')).innerText`)
  assert(region.includes('容量依据'))
  await page.click('Treemap');await page.until(()=>page.evaluate('!!document.querySelector(".chart canvas")'),'离线 Treemap')
  await page.open(url(files[2]))
  await page.text('覆盖不完整');await canvas()
  await page.click('执行追踪');await page.click('定位未知')
  await page.until(()=>page.evaluate(`document.querySelector('.cpu-track')?.dataset.mode==='exact'`),'定位精确未知区间')
  await page.click('性能对比');await page.upload('input[type=file]',other)
  await page.text('CPU 占用上界');await page.text('Stress')
  for(const [file,title] of [['Normal-telemetry.html','归档信号'],['Normal-analysis.html','CPU 总占用']]){
    const started=performance.now()
    await page.open(url(file));await page.text(title);await canvas()
    console.log(file,(await stat(join(root,file))).size,'bytes, initial render ms',Math.round(performance.now()-started))
  }
  await page.click('执行追踪');await page.text('宏观比例');await page.click('查看 4 ms')
  await page.until(()=>page.evaluate(`document.querySelector('.cpu-track')?.dataset.mode==='exact'`),'60 s 完整报告精确放大')
  assert.deepEqual(page.exceptions,[])
  assert.deepEqual(page.logs.filter(t=>/Content Security Policy|Refused/i.test(t)),[])
  assert.deepEqual(page.requests.filter(path=>/^https?:/.test(path)),[])
  for(const file of files)console.log(file,(await stat(join(root,file))).size,'bytes')
},{timeoutMs:95000})
