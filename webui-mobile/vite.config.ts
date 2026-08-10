import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import postcssPxtorem from 'postcss-pxtorem'
import { ViteImageOptimizer } from 'vite-plugin-image-optimizer'
import viteCompression from 'vite-plugin-compression'
import { readFileSync } from 'node:fs'
import { fileURLToPath, URL } from 'node:url'

// 从 Jstart 根目录 pyproject.toml 读取版本号并注入 __APP_VERSION__，
// 与 android/app/build.gradle 的 versionName 同源（pyproject.toml），构建时即确定，不漂移
function readJstartVersion(): string {
  try {
    const file = fileURLToPath(new URL('../pyproject.toml', import.meta.url))
    const match = readFileSync(file, 'utf-8').match(/^version\s*=\s*"([^"]+)"/m)
    return match?.[1] ?? '0.0.0'
  } catch {
    return '0.0.0'
  }
}

// https://vite.dev/config/
export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(readJstartVersion()),
  },
  plugins: [
    react(),
    // 静态图片体积优化（PNG/JPEG/WebP/SVG），减小 App 包体积
    ViteImageOptimizer({
      png: { quality: 80, compressionLevel: 9 },
      jpg: { quality: 80 },
      jpeg: { quality: 80 },
      webp: { quality: 80 },
    }),
    // 预压缩产物（gzip）。移动端删除原文件生成纯 .gz：Capacitor WebViewAssetLoader
    // 原生支持 .gz 自动解压；若与源文件并存，Android asset merger 会报 Duplicate resources
    viteCompression({
      algorithm: 'gzip',
      threshold: 10240,
      deleteOriginFile: true,
    }),
  ],
  resolve: {
    alias: {
      // 与桌面端共享的代码层（types/services/utils/config 元数据）
      '@shared': fileURLToPath(new URL('../webui-shared/src', import.meta.url)),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 3001,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8080',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, '/webui/api'),
      },
    },
  },
  css: {
    postcss: {
      plugins: [
        postcssPxtorem({
          rootValue: 37.5,
          propList: ['*'],
          minPixelValue: 2,
          selectorBlackList: ['.px-'],
        }),
      ],
    },
  },
})
