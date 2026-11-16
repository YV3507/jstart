// webui-frontend/src/components/AppLayout.tsx
/**
 * 管理后台布局组件（自适应高度 · 统一滚动）
 * - 深色侧边栏、顶栏、内容区
 * - 右侧主体使用 100vh 高度，Content 自动填充剩余空间并采用 flex column
 * - Content 本身不产生滚动，由各子页面自行控制内部滚动（保证表头固定等需求）
 * - 顶栏左侧：折叠按钮 + 标题，侧边栏底部：退出登录
 */
import React, { useState, useEffect, useMemo } from 'react';
import { Layout, Menu } from 'antd';
import { useNavigate, useLocation } from 'react-router-dom';
import {
  DashboardOutlined,
  SmileOutlined,
  FileTextOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  LogoutOutlined,
  SettingOutlined,
  ExperimentOutlined,
  BookOutlined,
  WechatOutlined,
  NodeIndexOutlined,
  FolderOpenOutlined,
  LineChartOutlined,
} from '@ant-design/icons';
import CommandPalette from './CommandPalette';
import type { CommandItem } from './CommandPalette';

const { Header, Content, Sider } = Layout;

const ROUTE_TITLES: Record<string, string> = {
  '/': '仪表盘',
  '/memes': '表情包管理',
  '/logs': '实时日志',
  '/memory': '记忆管理',
  '/wechat': '协议监测',
  '/observe': '运行观测',
  '/expressions': '表情映射',
  '/settings': '系统配置',
  '/test': '连接测试',
  '/files': '文件管理',
};

// 命令面板命令源：全部页面导航
const PALETTE_COMMANDS: CommandItem[] = [
  { id: '/', title: '仪表盘', group: '页面' },
  { id: '/memes', title: '表情包管理', group: '页面' },
  { id: '/logs', title: '实时日志', group: '页面' },
  { id: '/memory', title: '记忆管理', group: '页面' },
  { id: '/wechat', title: '协议监测', group: '页面' },
  { id: '/observe', title: '运行观测', group: '页面' },
  { id: '/expressions', title: '表情映射', group: '页面' },
  { id: '/settings', title: '系统配置', group: '页面' },
  { id: '/test', title: '连接测试', group: '页面' },
  { id: '/files', title: '文件管理', group: '页面' },
];

interface AppLayoutProps {
  children: React.ReactNode;
}

const AppLayout: React.FC<AppLayoutProps> = ({ children }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [selectedKeys, setSelectedKeys] = useState<string[]>(['/']);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    setSelectedKeys([location.pathname]);
  }, [location.pathname]);

  // 全局监听 Ctrl/Cmd + K 呼出命令面板
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handlePaletteExecute = (commandId: string) => {
    setSelectedKeys([commandId]);
    navigate(commandId);
  };

  const pageTitle = useMemo(
    () => ROUTE_TITLES[location.pathname] || '页面',
    [location.pathname],
  );

  const handleLogout = () => {
    localStorage.removeItem('token');
    navigate('/login', { replace: true });
  };

  const menuItems = [
    {
      key: '/',
      icon: <DashboardOutlined />,
      label: '仪表盘',
      onClick: () => {
        setSelectedKeys(['/']);
        navigate('/');
      },
    },
    {
      key: '/observe',
      icon: <LineChartOutlined />,
      label: '运行观测',
      onClick: () => {
        setSelectedKeys(['/observe']);
        navigate('/observe');
      },
    },
    {
      key: '/memes',
      icon: <SmileOutlined />,
      label: '表情包管理',
      onClick: () => {
        setSelectedKeys(['/memes']);
        navigate('/memes');
      },
    },
    {
      key: '/logs',
      icon: <FileTextOutlined />,
      label: '实时日志',
      onClick: () => {
        setSelectedKeys(['/logs']);
        navigate('/logs');
      },
    },
    {
      key: '/memory',
      icon: <BookOutlined />,
      label: '记忆管理',
      onClick: () => {
        setSelectedKeys(['/memory']);
        navigate('/memory');
      },
    },
    {
      key: '/wechat',
      icon: <WechatOutlined />,
      label: '协议监测',
      onClick: () => {
        setSelectedKeys(['/wechat']);
        navigate('/wechat');
      },
    },
    {
      key: '/expressions',
      icon: <NodeIndexOutlined />,
      label: '表情映射',
      onClick: () => {
        setSelectedKeys(['/expressions']);
        navigate('/expressions');
      },
    },
    {
      key: '/settings',
      icon: <SettingOutlined />,
      label: '系统配置',
      onClick: () => {
        setSelectedKeys(['/settings']);
        navigate('/settings');
      },
    },
    {
      key: '/test',
      icon: <ExperimentOutlined />,
      label: '连接测试',
      onClick: () => {
        setSelectedKeys(['/test']);
        navigate('/test');
      },
    },
    {
      key: '/files',
      icon: <FolderOpenOutlined />,
      label: '文件管理',
      onClick: () => {
        setSelectedKeys(['/files']);
        navigate('/files');
      },
    },
  ];

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        className="custom-sider"
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        trigger={null}
        width={210}
        style={{ background: '#1e1e2f' }}
      >
        <div
          style={{
            height: 64,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#fff',
            fontSize: collapsed ? 18 : 15,
            fontWeight: 'bold',
            borderBottom: '1px solid #2a2a3a',
            marginBottom: 16,
          }}
        >
          {collapsed ? (
            <img src="/For_Login.png" alt="logo" style={{ width: 32, height: 32 }} />
          ) : (
            <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <img src="/For_Login.png" alt="logo" style={{ width: 28, height: 28 }} />
              NapCat Bot
            </span>
          )}
        </div>

        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={selectedKeys}
          items={menuItems}
          style={{ background: 'transparent' }}
        />

        <div
          style={{
            position: 'absolute',
            bottom: 20,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <div
            onClick={handleLogout}
            style={{
              cursor: 'pointer',
              color: '#a0a0b0',
              fontSize: collapsed ? 20 : 16,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: collapsed ? '8px 0' : '8px 20px',
              width: '100%',
              transition: 'color 0.2s',
            }}
            onMouseEnter={e => (e.currentTarget.style.color = '#ff4d4f')}
            onMouseLeave={e => (e.currentTarget.style.color = '#a0a0b0')}
            title="退出登录"
          >
            <LogoutOutlined />
            {!collapsed && <span style={{ marginLeft: 8 }}>退出登录</span>}
          </div>
        </div>
      </Sider>

      <Layout
        style={{
          height: '100vh',
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <Header
          style={{
            padding: '0 24px',
            background: '#fff',
            boxShadow: '0 1px 4px rgba(0,0,0,0.05)',
            display: 'flex',
            alignItems: 'center',
            gap: 16,
            flexShrink: 0,
          }}
        >
          <div
            onClick={() => setCollapsed(!collapsed)}
            style={{ cursor: 'pointer', fontSize: 20, color: '#595959' }}
            onMouseEnter={e => (e.currentTarget.style.color = '#667eea')}
            onMouseLeave={e => (e.currentTarget.style.color = '#595959')}
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </div>
          <h2 style={{ margin: 0, fontSize: 20, color: '#1a1a2e', fontWeight: 700 }}>
            {pageTitle}
          </h2>
        </Header>

        <Content
          style={{
            flex: 1,
            minHeight: 0,
            margin: 16,
            padding: 24,
            background: '#fff',
            borderRadius: 12,
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          {children}
        </Content>
      </Layout>

      <CommandPalette
        isOpen={paletteOpen}
        onOpenChange={setPaletteOpen}
        commands={PALETTE_COMMANDS}
        onExecute={handlePaletteExecute}
      />
    </Layout>
  );
};

export default AppLayout;