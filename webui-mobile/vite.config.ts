import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import postcssPxtorem from 'postcss-pxtorem'
import { ViteImageOptimizer } from 'vite-plugin-image-optimizer'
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

// 仅开发服务器使用：默认本地后端，可在 .env.local 中用 VITE_DEV_PROXY_TARGET 覆盖
const devProxyTarget =
  loadEnv('development', process.cwd(), 'VITE_').VITE_DEV_PROXY_TARGET ||
  'http://127.0.0.1:8080'

// https://vite.dev/config/
export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(readJstartVersion()),
  },
  build: {
    // 兼容较旧 Android WebView（例如未更新的 API 30 镜像 WebView 83）：
    // 避免输出 ||= / &&= / ??= 等 Chrome 85+ 语法
    target: 'chrome80',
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
    // 注：不启用 vite-plugin-compression——AAPT 打包时会把 assets 中的 .gz
    // 剥掉扩展名并解压还原（Capacitor issue #5844），gzip 预压缩对 APK 体积无效；
    // APK 自身的 deflate 已对 web 资源二次压缩。桌面端 .br 方案同样不适用移动端。
  ],
  resolve: {
    alias: {
      // 与桌面端共享的代码层（types/services/utils/config 元数据）
      '@shared': fileURLToPath(new URL('../webui-shared/src', import.meta.url)),
      // webui-shared 无独立 node_modules，其 import 的外部包（react/react-dom/axios）
      // 由 vite 从文件位置向上解析会失败，故显式指向本端 node_modules
      react: fileURLToPath(new URL('./node_modules/react', import.meta.url)),
      'react-dom': fileURLToPath(new URL('./node_modules/react-dom', import.meta.url)),
      axios: fileURLToPath(new URL('./node_modules/axios', import.meta.url)),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 3001,
    proxy: {
      '/api': {
        target: devProxyTarget,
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
