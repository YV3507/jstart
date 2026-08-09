// webui-frontend/src/components/ProtectedRoute.tsx
/**
 * 路由认证守卫组件
 * - 检查 localStorage 中是否存在 token 且未过期
 * - 若已登录，渲染 AppLayout 并显示子路由内容
 * - 若未登录或 token 已过期，重定向到 /login
 * - 配合 React Router 嵌套路由使用（<Route element={<ProtectedRoute />}>）
 */

import React from 'react';
import { Navigate } from 'react-router-dom';
import AppLayout from './AppLayout';
import AnimatedOutlet from './AnimatedOutlet';

/**
 * 解码 JWT payload 检查是否过期
 * JWT 结构：header.payload.signature，payload 为 base64 JSON
 */
function isTokenExpired(token: string): boolean {
  try {
    const payloadBase64 = token.split('.')[1];
    if (!payloadBase64) return true;
    const payload = JSON.parse(atob(payloadBase64));
    // exp 字段为 Unix 时间戳（秒），与当前时间（毫秒）比较
    return payload.exp * 1000 < Date.now();
  } catch {
    return true; // 解析失败视为过期
  }
}

const ProtectedRoute: React.FC = () => {
  const token = localStorage.getItem('token');

  if (!token || isTokenExpired(token)) {
    localStorage.removeItem('token');
    // 未登录或 token 过期，重定向到登录页
    return <Navigate to="/login" replace />;
  }

  // 已登录，渲染管理后台布局；AnimatedOutlet 承载子路由的懒加载与过渡动画
  return (
    <AppLayout>
      <AnimatedOutlet />
    </AppLayout>
  );
};

export default ProtectedRoute;