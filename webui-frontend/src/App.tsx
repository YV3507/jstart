// webui-frontend/src/App.tsx
/**
 * 顶层路由与主题配置
 * - React.lazy 路由级代码分割（减少首屏体积），懒加载由 AnimatedOutlet / 外层 Suspense 兜底
 * - ProtectedRoute 统一认证 + AppLayout 布局
 * - 页面切换过渡动画由 AnimatedOutlet 承载（AnimatePresence + motion）
 */

import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { ConfigProvider, theme, Spin } from 'antd';
import ProtectedRoute from './components/ProtectedRoute';

const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const MemeManage = lazy(() => import('./pages/MemeManage'));
const Logs = lazy(() => import('./pages/Logs'));
const MemoryManage = lazy(() => import('./pages/MemoryManage'));
const WeChatManage = lazy(() => import('./pages/WeChatManage'));
const Observe = lazy(() => import('./pages/Observe'));
const ExpressionManage = lazy(() => import('./pages/ExpressionManage'));
const Settings = lazy(() => import('./pages/Settings'));
const ConnectionTest = lazy(() => import('./pages/ConnectionTest'));
const Files = lazy(() => import('./pages/Files'));

// 兜底 loading（覆盖 AnimatedOutlet 之外的懒加载页面，如 /login 首次加载）
const pageFallback = (
  <div
    style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
    }}
  >
    <Spin size="large" />
  </div>
);

const App: React.FC = () => {
  return (
    <ConfigProvider
      theme={{
        algorithm: theme.defaultAlgorithm,
        token: { colorPrimary: '#667eea', borderRadius: 12 },
      }}
    >
      <BrowserRouter>
        <Suspense fallback={pageFallback}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route element={<ProtectedRoute />}>
              <Route path="/" element={<Dashboard />} />
              <Route path="/memes" element={<MemeManage />} />
              <Route path="/logs" element={<Logs />} />
              <Route path="/memory" element={<MemoryManage />} />
              <Route path="/wechat" element={<WeChatManage />} />
              <Route path="/observe" element={<Observe />} />
              <Route path="/expressions" element={<ExpressionManage />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/test" element={<ConnectionTest />} />
              <Route path="/files" element={<Files />} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </ConfigProvider>
  );
};

export default App;
