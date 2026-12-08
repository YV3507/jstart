// webui-mobile/src/main.tsx
import React from 'react';
import ReactDOM from 'react-dom/client';
import { unstableSetRender, Toast } from 'antd-mobile';
import 'antd-mobile/es/global';
// 视口适配（替代 amfe-flexible）：大视口固定 375 基准字号，防止组件等比放大
import './utils/flexible';
import { Capacitor } from '@capacitor/core';
import { configureApiClient, setHttpAdapter } from '@shared/utils/request';
import App from './App';
import AppErrorBoundary from './components/AppErrorBoundary';
import { clearToken, getToken } from './auth/tokenStore';
import { createNativeHttpAdapter } from './native/axiosAdapter';
import './styles/global.css';

// antd-mobile v5 内部使用 ReactDOM.render / unmountComponentAtNode（React 19 已移除），
// 通过 unstableSetRender 注册 createRoot 渲染方式以兼容 React 19（Toast/Dialog/Modal 等浮层）
unstableSetRender((node, container) => {
  const c = container as unknown as { _reactRoot?: ReturnType<typeof ReactDOM.createRoot> };
  if (!c._reactRoot) {
    c._reactRoot = ReactDOM.createRoot(container);
  }
  const root = c._reactRoot;
  root.render(node);
  return async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    root.unmount();
  };
});

// 配置共享请求层：错误提示 + token 存储（APK 走 Keystore，Web 走 localStorage）
configureApiClient({
  notifyError: (msg) => Toast.show(msg),
  tokenProvider: getToken,
  tokenClearer: clearToken,
});

// 原生平台（APK）统一使用 JstartHttp（Java）作为 Axios 适配器：
// - WebView 跨源 XHR 受 CORS 限制，原生请求不受约束
// - 支持 multipart、blob、非 2xx 抛错（401/429 拦截器正常触发）、自签 CA
if (Capacitor.isNativePlatform()) {
  setHttpAdapter(createNativeHttpAdapter());
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>
);
