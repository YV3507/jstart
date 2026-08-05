// webui-mobile/src/components/ProtectedRoute.tsx
/**
 * 路由认证守卫（移动端版）
 * - 检查 localStorage 中是否存在 token 且未过期
 * - 已登录渲染 Outlet，未登录/过期重定向到 /login
 */

import React from 'react';
import { Navigate, Outlet } from 'react-router-dom';

/** 解码 JWT payload 检查是否过期 */
function isTokenExpired(token: string): boolean {
  try {
    const payloadBase64 = token.split('.')[1];
    if (!payloadBase64) return true;
    const payload = JSON.parse(atob(payloadBase64));
    return payload.exp * 1000 < Date.now();
  } catch {
    return true;
  }
}

const ProtectedRoute: React.FC = () => {
  const token = localStorage.getItem('token');

  if (!token || isTokenExpired(token)) {
    localStorage.removeItem('token');
    return <Navigate to="/login" replace />;
  }

  return <Outlet />;
};

export default ProtectedRoute;
