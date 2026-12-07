// O04 offline trace report acceptance. Usage: node tests/browser_trace.mjs <dir/report.html> [--screenshot file]
import assert from 'node:assert/strict'
import {readFile, writeFile} from 'node:fs/promises'
import {dirname, join, resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {withChrome} from './cdp.mjs'

const html = resolve(process.argv[2])
const shot = process.argv.includes('--screenshot') ? process.argv[process.argv.indexOf('--screenshot') + 1] : null
const p = JSON.parse(await readFile(join(dirname(html), 'profile.json'), 'utf8'))
const step = s => console.log('  ✓ ' + s)
await withChrome(async page => {
  const url = pathToFileURL(html).href
  await page.open(url)
  await page.text('完整次数'); step('file:// 断网打开函数表')
  if (p.source !== 'measured') { await page.text('不是 MCU 实测'); step('非实测来源横幅可见') }
  for (const [zone, s] of Object.entries(p.stats)) await page.text(zone)
  const rows = await page.evaluate(`document.querySelectorAll('tbody tr').length`)
  assert.equal(rows, Object.keys(p.stats).length); step(`函数表 ${rows} 行与 profile.json 一致`)
  await page.click('分布'); await page.until(() => page.evaluate(`!!document.querySelector('.chart canvas')`), '分布图'); step('分布图渲染')
  await page.click('时间线'); await page.until(() => page.evaluate(`!!document.querySelector('.cpu-unknown')`), '旧流 CPU 执行状态未知'); step('时间线渲染')
  if (shot) {
    await page.call('Emulation.setDeviceMetricsOverride', {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false})
    await new Promise(r => setTimeout(r, 400))
    await writeFile(shot, Buffer.from((await page.call('Page.captureScreenshot', {format: 'png'})).data, 'base64')); step('截图 ' + shot)
  }
  await page.click('调用关系'); await page.text(p.edges[0]?.child ?? '父'); step('调用关系表')
  await page.click('说明与预算'); await page.text(`丢弃记录 ${p.dropped_total}`); step(`丢弃计数 ${p.dropped_total} 显示`)
  await page.text('未插桩中断无法扣除'); step('独占时间语义说明')
  assert.deepEqual(page.requests.filter(u => u !== url), [], '额外网络请求')
  assert.deepEqual(page.exceptions, [], '未处理异常')
  assert.deepEqual(page.logs.filter(t => /Content Security Policy|Refused/i.test(t)), [], 'CSP 违规')
  step('零额外请求、零未处理异常、零 CSP 违规')
})
console.log('通过：' + html)
