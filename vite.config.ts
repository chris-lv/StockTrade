import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The embedded browser opens the built files directly, without an HTTP listener.
export default defineConfig({
  base: './',
  plugins: [vue()],
  build: { outDir: 'web', emptyOutDir: false, chunkSizeWarningLimit: 1150 },
})
