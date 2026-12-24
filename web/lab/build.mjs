// An isolated, portable design review. No app entry, dev proxy or preview API.
import { mkdir, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { build } from 'vite'

const root = fileURLToPath(new URL('.', import.meta.url))
async function bundle() {
  return build({
    root, plugins: [vue()], configFile: false, publicDir: false, envDir: false,
    logLevel: import.meta.main ? 'info' : 'error',
    define: { 'process.env.NODE_ENV': '"production"' },
    build: {
      write: false, target: 'es2022', cssMinify: true,
      lib: { entry: 'main.ts', formats: ['iife'], name: 'TroveDeckReview' },
    },
  })
}

export async function renderReview() {
  const result = await bundle()
  const output = (Array.isArray(result) ? result[0] : result).output
  const script = output.find(file => file.type === 'chunk' && file.isEntry)
  const css = output.find(file => file.type === 'asset' && file.fileName.endsWith('.css'))
  if (!css || !script || output.length !== 2 || script.imports.length || script.dynamicImports.length)
    throw new Error('The prototype must fit in a single offline document')
  return `<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>TroveDeck · 工作台交互预览</title>
<link rel="icon" href="data:,">
<style>${css.source}</style>
</head><body><div id="app"></div>
<script>${script.code.replace(/<\/script/gi, '<\\/script')}</script></body></html>`
}

if (import.meta.main) {
  const html = await renderReview()
  const out = new URL('dist/', import.meta.url)
  await mkdir(out, { recursive: true })
  await writeFile(new URL('index.html', out), html)
  console.log('Wrote lab/dist/index.html · ' + Math.ceil(Buffer.byteLength(html) / 1024) + ' KiB')
}
