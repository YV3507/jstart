// webui-frontend/src/components/AppErrorBoundary.tsx
/**
 * 全局错误边界
 * - 捕获子树渲染期异常，避免页面白屏
 * - 展示错误信息 + 重试按钮（参考 NapCat error_fallback.tsx 的布局思路）
 */

import React from 'react';
import { ErrorBoundary } from 'react-error-boundary';
import { Button, Result } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';

const fallbackRender = ({
  error,
  resetErrorBoundary,
}: {
  error: unknown;
  resetErrorBoundary: () => void;
}) => (
  <div
    style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
    }}
  >
    <Result
      status="error"
      title="页面出错了"
      subTitle={error instanceof Error ? error.message : '发生未知渲染错误'}
      extra={
        <Button type="primary" icon={<ReloadOutlined />} onClick={resetErrorBoundary}>
          重试
        </Button>
      }
    />
  </div>
);

const AppErrorBoundary: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <ErrorBoundary
    fallbackRender={fallbackRender}
    onReset={() => window.location.reload()}
  >
    {children}
  </ErrorBoundary>
);

export default AppErrorBoundary;
