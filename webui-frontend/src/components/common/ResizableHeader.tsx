// src/components/ResizableHeader.tsx
// 可拖拽调整列宽的表头单元格
// - 支持通过 align 属性控制文本对齐方式（默认 left）
// - 样式继承 global.css 中 .resize-handle

import React, { useCallback, useRef } from 'react';

interface ResizableHeaderProps {
  colKey: string;
  width: number;
  onResize: (key: string, newWidth: number) => void;
  showHandle: boolean;
  align?: 'left' | 'center' | 'right';  // 新增对齐属性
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