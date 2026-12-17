// Minimal Chrome DevTools Protocol harness for offline acceptance tests (A32).
// Every CDP call and wait is bounded; Chrome and its profile are always cleaned up.
import {spawn} from 'node:child_process'
import {mkdtemp, readFile, rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {setTimeout as delay} from 'node:timers/promises'

export async function withChrome(fn, {timeoutMs = 120000, offline = true} = {}) {
  const profile = await mkdtemp(join(tmpdir(), 'rosys-chrome-'))
  const chrome = spawn(process.env.CHROME_BIN || 'google-chrome', [
    '--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader', '--disable-background-networking', '--disable-extensions', '--no-first-run',
    '--disable-component-update', '--disable-sync', '--no-default-browser-check',
    '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', '--user-data-dir=' + profile, 'about:blank',
  ], {stdio: 'ignore'})
  let failure
  chrome.on('error', err => { failure = err })
  const closed = new Promise(done => chrome.once('close', done))
  const deadline = setTimeout(() => { failure = Error(`测试超过 ${timeoutMs} ms`); chrome.kill('SIGKILL') }, timeoutMs)
  let socket
  const page = {requests: [], exceptions: [], console: [], logs: []}
  async function until(check, message, ms = 10000) {
    const end = Date.now() + ms
    while (Date.now() < end) {
      if (failure) throw failure
      if (chrome.exitCode !== null) throw Error('Chrome 提前退出 ' + chrome.exitCode)
      const result = await check()
      if (result) return result
      await delay(50)
    }
    throw Error('等待超时: ' + message)
  }
  try {
    const port = await until(async () => {
      try { return (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0] } catch { return undefined }
    }, 'Chrome DevTools 启动')
    const list = await fetch(`http://127.0.0.1:${port}/json/list`, {signal: AbortSignal.timeout(5000)}).then(r => r.json())
    socket = new WebSocket(list.find(p => p.type === 'page').webSocketDebuggerUrl)
    await new Promise((done, reject) => { socket.onopen = done; socket.onerror = () => reject(Error('CDP WebSocket 连接失败')) })
    const pending = new Map(), listeners = new Map()
    let id = 0
    socket.onmessage = ({data}) => {
      const msg = JSON.parse(data)
      if (msg.method === 'Network.requestWillBeSent') page.requests.push(msg.params.request.url)
      if (msg.method === 'Runtime.exceptionThrown') page.exceptions.push(msg.params.exceptionDetails)
      if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'assert'].includes(msg.params.type))
        page.console.push(msg.params.args.map(a => a.value ?? a.description).join(' '))
      if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') page.logs.push(msg.params.entry.text)
      for (const fn of listeners.get(msg.method) ?? []) fn(msg.params)
      if (msg.id && pending.has(msg.id)) {
        const {done, reject, timer} = pending.get(msg.id)
        clearTimeout(timer)
        pending.delete(msg.id)
        msg.error ? reject(Error(msg.error.message)) : done(msg.result)
      }
    }
    page.call = (method, params = {}, ms = 15000) => {
      const seq = ++id
      return new Promise((done, reject) => {
        const timer = setTimeout(() => { pending.delete(seq); reject(Error(`CDP ${method} 超时`)) }, ms)
        pending.set(seq, {done, reject, timer})
        socket.send(JSON.stringify({id: seq, method, params}))
      })
    }
    page.once = (method, ms = 15000) => new Promise((done, reject) => {
      const timer = setTimeout(() => reject(Error(`等待事件 ${method} 超时`)), ms)
      const fns = listeners.get(method) ?? []
      fns.push(params => { clearTimeout(timer); fns.splice(fns.indexOf(done), 1); done(params) })
      listeners.set(method, fns)
    })
    page.until = until
    page.evaluate = async (expression) => {
      const response = await page.call('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true})
      if (response.exceptionDetails) throw Error('页面脚本异常: ' + JSON.stringify(response.exceptionDetails.exception?.description ?? response.exceptionDetails.text))
      return response.result.value
    }
    page.text = (fragment, ms) => until(() => page.evaluate(`!!document.body && document.body.innerText.includes(${JSON.stringify(fragment)})`), '页面文本 ' + fragment, ms)
    page.click = async (label, {exact = true, scope = 'button'} = {}) => {
      const ok = await page.evaluate(`(()=>{for(const b of document.querySelectorAll(${JSON.stringify(scope)})){
        const t=b.textContent.trim(); if((${exact}?t===${JSON.stringify(label)}:t.includes(${JSON.stringify(label)}))&&!b.disabled){b.click();return true}}return false})()`)
      if (!ok) throw Error('找不到可点击的元素: ' + label)
    }
    page.setValue = (selector, value) => page.evaluate(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});
      if(!el)return false; const proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto,'value').set.call(el,${JSON.stringify(value)});
      el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));return true})()`)
    page.upload = async (selector, file) => {
      const {root} = await page.call('DOM.getDocument')
      const {nodeId} = await page.call('DOM.querySelector', {nodeId: root.nodeId, selector})
      if (!nodeId) throw Error('找不到上传控件 ' + selector)
      await page.call('DOM.setFileInputFiles', {nodeId, files: [file]})
    }
    page.open = async (url) => {
      const loaded = page.once('Page.loadEventFired')
      await page.call('Page.navigate', {url})
      await loaded
      await until(() => page.evaluate('document.readyState==="complete" && !!document.body'), '文档就绪')
    }
    await page.call('Page.enable'); await page.call('Runtime.enable'); await page.call('Network.enable'); await page.call('Log.enable')
    if (offline) await page.call('Network.emulateNetworkConditions', {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0})
    return await fn(page)
  } finally {
    clearTimeout(deadline)
    try { socket?.close() } catch {}
    chrome.kill('SIGKILL')
    await Promise.race([closed, delay(5000)])
    await rm(profile, {recursive: true, force: true, maxRetries: 3})
  }
}
