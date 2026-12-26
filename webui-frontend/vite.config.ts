import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { ViteImageOptimizer } from 'vite-plugin-image-optimizer'
import viteCompression from 'vite-plugin-compression'
import { fileURLToPath, URL } from 'node:url'

// 仅开发服务器使用：默认本地后端，可在 .env.local 中用 VITE_DEV_PROXY_TARGET 覆盖
const devProxyTarget =
  loadEnv('development', process.cwd(), 'VITE_').VITE_DEV_PROXY_TARGET ||
  'http://127.0.0.1:8080'

export default defineConfig({
  plugins: [
    react(),
    // 静态图片体积优化（PNG/JPEG/WebP/SVG），减小登录页背景等资源
    ViteImageOptimizer({
      png: { quality: 80, compressionLevel: 9 },
      jpg: { quality: 80 },
      jpeg: { quality: 80 },
      webp: { quality: 80 },
    }),
    // 预压缩产物（brotli），配合 Nginx brotli_static 直接下发 .br（比 gzip 再小约 15-20%）。
    // 部署时仅需上传源文件（index.html + assets/*.js/css + 图片），.br 为可选冗余：
    // 托管组件开动态 gzip/brotli 或静态预压缩才用得上，否则不上传。
    viteCompression({
      algorithm: 'brotliCompress',
      threshold: 10240,
      deleteOriginFile: false,
    }),
  ],
  resolve: {
    alias: {
      // 与桌面端/移动端共享的代码层（types/services/utils/config 元数据）
      '@shared': fileURLToPath(new URL('../webui-shared/src', import.meta.url)),
      // webui-shared 无独立 node_modules，其 import 的外部包（react/react-dom/axios）
      // 由 vite 从文件位置向上解析会失败，故显式指向本端 node_modules
      react: fileURLToPath(new URL('./node_modules/react', import.meta.url)),
      'react-dom': fileURLToPath(new URL('./node_modules/react-dom', import.meta.url)),
      axios: fileURLToPath(new URL('./node_modules/axios', import.meta.url)),
    },
  },
  server: {
    host: '0.0.0.0',   // 允许局域网访问（可选）
    port: 3000,
    proxy: {
      '/api': {
        target: devProxyTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, '/webui/api'),
      },
    },
  },
})
