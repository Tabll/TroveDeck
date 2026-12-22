import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
export default defineConfig({ plugins: [vue()], base: '/app/', build: { rolldownOptions: { output: { assetFileNames: 'assets/knowledge-[name]-[hash][extname]' } } }, server: { proxy: { '/api': 'http://127.0.0.1:8000' } } })
