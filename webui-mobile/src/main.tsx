// webui-mobile/src/main.tsx
import React from 'react';
import ReactDOM from 'react-dom/client';
import { unstableSetRender, Toast } from 'antd-mobile';
import 'antd-mobile/es/global';
import 'amfe-flexible';
import { configureApiClient } from '@shared/utils/request';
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

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>
);
