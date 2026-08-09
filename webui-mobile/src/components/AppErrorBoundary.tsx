// webui-mobile/src/components/AppErrorBoundary.tsx
/**
 * 全局错误边界（移动端）
 * - 捕获子树渲染期异常，避免页面白屏
 * - 参考桌面端 AppErrorBoundary：antd-mobile ErrorBlock + 重试按钮
 */

import React from 'react';
import { ErrorBoundary } from 'react-error-boundary';
import { ErrorBlock, Button } from 'antd-mobile';

const fallbackRender = ({
  error,
  resetErrorBoundary,
}: {
  error: unknown;
  resetErrorBoundary: () => void;
}) => (
  <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
    <ErrorBlock
      status="default"
      title="页面出错了"
      description={error instanceof Error ? error.message : '发生未知渲染错误'}
    >
      <Button color="primary" onClick={resetErrorBoundary}>
        重试
      </Button>
    </ErrorBlock>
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
