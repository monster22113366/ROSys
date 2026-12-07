// O02 offline report acceptance in real Chrome (A21, A22, A32).
// Usage: scripts/node-env node tests/browser.mjs <dir/report.html> [--expect-evil]
// Needs the adjacent memory.json produced in the same run.
import assert from 'node:assert/strict'
import {mkdtemp, readFile, writeFile, rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {withChrome} from './cdp.mjs'

const html = resolve(process.argv[2])
const expectEvil = process.argv.includes('--expect-evil')
const baseline = join(dirname(html), 'memory.json')
const report = JSON.parse(await readFile(baseline, 'utf8'))
const dataSection = report.sections.find(s => s.name === '.data' && s.lma !== null && s.lma !== s.vma)
assert(dataSection, '此测试需要具有 RAM VMA 与 Flash LMA 的 .data')
const scratch = await mkdtemp(join(tmpdir(), 'rosys-o02-'))
const fmt = a => '0x' + a.toString(16).toUpperCase().padStart(8, '0')
const steps = []
const step = (name) => { steps.push(name); console.log('  ✓ ' + name) }

try {
  // A different but valid baseline: grow one symbol and drop one module.
  const changed = structuredClone(report)
  const key = Object.keys(changed.comparison).find(k => k.startsWith('["symbol"'))
  changed.comparison[key] = changed.comparison[key].map(r => ({...r, size: r.size + 8}))
  const modKey = Object.keys(changed.comparison).find(k => k.startsWith('["module"'))
  delete changed.comparison[modKey]
  await writeFile(join(scratch, 'changed.json'), JSON.stringify(changed))
  await writeFile(join(scratch, 'broken.json'), JSON.stringify({...report, regions: 'nope'}))
  await writeFile(join(scratch, 'old.json'), JSON.stringify({...report, model: 'rosys.memory/1'}))
  await writeFile(join(scratch, 'garbage.json'), '{not json')

  await withChrome(async page => {
    const url = pathToFileURL(html).href
    await page.open(url)
    await page.text('物理总容量'); step('file:// 断网打开并渲染总览')
    assert(await page.evaluate(`document.body.innerText.includes(${JSON.stringify(report.chip)})`))
    assert(await page.evaluate(`document.body.innerText.includes('共享 SRAM 划分可行性')`))
    step('总览显示芯片、划分可行性与诊断')

    // Every navigation entry really switches the view (A22).
    for (const tab of ['地址布局', 'Treemap', '符号浏览器', '模块树', '构建差异', '内存总览'])
      { await page.click(tab); await page.until(() => page.evaluate(`document.querySelector('h1').textContent===${JSON.stringify(tab)}`), '切换到 ' + tab) }
    step('六个导航入口全部真实跳转')

    await page.click(dataSection.region, {scope:"button.resource-ring",exact:false})
    await page.text('容量'); await page.click('放大'); await page.text('2×'); step('总览 → 地址布局、放大')
    await page.evaluate(`document.querySelector('button[aria-label="展开 .data"]').click()`)
    await page.click('LMA ' + fmt(dataSection.lma))
    await page.until(() => page.evaluate(`document.querySelector('select').value===${JSON.stringify(dataSection.image_region)}`), 'LMA 跳转后的区域')
    step('.data VMA → LMA 跳转到镜像区域 ' + dataSection.image_region)
    await page.setValue('form input', 'zz'); await page.evaluate(`document.querySelector('form button').click()`)
    await page.text('地址格式无效'); step('非法地址输入给出提示')
    await page.setValue('form input', '0x70000000'); await page.evaluate(`document.querySelector('form button').click()`)
    await page.text('不在任何已知物理窗口内'); step('窗口外地址给出提示')

    await page.click('符号浏览器')
    assert(await page.evaluate("document.querySelectorAll('tbody tr').length<=32"))
    if (report.symbols.filter(s => s.locatable).length > 32) { await page.click('下一页'); await page.text('2 /'); step('符号分页') }
    await page.setValue('input[placeholder^="0x"]', fmt(dataSection.lma))
    await page.setValue('label:nth-of-type(3) select', 'lma')
    const lmaRows = await page.until(() => page.evaluate(`document.querySelectorAll('tbody tr').length`), 'LMA 反查结果')
    assert(lmaRows >= 1); step(`LMA ${fmt(dataSection.lma)} 反查得到 ${lmaRows} 个符号，列标题为 LMA`)
    assert(await page.evaluate(`[...document.querySelectorAll('th')].some(t=>t.textContent.startsWith('LMA'))`))
    await page.setValue('input[placeholder^="0x"]', 'nonsense'); await page.text('地址格式无效'); step('符号反查非法地址提示')
    await page.setValue('input[placeholder^="0x"]', '')

    await page.click('Treemap')
    await page.until(() => page.evaluate("!!document.querySelector('canvas')"), 'Treemap canvas')
    await page.setValue('.toolbar select', '目标文件'); await page.text('百分比分母'); step('Treemap 渲染并切换维度')

    await page.click('模块树'); await page.text('实际链接贡献')
    assert(await page.evaluate(`document.body.innerText.includes(' = 已分配 Section 合计')`), '模块+填充+预留 应等于 Section 合计')
    step('模块树字节守恒（模块+填充+预留 = Section 合计）')
    const leaf = await page.evaluate(`(()=>{const b=[...document.querySelectorAll('li > button:not([disabled])')][0];if(!b)return null;
      b.closest('details')?.setAttribute('open','');let p=b.parentElement;while(p){if(p.tagName==='DETAILS')p.open=true;p=p.parentElement}b.click();return b.textContent})()`)
    assert(leaf, '模块树缺少可点击叶节点')
    await page.text('模块 ='); const modRows = await page.evaluate(`document.querySelectorAll('tbody tr').length`)
    assert(modRows > 0, '模块精确过滤没有符号'); step(`模块叶节点精确联动符号浏览器（${modRows} 行）`)

    await page.click('构建差异')
    await page.upload('input[type=file]', baseline); await page.text('两份报告没有差异'); step('相同基线 → 零差异')
    await page.upload('input[type=file]', join(scratch, 'changed.json'))
    await page.until(() => page.evaluate(`document.querySelectorAll('tbody tr').length>=2`), '差异行')
    step('不同基线 → 出现差异行')
    for (const [file, msg] of [['broken.json', '契约'], ['old.json', '不兼容'], ['garbage.json', '不是合法 JSON']]) {
      await page.upload('input[type=file]', join(scratch, file)); await page.text(msg)
    }
    step('坏 JSON / 不兼容模型 / 契约错误均有诊断')

    if (expectEvil) {
      await page.click('符号浏览器')
      await page.setValue('input[placeholder^="符号"]', 'evil')
      await page.text('</script><img src=x onerror=alert(1)>&amp;')
      assert.equal(await page.evaluate(`document.querySelectorAll('img').length`), 0)
      step('恶意符号名按文本显示，未注入元素')
    }
    assert.deepEqual(page.requests.filter(u => u !== url), [], '出现额外网络请求')
    assert.deepEqual(page.exceptions, [], '出现未处理异常')
    assert.deepEqual(page.console, [], 'console.error 输出')
    assert.deepEqual(page.logs.filter(t => /Content Security Policy|Refused/i.test(t)), [], 'CSP 违规')
    step('零额外请求、零未处理异常、零 console.error、零 CSP 违规')
  })
  console.log(`通过 ${steps.length} 步：${html}`)
} finally {
  await rm(scratch, {recursive: true, force: true})
}
