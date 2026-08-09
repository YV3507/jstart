// webui-frontend/src/components/AnimatedOutlet.tsx
/**
 * 路由出口过渡动画
 * - 参考 NapCat pages/index.tsx：AnimatePresence mode="wait" + motion 淡入上移
 * - 仅包裹路由内容（AppLayout Content 内部），侧边栏/顶栏不参与动画
 * - 同时承载 Suspense，配合 React.lazy 实现路由级代码分割
 */

import React, { Suspense } from 'react';
import { useLocation, useOutlet } from 'react-router-dom';
import { AnimatePresence, motion } from 'motion/react';
import { Spin } from 'antd';

const pageFallback = (
  <div
    style={{
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'center',
      height: '100%',
      minHeight: 300,
    }}
  >
    <Spin size="large" />
  </div>
);

const AnimatedOutlet: React.FC = () => {
  const location = useLocation();
  const outlet = useOutlet();
  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={location.pathname}
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -16 }}
        transition={{ type: 'tween', ease: 'easeInOut', duration: 0.2 }}
        style={{ height: '100%', display: 'flex', flexDirection: 'column' }}
      >
        <Suspense fallback={pageFallback}>{outlet}</Suspense>
      </motion.div>
    </AnimatePresence>
  );
};

export default AnimatedOutlet;
