// webui-frontend/src/App.tsx
/**
 * 顶层路由与主题配置
 * - 使用 ProtectedRoute 封装受保护路由，消除重复认证检查
 * - 统一主题配置（Ant Design ConfigProvider）
 * - 路由结构：/login 公开；/、/memes、/logs、/settings、/test 受保护
 */

import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { ConfigProvider, theme } from 'antd';
import Login from './pages/Login';
import Dashboard from './pages/Dashboard';
import MemeManage from './pages/MemeManage';
import Logs from './pages/Logs';
import MemoryManage from './pages/MemoryManage';
import WeChatManage from './pages/WeChatManage';
import ExpressionManage from './pages/ExpressionManage';
import ProtectedRoute from './components/ProtectedRoute';
import Settings from './pages/Settings';
import ConnectionTest from './pages/ConnectionTest';

const App: React.FC = () => {
  return (
    <ConfigProvider
      theme={{
        algorithm: theme.defaultAlgorithm,
        token: { colorPrimary: '#667eea', borderRadius: 12 },
      }}
    >
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/memes" element={<MemeManage />} />
            <Route path="/logs" element={<Logs />} />
            <Route path="/memory" element={<MemoryManage />} />
            <Route path="/wechat" element={<WeChatManage />} />
            <Route path="/expressions" element={<ExpressionManage />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/test" element={<ConnectionTest />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </ConfigProvider>
  );
};

export default App;