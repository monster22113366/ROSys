// Build every single-file offline template and the workbench app.
// Usage: node scripts/build.mjs [entry...]   (default: all)
import {build} from 'vite'
import react from '@vitejs/plugin-react'
import {readFile, writeFile, rm, mkdir} from 'node:fs/promises'
import {createHash} from 'node:crypto'

const SINGLE = {
  'telemetry-report': {out: 'rosys/assets/telemetry.html', title: 'ROSys · O01 遥测分析'},
  'memory-report': {out: 'rosys/assets/report.html', title: 'ROSys · O02 静态内存分析'},
  'motion-report': {out: 'rosys/assets/motion.html', title: 'ROSys · O03 运动可视化'},
  'trace-report': {out: 'rosys/assets/trace.html', title: 'ROSys · O04 动态性能分析'},
}
const wanted = process.argv.slice(2)
const exists = async p => readFile(p).then(() => true, () => false)

async function single(name, {out, title}) {
  const entry = `frontend/src/entries/${name}.tsx`
  if (!await exists(entry)) return console.log(`skip ${name} (no entry)`)
  const dir = `dist/${name}`
  await rm(dir, {recursive: true, force: true})
  await build({
    configFile: false, logLevel: 'warn', plugins: [react()],
    define: {'process.env.NODE_ENV': JSON.stringify('production')},
    build: {outDir: dir, target: 'es2022', emptyOutDir: true, cssCodeSplit: false, reportCompressedSize: false,
      chunkSizeWarningLimit: 4096,
      lib: {entry, name: 'ROSys', formats: ['iife'], fileName: () => 'app.js', cssFileName: 'app'},
      rollupOptions: {output: {inlineDynamicImports: true}}},
  })
  // An inline <script> must not contain "</script"; the JSON slot is escaped by Python.
  const js = (await readFile(`${dir}/app.js`, 'utf8')).replace(/<\/script/gi, '<\\/script')
  const css = await exists(`${dir}/app.css`) ? await readFile(`${dir}/app.css`, 'utf8') : ''
  if (/<\/style/i.test(css)) throw Error('CSS contains </style')
  const hash = createHash('sha256').update(js).digest('base64')
  const csp = `default-src 'none'; script-src 'sha256-${hash}'; style-src 'unsafe-inline'; img-src data: blob:; worker-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'`
  await writeFile(out, `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<title>${title}</title><style>${css}</style></head>
<body><div id="root"></div><script id="report-data" type="application/json">__ROSYS_EMBEDDED_JSON__</script><script>${js}</script></body></html>`)
  console.log(`built ${out} (${(js.length / 1024).toFixed(0)} KiB js)`)
}

async function workbench() {
  if (!await exists('frontend/workbench.html')) return console.log('skip workbench (no entry)')
  await build({configFile: false, logLevel: 'warn', plugins: [react()], root: 'frontend', base: './',
    define: {'process.env.NODE_ENV': JSON.stringify('production')},
    build: {outDir: '../rosys/workbench/static', emptyOutDir: true, target: 'es2022', reportCompressedSize: false,
      chunkSizeWarningLimit: 4096, rollupOptions: {input: 'frontend/workbench.html'}}})
  const {rename} = await import('node:fs/promises')
  await rename('rosys/workbench/static/workbench.html', 'rosys/workbench/static/index.html')
  console.log('built rosys/workbench/static')
}

for (const [name, spec] of Object.entries(SINGLE)) if (!wanted.length || wanted.includes(name)) await single(name, spec)
if (!wanted.length || wanted.includes('workbench')) await workbench()
await mkdir('dist', {recursive: true})
