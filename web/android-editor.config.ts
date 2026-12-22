import { defineConfig } from 'vite'
import { fileURLToPath } from 'node:url'
export default defineConfig({
  root: fileURLToPath(new URL('./src/mobile', import.meta.url)),
  base: './',
  build: { outDir: fileURLToPath(new URL('../android/app/src/main/assets/editor', import.meta.url)), emptyOutDir: true, target: 'es2020' },
})
