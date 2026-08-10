// webui-mobile/src/utils/flexible.ts
/**
 * 视口适配（替代 amfe-flexible）：
 * html font-size = min(视口宽, 375) / 10（px）。
 *
 * - 手机（≤375px 逻辑宽）：等比缩放，与 antd-mobile 的 375px 设计稿匹配
 *   （vite 端 postcss-pxtorem rootValue=37.5）。
 * - 大视口（平板 / 桌面浏览器调试）：固定 37.5px，避免 antd-mobile 的 rem 组件
 *   随视口宽度无限等比放大，导致按键过大、内联 px 文字与组件尺寸严重失衡。
 */

function setViewportFontSize() {
  const width = document.documentElement.clientWidth || 375;
  const base = Math.min(width, 375);
  document.documentElement.style.fontSize = `${base / 10}px`;
}

setViewportFontSize();
window.addEventListener('resize', setViewportFontSize);
window.addEventListener('orientationchange', setViewportFontSize);
