// O03 offline report acceptance in real Chrome. Usage: node tests/browser_motion.mjs <dir/report.html>
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {dirname, join, resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {withChrome} from './cdp.mjs'

const html = resolve(process.argv[2])
const shot = process.argv.includes('--screenshot') ? process.argv[process.argv.indexOf('--screenshot') + 1] : null
const doc = JSON.parse(await readFile(join(dirname(html), 'motion.json'), 'utf8'))
const step = s => console.log('  ✓ ' + s)
await withChrome(async page => {
  const url = pathToFileURL(html).href
  await page.open(url)
  await page.text('t = 0.000 s'); step('file:// 断网打开')
  if (doc.capture.synthetic) { await page.text('合成数据'); step('合成数据横幅可见') }
  await page.text('根位置与 yaw 未测量'); step('示意根位置声明可见')
  const webgl = await page.evaluate(`!!document.querySelector('.scene canvas')`)
  const fallback = await page.evaluate(`document.body.innerText.includes('WebGL 不可用')`)
  assert(webgl || fallback, '三维视图既未渲染也未给出降级提示'); step(webgl ? 'WebGL 三维视图已渲染' : 'WebGL 不可用，已降级提示')
  assert(await page.evaluate(`!!document.querySelector('.curves canvas')`)); step('曲线已渲染')
  // Seek to a time where joint angles must be unknown (first frame) and where they are measured.
  const t0 = doc.frames.t[0]
  const idxMeasured = doc.frames.q_status.findIndex(f => f[0] === 'measured')
  const idxUnknown = doc.frames.q_status.findIndex(f => f[0] !== 'measured')
  const seekTo = t => page.setValue('input[aria-label="时间定位"]', String(t))
  if (idxUnknown >= 0) { await seekTo(doc.frames.t[idxUnknown]); await page.until(() => page.evaluate(`[...document.querySelectorAll('.motion-status td')].some(td=>td.textContent.startsWith('未知')||td.textContent==='过期'||td.textContent==='无样本')`), '未知状态显示'); step('关节角未知时显示“未知/过期”，不显示为实测') }
  if (idxMeasured >= 0) { await seekTo(doc.frames.t[idxMeasured]); await page.until(() => page.evaluate(`document.querySelector('.motion-status td:nth-child(2)').textContent==='实测'`), '实测状态'); step('定位到实测帧显示“实测”') }
  await seekTo(t0)
  await page.click('帧 ▶'); await page.until(() => page.evaluate(`document.body.innerText.includes('帧 2/')`), '单帧步进'); step('单帧步进')
  await page.setValue('.transport select', '4')
  await page.click('播放'); await new Promise(r => setTimeout(r, 800)); await page.click('暂停')
  const shown = await page.evaluate(`parseFloat(document.querySelector('.motion-status h2').textContent.split('=')[1])`)
  assert(shown > 0.5, '4× 播放 0.8 s 后时间应前进 >0.5 s，实际 ' + shown); step(`4× 播放后暂停于 t=${shown}s`)
  const a = await page.evaluate(`document.querySelector('.motion-status h2').textContent`)
  await new Promise(r => setTimeout(r, 300))
  assert.equal(await page.evaluate(`document.querySelector('.motion-status h2').textContent`), a); step('暂停后时间不再前进')
  if (shot) {
    await page.call('Emulation.setDeviceMetricsOverride', {width: 1400, height: 1000, deviceScaleFactor: 1, mobile: false})
    await new Promise(r => setTimeout(r, 500))
    const {data} = await page.call('Page.captureScreenshot', {format: 'png'})
    const {writeFile} = await import('node:fs/promises'); await writeFile(shot, Buffer.from(data, 'base64')); step('截图 ' + shot)
  }
  await page.click('数据语义与来源'); await page.text('虚拟力 f 是 VMC'); step('语义页说明虚拟力/命令力矩不是实测')
  assert.deepEqual(page.requests.filter(u => u !== url), [], '额外网络请求')
  assert.deepEqual(page.exceptions, [], '未处理异常')
  assert.deepEqual(page.logs.filter(t => /Content Security Policy|Refused/i.test(t)), [], 'CSP 违规')
  step('零额外请求、零未处理异常、零 CSP 违规')
})
console.log('通过：' + html)
