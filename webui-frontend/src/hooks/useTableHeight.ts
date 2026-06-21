// src/hooks/useTableHeight.ts
// 自适应表格滚动高度 Hook
// - 监听容器高度变化，动态计算表头高度，返回可用的 scroll.y

import { useState, useEffect, useRef } from 'react';

interface UseTableHeightOptions {
  /** 表格数据加载状态，用于延迟测量表头高度 */
  loading: boolean;
  /** 数据变化时重新测量表头高度的依赖项 */
  deps?: React.DependencyList;
}

export const useTableHeight = (options: UseTableHeightOptions) => {
  const { loading, deps = [] } = options;
  const [containerHeight, setContainerHeight] = useState<number>(400);
  const [headerHeight, setHeaderHeight] = useState<number>(0);
  const tableWrapperRef = useRef<HTMLDivElement>(null);

  // 监听表格容器高度变化
  useEffect(() => {
    const container = tableWrapperRef.current;
    if (!container) return;
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        const height = entry.contentRect.height;
        if (height > 0) setContainerHeight(height);
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  // 测量表头高度（需要等待渲染完成）
  useEffect(() => {
    if (!loading && tableWrapperRef.current) {
      const timer = setTimeout(() => {
        const thead = tableWrapperRef.current?.querySelector('.ant-table-thead');
        if (thead) {
          setHeaderHeight(thead.getBoundingClientRect().height);
        }
      }, 0);
      return () => clearTimeout(timer);
    }
  }, [loading, tableWrapperRef, ...deps]);

  const scrollY = Math.max(containerHeight - headerHeight, 100);
  return { tableWrapperRef, scrollY };
};