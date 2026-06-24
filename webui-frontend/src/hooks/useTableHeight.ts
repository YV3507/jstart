// webui-frontend/src/hooks/useTableHeight.ts
/**
 * 自适应表格滚动高度 Hook。
 *
 * 监听表格容器高度变化，动态计算表头高度，
 * 返回可用的 `scroll.y` 值供 Ant Design Table 的 `scroll={{ y }}` 使用，
 * 实现表头固定、内容区自适应滚动的效果。
 *
 * 使用方式：
 *   const { tableWrapperRef, scrollY } = useTableHeight({ loading, deps: [data] });
 *   <div ref={tableWrapperRef} style={{ flex: 1 }}>
 *     <Table scroll={{ y: scrollY }} loading={loading} />
 *   </div>
 */

import { useState, useEffect, useRef } from 'react';

/** useTableHeight 参数 */
interface UseTableHeightOptions {
  /** 表格数据加载状态，用于延迟测量表头高度（渲染完成后才测量） */
  loading: boolean;
  /** 数据变化时重新测量表头高度的依赖项（如 dataSource 变化时） */
  deps?: React.DependencyList;
}

/**
 * 自适应表格滚动高度 Hook。
 *
 * @param options - 配置项
 * @param options.loading - 表格加载状态，加载中不测量表头
 * @param options.deps - 重新测量表头的依赖项数组
 * @returns 包含容器 ref 和计算后的 scrollY 值
 */
export const useTableHeight = (options: UseTableHeightOptions) => {
  const { loading, deps = [] } = options;
  const [containerHeight, setContainerHeight] = useState<number>(400);
  const [headerHeight, setHeaderHeight] = useState<number>(0);
  const tableWrapperRef = useRef<HTMLDivElement>(null);

  // 通过 ResizeObserver 监听表格容器高度变化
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

  // 等待数据渲染完成后测量 `.ant-table-thead` 高度
  // 使用 setTimeout(0) 推迟到下一个微任务以获取准确渲染尺寸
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

  // 内容区可用高度 = 容器高度 - 表头高度，最低保底 100px
  const scrollY = Math.max(containerHeight - headerHeight, 100);
  return { tableWrapperRef, scrollY };
};