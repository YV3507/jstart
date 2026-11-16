// webui-mobile/src/App.tsx
/**
 * 顶层路由
 * - /login 公开
 * - Tab 主页面：/（仪表盘）、/memes、/logs、/settings（底部 TabBar）
 * - 子页面：/memory、/wechat、/expressions、/test（返回栏）
 * - 全部受保护路由通过 ProtectedRoute 统一鉴权
 */

import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Login from './pages/Login';
import ProtectedRoute from './components/ProtectedRoute';
import TabBarLayout from './components/TabBarLayout';
import PageLayout from './components/PageLayout';
import Dashboard from './pages/Dashboard';
import MemeManage from './pages/MemeManage';
import Logs from './pages/Logs';
import Settings from './pages/Settings';
import MemoryManage from './pages/MemoryManage';
import WeChatManage from './pages/WeChatManage';
import ExpressionManage from './pages/ExpressionManage';
import ConnectionTest from './pages/ConnectionTest';
import Observe from './pages/Observe';
import { useBackButton } from './hooks/useBackButton';

const App: React.FC = () => {
  // Android 硬件返回键：登录页退栈/退出 App
  useBackButton(true);

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route element={<ProtectedRoute />}>
          {/* Tab 主页面 */}
          <Route element={<TabBarLayout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/memes" element={<MemeManage />} />
            <Route path="/logs" element={<Logs />} />
            <Route path="/settings" element={<Settings />} />
          </Route>
          {/* 二级页面 */}
          <Route path="/memory" element={<PageLayout><MemoryManage /></PageLayout>} />
          <Route path="/wechat" element={<PageLayout><WeChatManage /></PageLayout>} />
          <Route path="/observe" element={<PageLayout><Observe /></PageLayout>} />
          <Route path="/expressions" element={<PageLayout><ExpressionManage /></PageLayout>} />
          <Route path="/test" element={<PageLayout><ConnectionTest /></PageLayout>} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
};

export default App;
