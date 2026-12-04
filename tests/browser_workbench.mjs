// O05 end-to-end: real server (mock backend) + real Chrome.
// Usage: node tests/browser_workbench.mjs <base-url-with-#token> [--screenshot file]
import assert from 'node:assert/strict'
import {writeFile} from 'node:fs/promises'
import {withChrome} from './cdp.mjs'

const url = process.argv[2]
const shot = process.argv.includes('--screenshot') ? process.argv[process.argv.indexOf('--screenshot') + 1] : null
const origin = new URL(url).origin
const step = s => console.log('  ✓ ' + s)
const sleep = ms => new Promise(r => setTimeout(r, ms))

await withChrome(async page => {
  await page.call('Emulation.setDeviceMetricsOverride', {width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false})
  await page.open(url)
  await page.text('实验控制'); await page.text('后端 mock'); step('工作台加载，后端为 mock')
  assert(!(await page.evaluate('location.hash')).includes('token'), '令牌应从地址栏移除'); step('令牌已从 URL 片段移入 sessionStorage')

  await page.click('分析当前构建'); await page.text('物理总容量', 30000); step('O02：工作台内分析当前构建并显示总览')
  await page.click('符号浏览器'); await page.until(() => page.evaluate(`document.querySelectorAll('.dv-groupview tbody tr').length>5`), '符号表'); step('O02 符号浏览器在面板内可用')

  const confirmAndRun = async (label, expectWarning) => {
    await page.click(label)
    await page.until(() => page.evaluate(`!!document.querySelector('[role=dialog]')`), '确认对话框')
    if (expectWarning) await page.text('不是安全停机')
    await page.click('确认执行')
  }
  await confirmAndRun('构建'); await page.until(() => page.evaluate(`[...document.querySelectorAll('td')].some(t=>t.textContent==='succeeded')`), '构建成功', 15000); step('构建（mock）经确认后成功')
  await confirmAndRun('开始采集'); await page.text('采集中', 15000); step('开始采集（mock）')
  await page.click('O01 实时曲线'); await page.text('实时', 15000)
  await page.until(() => page.evaluate(`document.querySelectorAll('.wb select option').length>10`), '实时信号列表', 15000); step('O01 实时曲线收到解码帧')
  await confirmAndRun('烧录'); await page.text('采集进行中，禁止烧录'); step('采集中烧录被互斥拒绝')
  await confirmAndRun('停止采集', true); await page.until(() => page.evaluate(`!document.body.innerText.includes('采集中：')`), '采集停止', 15000)
  step('停止采集：确认框提示“不是安全停机”，采集已停止')

  await page.click('O03 运动')
  const cap = await page.until(() => page.evaluate(`(()=>{const s=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value.endsWith('_mock')));return s?[...s.options].find(o=>o.value.endsWith('_mock')).value:null})()`), '运动实验列表', 15000)
  await page.evaluate(`(()=>{const s=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value===${JSON.stringify(cap)}));
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,${JSON.stringify(cap)});s.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await page.text('合成数据', 30000); await page.until(() => page.evaluate(`!!document.querySelector('.scene canvas')`), '三维视图'); step('O03：刚采集的 mock 实验可回放并标注合成数据')

  await page.click('数据与历史'); await page.text('导出 ZIP'); await page.text('合成/mock'); step('数据与历史列出实验并标注来源')

  await page.click('终端'); await page.text('关闭此面板会结束终端进程')
  await page.until(() => page.evaluate(`!!document.querySelector('.xterm-helper-textarea')`), 'xterm')
  await sleep(500)
  await page.evaluate(`document.querySelector('.xterm-helper-textarea').focus()`)
  await page.call('Input.insertText', {text: 'echo ROSYS_$((6*7))'})
  await page.call('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r'})
  await page.until(() => page.evaluate(`[...document.querySelectorAll('.xterm-rows div')].some(d=>d.textContent.includes('ROSYS_42'))`), '终端输出', 15000)
  step('终端（xterm + PTY）执行命令并回显')

  if (shot) { await writeFile(shot, Buffer.from((await page.call('Page.captureScreenshot', {format: 'png'})).data, 'base64')); step('截图 ' + shot) }
  await sleep(1500)                                   // let the debounced layout save run
  await page.open(origin + '/')                       // token persists in sessionStorage
  await page.text('实验控制')
  await page.until(() => page.evaluate(`[...document.querySelectorAll('.dv-tab')].some(t=>t.textContent.includes('终端'))`), '布局恢复', 15000)
  step('重新加载后恢复已保存布局（含终端面板）')

  const foreign = page.requests.filter(u => !u.startsWith(origin) && !u.startsWith('ws://' + new URL(url).host) && !u.startsWith('data:') && !u.startsWith('blob:'))
  assert.deepEqual(foreign, [], '向本机服务以外发出请求')
  assert.deepEqual(page.exceptions, [], '未处理异常')
  assert.deepEqual(page.logs.filter(t => /Content Security Policy|Refused/i.test(t)), [], 'CSP 违规')
  step('只访问本机服务、零未处理异常、零 CSP 违规')
}, {offline: false, timeoutMs: 240000})
console.log('通过：O05 工作台端到端（mock）')
