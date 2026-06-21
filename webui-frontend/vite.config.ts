import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',   // 允许局域网访问（可选）
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8080',   // 远程后端地址
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, '/webui/api'),
      },
    },
  },
})