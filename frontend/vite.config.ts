import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'

export default defineConfig({
  plugins: [vue()],
  // Keep the optimized URLs local to this Vite root, even if node_modules is shared.
  cacheDir: resolve(__dirname, '.vite'),
  optimizeDeps: {
    include: ['echarts/core', 'echarts/charts', 'echarts/components', 'echarts/renderers'],
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          // 让报告页的绘图引擎独立缓存，仍随异步图表加载。
          if (id.includes('/node_modules/zrender/')) return 'zrender'
        },
      },
      onwarn(warning, defaultHandler) {
        if (warning.code === 'INVALID_ANNOTATION' && warning.id?.includes('/node_modules/@vueuse/core/')) return
        defaultHandler(warning)
      },
    },
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
