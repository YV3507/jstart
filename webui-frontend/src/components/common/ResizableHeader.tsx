// webui-frontend/src/components/common/ResizableHeader.tsx
/**
 * 可拖拽调整列宽的表头单元格组件。
 *
 * 配合 Ant Design Table 的 `components.header.cell` 使用，
 * 拖拽手柄（右侧细线）的样式定义在 global.css 中的 `.resize-handle`。
 *
 * 使用方式：
 *   const columns = [{
 *     title: ({ showSorterTooltip, ...rest }) => (
 *       <ResizableHeader colKey="time" width={100} onResize={handleResize} showHandle>
 *         时间
 *       </ResizableHeader>
 *     ),
 *     onHeaderCell: () => ({ width: columnWidths.time }),
 *     ...
 *   }];
 *
 * @remarks 拖拽过程中会临时修改对应 <col> 元素的 width 样式以实现实时预览，
 * 拖拽结束后调用 onResize 回调持久化列宽。
 */

import React, { useCallback, useRef } from 'react';

/** ResizableHeader 组件 Props */
interface ResizableHeaderProps {
  /** 列标识 key，用于关联对应的 <col> 元素（data-colkey 属性） */
  colKey: string;
  /** 当前列宽度（像素），作为拖拽起始值 */
  width: number;
  /** 宽度变化回调，拖拽结束时调用 */
  onResize: (key: string, newWidth: number) => void;
  /** 是否显示拖拽手柄 */
  showHandle: boolean;
  /** 文本对齐方式 */
  align?: 'left' | 'center' | 'right';
  /** 子节点（列标题文本） */
  children: React.ReactNode;
}

const ResizableHeader: React.FC<ResizableHeaderProps> = ({
  colKey,
  width,
  onResize,
  showHandle,
  align = 'left',  // 默认左对齐
  children,
}) => {
  const handleRef = useRef<HTMLDivElement>(null);

  const onMouseDown = useCallback(
    (e: React.MouseEvent) => {
      if (!showHandle) return;
      e.preventDefault();
      e.stopPropagation();

      const startX = e.clientX;
      const startWidth = width;
      const handle = handleRef.current;
      handle?.classList.add('dragging');
      document.body.classList.add('resizing');

      const table = handle?.closest('table');
      const col = table?.querySelector(`col[data-colkey="${colKey}"]`) as HTMLElement | null;

      const onMouseMove = (moveEvent: MouseEvent) => {
        const delta = moveEvent.clientX - startX;
        let newWidth = startWidth + delta;
        if (newWidth < 50) newWidth = 50;
        if (col) {
          col.style.width = `${newWidth}px`;
        }
      };

      const onMouseUp = () => {
        window.removeEventListener('mousemove', onMouseMove);
        window.removeEventListener('mouseup', onMouseUp);
        handle?.classList.remove('dragging');
        document.body.classList.remove('resizing');

        const finalWidth = col ? parseInt(col.style.width, 10) || startWidth : startWidth;
        onResize(colKey, finalWidth);
      };

      window.addEventListener('mousemove', onMouseMove);
      window.addEventListener('mouseup', onMouseUp);
    },
    [colKey, width, onResize, showHandle]
  );

  return (
    <th style={{ position: 'relative', textAlign: align }}>
      <span>{children}</span>
      {showHandle && (
        <div ref={handleRef} className="resize-handle" onMouseDown={onMouseDown} />
      )}
    </th>
  );
};

export default ResizableHeader;