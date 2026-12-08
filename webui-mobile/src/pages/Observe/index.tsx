// webui-mobile/src/pages/Observe/index.tsx
/**
 * Agent 运行观测（移动端版）
 * - 窗口切换（1h / 24h / 7d）
 * - 统计卡：会话 / 已回复 / 沉默 / 异常 / 平均耗时 / token / 工具调用
 * - 时间趋势（会话柱状）、工具使用、会话排行、最近会话
 *
 * 数据源：GET /api/agent/stats
 */

import React, { useCallback, useEffect, useState } from 'react';
import { Card, Empty, List, Selector, SpinLoading, Tag } from 'antd-mobile';
import { getAgentStats } from '@shared/services/agent';
import type { AgentStats } from '@shared/types';

const WINDOWS = [
  { label: '1 小时', value: 60 },
  { label: '24 小时', value: 1440 },
  { label: '7 天', value: 10080 },
];

const STATUS_COLOR: Record<string, string> = {
  replied: 'success',
  silent: 'default',
  error: 'danger',
  timeout: 'warning',
  cancelled: 'warning',
  aborted: 'danger',
};

const STATUS_TEXT: Record<string, string> = {
  replied: '已回复',
  silent: '沉默',
  error: '异常',
  timeout: '超时',
  cancelled: '取消',
  aborted: '中断',
};

const StatItem: React.FC<{ label: string; value: React.ReactNode; hint?: string }> = ({
  label,
  value,
  hint,
}) => (
  <div style={{ minWidth: '30%', flex: '1 1 30%', padding: '6px 4px' }}>
    <div style={{ fontSize: 12, color: '#888' }}>{label}</div>
    <div style={{ fontSize: 18, fontWeight: 600 }}>{value}</div>
    {hint ? <div style={{ fontSize: 11, color: '#aaa' }}>{hint}</div> : null}
  </div>
);

const Observe: React.FC = () => {
  const [windowMinutes, setWindowMinutes] = useState(1440);
  const [stats, setStats] = useState<AgentStats | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await getAgentStats({
        window_minutes: windowMinutes,
        conversations: 10,
        recent: 30,
      });
      setStats(data);
    } catch {
      // 加载失败保留旧数据，用户可切换窗口重试
    } finally {
      setLoading(false);
    }
  }, [windowMinutes]);

  useEffect(() => {
    setLoading(true);
    void load();
    const timer = setInterval(() => void load(), 30000);
    return () => clearInterval(timer);
  }, [load]);

  const totals = stats?.totals;
  const latency = stats?.latency_ms;
  const hourly = stats?.hourly ?? [];
  const maxSessions = Math.max(1, ...hourly.map((point) => point.sessions));

  return (
    <div className="page-container" style={{ paddingBottom: 24 }}>
      <Selector
        options={WINDOWS}
        value={[windowMinutes]}
        onChange={(value) => {
          if (value[0] != null) setWindowMinutes(Number(value[0]));
        }}
        style={{ marginBottom: 12 }}
      />

      {loading && !stats ? (
        <div style={{ textAlign: 'center', padding: 48 }}>
          <SpinLoading style={{ '--size': '32px' }} />
        </div>
      ) : !stats?.log_available ? (
        <Card>
          <div style={{ padding: 16, color: '#888', textAlign: 'center' }}>
            尚未生成运行追踪日志（logs/agent.log）
          </div>
        </Card>
      ) : (
        <>
          <Card style={{ marginBottom: 12 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap' }}>
              <StatItem label="会话数" value={totals?.runs ?? 0} hint={`活跃 ${totals?.conversations ?? 0}`} />
              <StatItem label="已回复" value={totals?.replied ?? 0} hint={`成功 ${totals?.reply_sent ?? 0}`} />
              <StatItem label="沉默" value={totals?.silent ?? 0} hint={`兜底 ${totals?.fallbacks ?? 0}`} />
              <StatItem label="异常" value={totals?.errors ?? 0} hint={`LLM 错误 ${totals?.llm_errors ?? 0}`} />
              <StatItem
                label="平均耗时"
                value={`${((latency?.run_avg ?? 0) / 1000).toFixed(1)}s`}
                hint={`P95 ${((latency?.run_p95 ?? 0) / 1000).toFixed(1)}s`}
              />
              <StatItem
                label="token"
                value={stats.tokens.total ?? 0}
                hint={`LLM ${totals?.llm_calls ?? 0} 次`}
              />
              <StatItem
                label="工具调用"
                value={totals?.tool_calls ?? 0}
                hint={`审核拦截 ${totals?.reply_audit_blocked ?? 0}`}
              />
            </div>
            <div style={{ fontSize: 11, color: '#aaa', textAlign: 'right', marginTop: 8 }}>
              {stats.generated_at ? `更新于 ${stats.generated_at}` : ''}
              {stats.last_event_ts ? ` · 最后事件 ${stats.last_event_ts}` : ''}
            </div>
          </Card>

          <Card title="时间趋势（会话 / 回复 / LLM 调用）" style={{ marginBottom: 12 }}>
            {hourly.length === 0 ? (
              <Empty description="暂无趋势数据" />
            ) : (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  gap: 4,
                  height: 130,
                  overflowX: 'auto',
                  paddingTop: 8,
                }}
              >
                {hourly.map((point) => (
                  <div
                    key={point.start}
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      minWidth: 26,
                      flex: '0 0 auto',
                    }}
                    title={`${point.start} 会话 ${point.sessions} / 回复 ${point.replies} / LLM ${point.llm_calls}`}
                  >
                    <div
                      style={{
                        width: 12,
                        height: Math.max(2, (point.sessions / maxSessions) * 90),
                        background: point.replies > 0 ? '#52c41a' : '#1677ff',
                        opacity: point.sessions > 0 ? 1 : 0.25,
                        borderRadius: 3,
                      }}
                    />
                    <div style={{ fontSize: 10, color: '#999', whiteSpace: 'nowrap' }}>
                      {point.start.slice(6)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="工具使用" style={{ marginBottom: 12 }}>
            {(stats.tools ?? []).length === 0 ? (
              <Empty description="暂无工具调用" />
            ) : (
              <List>
                {(stats.tools ?? []).map((tool) => (
                  <List.Item
                    key={tool.name}
                    extra={`${tool.count} 次`}
                    description={tool.failures > 0 ? `失败 ${tool.failures} 次` : '无失败'}
                  >
                    {tool.name}
                  </List.Item>
                ))}
              </List>
            )}
          </Card>

          <Card title="会话排行" style={{ marginBottom: 12 }}>
            {(stats.conversations ?? []).length === 0 ? (
              <Empty description="暂无会话数据" />
            ) : (
              <List>
                {(stats.conversations ?? []).map((conv) => (
                  <List.Item
                    key={conv.conversation_id}
                    description={`${conv.platform} · 运行 ${conv.runs} / 回复 ${conv.replies} / 兜底 ${conv.fallbacks}`}
                    extra={conv.last_ts ? conv.last_ts.slice(5, 16) : undefined}
                  >
                    <div
                      style={{
                        fontSize: 13,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {conv.last_text || conv.conversation_id}
                    </div>
                  </List.Item>
                ))}
              </List>
            )}
          </Card>

          <Card title="最近会话">
            <List>
              {(stats.recent ?? []).map((run) => (
                <List.Item
                  key={run.trace_id}
                  description={
                    <span style={{ fontSize: 12 }}>
                      {run.ts} · {run.conversation_id}
                    </span>
                  }
                  extra={
                    run.duration_ms == null
                      ? undefined
                      : `${(run.duration_ms / 1000).toFixed(1)}s`
                  }
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Tag color={STATUS_COLOR[run.status] ?? 'default'} fill="outline">
                      {STATUS_TEXT[run.status] ?? run.status}
                    </Tag>
                    {run.fallback ? (
                      <Tag color="warning" fill="outline">
                        兜底
                      </Tag>
                    ) : null}
                    <span
                      style={{
                        fontSize: 13,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {run.text || '-'}
                    </span>
                  </div>
                </List.Item>
              ))}
              {(stats.recent ?? []).length === 0 ? (
                <List.Item>暂无会话记录</List.Item>
              ) : null}
            </List>
          </Card>
        </>
      )}
    </div>
  );
};

export default Observe;
