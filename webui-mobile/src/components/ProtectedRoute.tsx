// webui-mobile/src/components/ProtectedRoute.tsx
/**
 * 路由认证守卫（移动端版）
 * - token 可能存放在 Keystore（APK）或 localStorage（Web），因此改为异步检查
 * - 已登录渲染 Outlet，未登录/过期重定向到 /login
 */

import React, { useEffect, useState } from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { SpinLoading } from 'antd-mobile';
import { clearToken, getToken, isTokenExpired } from '../auth/tokenStore';

type Status = 'checking' | 'ok' | 'redirect';

const ProtectedRoute: React.FC = () => {
  const [status, setStatus] = useState<Status>('checking');

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const token = await getToken();
        if (!token || isTokenExpired(token)) {
          await clearToken();
          if (!cancelled) setStatus('redirect');
          return;
        }
        if (!cancelled) setStatus('ok');
      } catch {
        if (!cancelled) setStatus('redirect');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (status === 'checking') {
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: '#f5f5f7',
        }}
      >
        <SpinLoading />
      </div>
    );
  }

  if (status === 'redirect') {
    return <Navigate to="/login" replace />;
  }

  return <Outlet />;
};

export default ProtectedRoute;
