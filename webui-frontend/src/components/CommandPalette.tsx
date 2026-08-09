// webui-frontend/src/components/CommandPalette.tsx
/**
 * 命令面板（Ctrl/Cmd+K 快速导航）
 * - 参考 NapCat command_palette.tsx 的交互模型：
 *   模糊搜索（id/title/subtitle/group）、path 前缀命中优先、↑↓ 导航、Enter 执行、Esc 关闭
 * - AntD 复刻：Modal + Input + 自绘结果列表，无额外组件库依赖
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Modal, Input, Empty } from 'antd';
import type { InputRef } from 'antd';
import { SearchOutlined, EnterOutlined } from '@ant-design/icons';

export interface CommandItem {
  /** 唯一标识（导航场景为路由 path） */
  id: string;
  title: string;
  subtitle?: string;
  group?: string;
}

interface CommandPaletteProps {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  commands: CommandItem[];
  onExecute: (commandId: string) => void;
}

const CommandPalette: React.FC<CommandPaletteProps> = ({
  isOpen,
  onOpenChange,
  commands,
  onExecute,
}) => {
  const inputRef = useRef<InputRef>(null);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);

  // 打开时重置查询并聚焦（等待 Modal 动画挂载）
  useEffect(() => {
    if (!isOpen) return;
    setQuery('');
    setActiveIndex(0);
    const t = window.setTimeout(() => inputRef.current?.focus(), 50);
    return () => window.clearTimeout(t);
  }, [isOpen]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = !q
      ? commands
      : commands.filter((c) => {
          const hay = `${c.id} ${c.title} ${c.subtitle ?? ''} ${c.group ?? ''}`.toLowerCase();
          return hay.includes(q);
        });
    // 前缀命中优先，其余保持原序
    if (!q) return list;
    const starts = list.filter((c) => c.id.toLowerCase().startsWith(q));
    const rest = list.filter((c) => !c.id.toLowerCase().startsWith(q));
    return [...starts, ...rest];
  }, [commands, query]);

  useEffect(() => {
    if (activeIndex >= filtered.length) setActiveIndex(0);
  }, [filtered.length, activeIndex]);

  const exec = (idx: number) => {
    const item = filtered[idx];
    if (!item) return;
    onExecute(item.id);
    onOpenChange(false);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, Math.max(0, filtered.length - 1)));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      // 显式传入当前索引：active 来自本次渲染闭包，直接执行避免 state 异步更新时序问题
      exec(activeIndex);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onOpenChange(false);
    }
  };

  return (
    <Modal
      open={isOpen}
      onCancel={() => onOpenChange(false)}
      footer={null}
      width={560}
      centered
      styles={{ body: { padding: 12 } }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
        <span style={{ fontSize: 14, fontWeight: 600 }}>命令面板</span>
        <span style={{ fontSize: 12, color: '#999' }}>Ctrl/Cmd + K</span>
      </div>
      <Input
        ref={inputRef}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder="搜索页面或操作…  Enter 执行，Esc 关闭"
        prefix={<SearchOutlined style={{ color: '#999' }} />}
        allowClear
      />
      <div style={{ maxHeight: 420, overflowY: 'auto', marginTop: 8 }}>
        {filtered.length === 0 && (
          <Empty
            description="没有匹配的项"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            style={{ padding: '24px 0' }}
          />
        )}
        {filtered.map((c, idx) => (
          <div
            key={c.id}
            role="button"
            tabIndex={0}
            onClick={() => exec(idx)}
            onMouseEnter={() => setActiveIndex(idx)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '8px 12px',
              borderRadius: 8,
              cursor: 'pointer',
              background: idx === activeIndex ? '#f0f5ff' : 'transparent',
              transition: 'background 0.15s',
            }}
          >
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontSize: 12, fontFamily: 'monospace', color: '#8c8c8c' }}>
                  {c.id}
                </span>
                {c.group && (
                  <span
                    style={{
                      fontSize: 10,
                      padding: '0 6px',
                      borderRadius: 999,
                      background: '#f5f5f5',
                      color: '#8c8c8c',
                    }}
                  >
                    {c.group}
                  </span>
                )}
              </div>
              <div
                style={{
                  fontSize: 14,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {c.title}
              </div>
              {c.subtitle && (
                <div
                  style={{
                    fontSize: 12,
                    color: '#999',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {c.subtitle}
                </div>
              )}
            </div>
            <EnterOutlined style={{ color: '#bbb', flexShrink: 0 }} />
          </div>
        ))}
      </div>
    </Modal>
  );
};

export default CommandPalette;
