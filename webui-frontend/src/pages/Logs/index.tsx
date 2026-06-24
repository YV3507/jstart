// webui-frontend/src/pages/Logs/index.tsx
/**
 * 实时日志页面。
 *
 * 功能：
 *  - 数据来源于 useStatus Hook，每 10 秒自动刷新，固定获取最近 200 条
 *  - 支持正序/倒序切换
 *  - 使用 ResizableHeader 组件实现列宽拖拽调整
 *  - 日志解析使用 logParser 工具
 *
 * 安全约束：不提供"加载全部"功能，强制最小 logsLimit=200 以保护服务器资源。
 */

import React, { useState, useMemo, useCallback } from 'react';
import { Tag, Typography, Button, Popover, Checkbox, Space, Spin } from 'antd';
import {
  SettingOutlined,
  ArrowUpOutlined,
  ArrowDownOutlined,
} from '@ant-design/icons';
import { useStatus } from '../../hooks/useStatus';
import ResizableHeader from '../../components/common/ResizableHeader';
import { parseLogLine } from '../../utils/logParser';
import type { LogEntry } from '../../utils/logParser';

const { Text } = Typography;

// ---------- 等级颜色映射 ----------
const LEVEL_COLOR_MAP: Record<string, string> = {
  SUCCESS: 'green',
  ERROR: 'red',
  WARNING: 'orange',
  INFO: 'blue',
  DEBUG: 'default',
  CRITICAL: 'magenta',
};
const getLevelColor = (level: string) => LEVEL_COLOR_MAP[level.toUpperCase()] || 'default';

// ---------- 默认列宽 ----------
const DEFAULT_WIDTHS = {
  time: 55,
  level: 50,
  source: 50,
  body: 500,
};

const ALL_COLUMNS = [
  { key: 'time', title: '时间', align: 'center' as const },
  { key: 'level', title: '等级', align: 'center' as const },
  { key: 'source', title: '来源', align: 'center' as const },
  { key: 'body', title: '主体', align: 'left' as const },
];

const Logs: React.FC = () => {
  const [columnWidths, setColumnWidths] = useState(DEFAULT_WIDTHS);
  const [visible, setVisible] = useState<string[]>(ALL_COLUMNS.map(c => c.key));
  const [order, setOrder] = useState<'asc' | 'desc'>('asc');

  // 固定获取最近 200 条日志
  const { status, loading } = useStatus({ logsLimit: 200 });

  const rawLogs = status?.logs ?? [];

  // 根据顺序展示
  const logEntries = useMemo(() => {
    const entries = rawLogs.map((line, idx) => parseLogLine(line, idx));
    return order === 'desc' ? [...entries].reverse() : entries;
  }, [rawLogs, order]);

  const handleResize = useCallback((key: string, newWidth: number) => {
    setColumnWidths(prev => ({ ...prev, [key]: newWidth }));
  }, []);

  const toggleVisible = useCallback((vals: string[]) => setVisible(vals), []);
  const toggleOrder = useCallback(() => {
    setOrder(prev => (prev === 'asc' ? 'desc' : 'asc'));
  }, []);

  const renderCell = (colKey: string, entry: LogEntry) => {
    switch (colKey) {
      case 'time':
        return <Text code style={{ fontSize: 12, color: '#666' }}>{entry.time || '--'}</Text>;
      case 'level':
        return <Tag color={getLevelColor(entry.level)} style={{ fontSize: 12 }}>{entry.level}</Tag>;
      case 'source':
        return (
          <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
            <Text style={{ fontSize: 12, fontWeight: 500, color: '#333' }}>{entry.source || '--'}</Text>
          </div>
        );
      case 'body':
        return (
          <Text style={{ fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-all', color: entry.parseError ? '#999' : '#222' }}>
            {entry.body}
          </Text>
        );
      default:
        return null;
    }
  };

  const getAlignment = (key: string) => ALL_COLUMNS.find(c => c.key === key)?.align ?? 'left';

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* 操作栏 */}
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        marginBottom: 16,
        flexShrink: 0
      }}>
        <Space>
          <Text type="secondary">
            最近 {Math.min(rawLogs.length, 200)} 条日志，每 10 秒刷新
          </Text>
          <Button
            icon={order === 'asc' ? <ArrowUpOutlined /> : <ArrowDownOutlined />}
            onClick={toggleOrder}
            size="small"
          >
            {order === 'asc' ? '正序（旧→新）' : '倒序（新→旧）'}
          </Button>
        </Space>
        <Popover
          content={<Checkbox.Group value={visible} onChange={toggleVisible} options={ALL_COLUMNS.map(c => ({ label: c.title, value: c.key }))} />}
          title="选择显示的列"
          trigger="click"
          placement="bottomRight"
        >
          <Button icon={<SettingOutlined />}>列设置</Button>
        </Popover>
      </div>

      {/* 表格容器 */}
      <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }} className="logs-table-wrapper">
        {loading && logEntries.length === 0 ? (
          <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100%' }}>
            <Spin />
          </div>
        ) : (
          <table className="logs-table">
            <colgroup>
              {visible.map(key => (
                <col key={key} data-colkey={key} style={{ width: columnWidths[key as keyof typeof columnWidths] }} />
              ))}
            </colgroup>
            <thead>
              <tr>
                {visible.map((key, index) => {
                  const isLast = index === visible.length - 1;
                  return (
                    <ResizableHeader
                      key={key}
                      colKey={key}
                      width={columnWidths[key as keyof typeof columnWidths]}
                      onResize={handleResize}
                      showHandle={!isLast}
                      align={getAlignment(key)}
                    >
                      {ALL_COLUMNS.find(c => c.key === key)?.title}
                    </ResizableHeader>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {logEntries.length === 0 ? (
                <tr>
                  <td colSpan={visible.length} style={{ textAlign: 'center', color: '#999', padding: 40 }}>
                    暂无日志
                  </td>
                </tr>
              ) : (
                logEntries.map(entry => (
                  <tr key={entry.key}>
                    {visible.map(key => (
                      <td key={key} style={{ textAlign: getAlignment(key) }}>
                        {renderCell(key, entry)}
                      </td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        )}
      </div>

      {logEntries.some(e => e.parseError) && (
        <div style={{ marginTop: 8, flexShrink: 0 }}>
          <Text type="warning" style={{ fontSize: 12 }}>部分日志行无法解析，已显示在“主体”列中。</Text>
        </div>
      )}
    </div>
  );
};

export default Logs;