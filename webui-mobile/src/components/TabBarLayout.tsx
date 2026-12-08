// webui-mobile/src/components/TabBarLayout.tsx
/**
 * 移动端主布局：顶部 NavBar + 内容区 + 底部 TabBar
 * - Tab 主页面使用（仪表盘 / 表情包 / 日志 / 设置）
 * - 顶栏右侧提供退出登录
 */

import React from 'react';
import { NavBar, TabBar, SafeArea } from 'antd-mobile';
import {
  AppOutline,
  SmileOutline,
  FileOutline,
  SetOutline,
  RightOutline,
} from 'antd-mobile-icons';
import { useNavigate, useLocation, Outlet } from 'react-router-dom';
import { clearToken } from '../auth/tokenStore';

const ROUTE_TITLES: Record<string, string> = {
  '/': '仪表盘',
  '/memes': '表情包管理',
  '/logs': '实时日志',
  '/settings': '系统配置',
};

const TABS = [
  { key: '/', title: '首页', icon: <AppOutline /> },
  { key: '/memes', title: '表情包', icon: <SmileOutline /> },
  { key: '/logs', title: '日志', icon: <FileOutline /> },
  { key: '/settings', title: '设置', icon: <SetOutline /> },
];

const TabBarLayout: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const pageTitle = ROUTE_TITLES[location.pathname] || '管理后台';

  const handleLogout = async () => {
    await clearToken();
    navigate('/login', { replace: true });
  };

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
        back={null}
        right={
          <span
            onClick={handleLogout}
            style={{ display: 'flex', alignItems: 'center', gap: 2, color: '#999', fontSize: 13 }}
          >
            退出 <RightOutline />
          </span>
        }
        style={{ flexShrink: 0 }}
      >
        {pageTitle}
      </NavBar>

      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
        <Outlet />
      </div>

      <div style={{ flexShrink: 0, background: '#fff' }}>
        <TabBar activeKey={location.pathname} onChange={(key) => navigate(key)}>
          {TABS.map((item) => (
            <TabBar.Item key={item.key} icon={item.icon} title={item.title} />
          ))}
        </TabBar>
        <SafeArea position="bottom" />
      </div>
    </div>
  );
};

export default TabBarLayout;
