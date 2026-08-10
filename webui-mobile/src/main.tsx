// webui-mobile/src/main.tsx
import React from 'react';
import ReactDOM from 'react-dom/client';
import { unstableSetRender, Toast } from 'antd-mobile';
import 'antd-mobile/es/global';
// 视口适配（替代 amfe-flexible）：大视口固定 375 基准字号，防止组件等比放大
import './utils/flexible';
import { Capacitor } from '@capacitor/core';
import { CapacitorHttp } from '@capacitor/core';
import { configureApiClient, setHttpAdapter } from '@shared/utils/request';
import App from './App';
import AppErrorBoundary from './components/AppErrorBoundary';
import './styles/global.css';

// antd-mobile v5 内部使用 ReactDOM.render / unmountComponentAtNode（React 19 已移除），
// 通过 unstableSetRender 注册 createRoot 渲染方式以兼容 React 19（Toast/Dialog/Modal 等浮层）
unstableSetRender((node, container) => {
  const c = container as unknown as { _reactRoot?: ReturnType<typeof ReactDOM.createRoot> };
  c._reactRoot ||= ReactDOM.createRoot(container);
  const root = c._reactRoot;
  root.render(node);
  return async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    root.unmount();
  };
});

// 配置共享请求层的全局错误提示（使用 antd-mobile 的 Toast 通知用户）
configureApiClient({ notifyError: (msg) => Toast.show(msg) });

// 原生平台（APK）使用 CapacitorHttp 原生网络请求：
// WebView 跨源 XHR 受 CORS 限制（后端/nginx 未下发 Access-Control-Allow-Origin 时会被拦截），
// 原生请求不受 CORS 约束，可连接任意配置的 Jstart 服务器地址
if (Capacitor.isNativePlatform()) {
  setHttpAdapter(async (config: any) => {
    // 归一化 axios Headers 对象为普通对象（含 Content-Type、Authorization 等）
    const headers: Record<string, string> = {};
    const h = config.headers;
    if (h) {
      if (typeof h.forEach === 'function') {
        h.forEach((value: unknown, key: string) => {
          if (value != null) headers[key] = String(value);
        });
      } else {
        Object.keys(h).forEach((key) => {
          if (h[key] != null) headers[key] = String(h[key]);
        });
      }
    }
    const resp = await CapacitorHttp.request({
      url: (config.baseURL || '') + (config.url || ''),
      method: (config.method || 'GET').toUpperCase(),
      headers,
      data: config.data,
      params: config.params,
      connectTimeout: config.timeout,
      readTimeout: config.timeout,
      responseType: config.responseType || 'json',
    });
    // 原生层对 blob 响应返回 base64 字符串，需还原为 Blob（如表情包图片预览）
    let data = resp.data;
    if (config.responseType === 'blob' && typeof data === 'string') {
      const base64 = data.includes('base64,') ? data.split('base64,')[1] : data;
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      data = new Blob([bytes]);
    }
    // 返回伪 AxiosResponse：非 2xx 由 axios 核心按 validateStatus 拒绝，
    // 响应拦截器（401/429 等）照常工作
    return {
      data,
      status: resp.status,
      statusText: '',
      headers: resp.headers,
      config,
      request: {},
    };
  });
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>
);
