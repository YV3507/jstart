// webui-frontend/src/main.tsx
/**
 * 入口文件，配置 React 应用并渲染到 DOM 中
 */
import React from 'react';
import ReactDOM from 'react-dom/client';
import { App as AntdApp } from 'antd';
import App from './App';
import AppErrorBoundary from './components/AppErrorBoundary';
import 'antd/dist/reset.css';
// 新增全局样式，统一管理所有组件样式，消除分散的内联 <style>
import './styles/global.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AntdApp>
      <AppErrorBoundary>
        <App />
      </AppErrorBoundary>
    </AntdApp>
  </React.StrictMode>
);