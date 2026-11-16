// webui-mobile/src/components/PageLayout.tsx
/**
 * 子页面布局：顶部 NavBar（带返回键）+ 内容区，无底部 TabBar
 * - 用于 /memory、/wechat、/expressions、/test 等二级页面
 */

import React from 'react';
import { NavBar } from 'antd-mobile';
import { useNavigate, useLocation } from 'react-router-dom';

const ROUTE_TITLES: Record<string, string> = {
  '/memory': '记忆管理',
  '/wechat': '协议监测',
  '/observe': '运行观测',
  '/expressions': '表情映射',
  '/test': '连接测试',
};

const PageLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const pageTitle = ROUTE_TITLES[location.pathname] || '页面';

  return (
    <div
      style={{
        height: '100vh',
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
      }}
    >
      <NavBar
        onBack={() => navigate(-1)}
        style={{
          flexShrink: 0,
          borderBottom: '1px solid #f0f0f0',
        }}
      >
        {pageTitle}
      </NavBar>
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>{children}</div>
    </div>
  );
};

export default PageLayout;
