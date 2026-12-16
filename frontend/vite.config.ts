import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
const backend='http://127.0.0.1:8000'
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: { '/install': backend, '/agent-subscription': backend, '/api': backend, '/mcp': backend, '/health': backend },
  },
  build: {
    rollupOptions: {
      output: {
        // 业务发版时可继续使用浏览器中已缓存的框架和通用组件。
        manualChunks(id: string) {
          if (/\/node_modules\/(?:@vue|vue|vue-router|pinia)\//.test(id)) return 'vue'
          if (id.includes('/src/i18n/')) return 'locales'
          if (/\/node_modules\/(?:@floating-ui|lodash(?:-es)?|async-validator|dayjs|@vueuse|@element-plus)\//.test(id)) return 'helpers'
        },
      },
    },
  },
  test: { environment: 'node', clearMocks: true },
} as any)
