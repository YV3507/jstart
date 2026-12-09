// webui-mobile/src/pages/Logs/index.tsx
/**
 * 实时日志（移动端版）
 * - 数据来自 useStatus Hook，每 10 秒自动刷新（固定最近 200 条）
 * - 正序/倒序切换 + 等级筛选
 */

import React, { useState, useMemo } from 'react';
import { Tag, Button, SpinLoading, Empty } from 'antd-mobile';
import { useStatus } from '../../hooks/useStatus';
import { parseLogLine } from '@shared/utils/logParser';

const LEVEL_COLOR_MAP: Record<string, 'success' | 'danger' | 'warning' | 'primary' | 'default'> = {
  SUCCESS: 'success',
  ERROR: 'danger',
  WARNING: 'warning',
  INFO: 'primary',
  DEBUG: 'default',
  CRITICAL: 'danger',
};

const getLevelColor = (level: string) => LEVEL_COLOR_MAP[level.toUpperCase()] || 'default';

const LEVEL_FILTERS = ['全部', 'SUCCESS', 'ERROR', 'WARNING', 'INFO', 'DEBUG'];

const Logs: React.FC = () => {
  const [order, setOrder] = useState<'asc' | 'desc'>('asc');
  const [levelFilter, setLevelFilter] = useState('全部');

  const { status, loading } = useStatus({ logsLimit: 200 });
  const rawLogs = status?.logs ?? [];

  const logEntries = useMemo(() => {
    const entries = rawLogs.map((line, idx) => parseLogLine(line, idx));
    const filtered =
      levelFilter === '全部'
        ? entries
        : entries.filter((e) => e.level.toUpperCase() === levelFilter);
    return order === 'desc' ? [...filtered].reverse() : filtered;
  }, [rawLogs, order, levelFilter]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 操作栏 */}
      <div style={{ padding: '0 12px 8px', flexShrink: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
          <span style={{ fontSize: 12, color: '#999' }}>
            最近 {Math.min(rawLogs.length, 200)} 条，每 10 秒刷新
          </span>
          <Button
            size="mini"
            color="primary"
            fill="outline"
            onClick={() => setOrder((prev) => (prev === 'asc' ? 'desc' : 'asc'))}
          >
            {order === 'asc' ? '正序 旧→新' : '倒序 新→旧'}
          </Button>
        </div>
        <div style={{ display: 'flex', gap: 6, overflowX: 'auto', paddingBottom: 4 }}>
          {LEVEL_FILTERS.map((lv) => (
            <Tag
              key={lv}
              round
              color={levelFilter === lv ? 'primary' : 'default'}
              fill={levelFilter === lv ? 'solid' : 'outline'}
              onClick={() => setLevelFilter(lv)}
              style={{ padding: '4px 10px', cursor: 'pointer', flexShrink: 0 }}
            >
              {lv}
            </Tag>
          ))}
        </div>
      </div>

      {/* 日志列表 */}
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '0 12px' }}>
        {loading && logEntries.length === 0 ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <SpinLoading />
          </div>
        ) : logEntries.length === 0 ? (
          <Empty description="暂无日志" />
        ) : (
          logEntries.map((entry) => (
            <div
              key={entry.key}
              style={{
                background: '#fff',
                borderRadius: 10,
                padding: '10px 12px',
                marginBottom: 8,
                border: '1px solid #f0f0f0',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                <Tag color={getLevelColor(entry.level)} fill="outline" round style={{ fontSize: 10 }}>
                  {entry.level}
                </Tag>
                <span style={{ fontSize: 11, color: '#666' }}>{entry.time || '--'}</span>
                {entry.source && (
                  <span style={{ fontSize: 11, color: '#999', marginLeft: 'auto' }}>{entry.source}</span>
                )}
              </div>
              <div
                className="mono-text"
                style={{ color: entry.parseError ? '#999' : '#222', lineHeight: 1.5 }}
              >
                {entry.body}
              </div>
            </div>
          ))
        )}
      </div>

      {logEntries.some((e) => e.parseError) && (
        <div style={{ padding: '0 12px 8px', fontSize: 11, color: '#faad14', flexShrink: 0 }}>
          部分日志行无法解析，已按原样显示。
        </div>
      )}
    </div>
  );
};

export default Logs;
