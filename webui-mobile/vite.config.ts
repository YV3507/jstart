import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import postcssPxtorem from 'postcss-pxtorem'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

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
  plugins: [react()],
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
