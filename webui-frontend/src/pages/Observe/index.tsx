// webui-frontend/src/pages/Observe/index.tsx
/**
 * Agent 运行观测面板。
 *
 * 功能：
 *  - 聚合 logs/agent.log：会话数、回复/沉默/兜底、错误、延迟、token、工具调用
 *  - 时间趋势用 CSS 柱状条展示（项目未引入图表库）
 *  - 工具使用、会话排行、最近会话表格
 *  - 支持 1h / 24h / 7d 窗口切换与手动刷新（30s 自动刷新）
 *
 * 数据源：GET /api/agent/stats（webui/api/agent_stats.py）
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  App,
  Card,
  Col,
  Empty,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd';
import {
  ApiOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ExperimentOutlined,
  MessageOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { getAgentStats } from '@shared/services/agent';
import type {
  AgentConversation,
  AgentRunSummary,
  AgentStats,
  AgentToolUsage,
} from '@shared/types';

const { Text } = Typography;

const WINDOWS = [
  { value: 60, label: '近 1 小时' },
  { value: 1440, label: '近 24 小时' },
  { value: 10080, label: '近 7 天' },
];

/** 状态 → Tag 颜色 */
const STATUS_COLOR: Record<string, string> = {
  replied: 'green',
  silent: 'default',
  error: 'red',
  timeout: 'orange',
  cancelled: 'gold',
  aborted: 'volcano',
  running: 'blue',
};

/** 状态 → 中文说明 */
const STATUS_TEXT: Record<string, string> = {
  replied: '已回复',
  silent: '沉默',
  error: '异常',
  timeout: '超时',
  cancelled: '取消',
  aborted: '中断',
  running: '进行中',
};

const StatCard: React.FC<{
  title: string;
  value: number | string;
  suffix?: string;
  icon: React.ReactNode;
  color: string;
  hint?: string;
}> = ({ title, value, suffix, icon, color, hint }) => (
  <Card size="small" styles={{ body: { padding: 16 } }}>
    <Statistic
      title={
        <Space size={6}>
          <span style={{ color }}>{icon}</span>
          <span>{title}</span>
        </Space>
      }
      value={value}
      suffix={suffix}
    />
    {hint ? (
      <Text type="secondary" style={{ fontSize: 12 }}>
        {hint}
      </Text>
    ) : null}
  </Card>
);

const Observe: React.FC = () => {
  const { message } = App.useApp();
  const [windowMinutes, setWindowMinutes] = useState(1440);
  const [stats, setStats] = useState<AgentStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await getAgentStats({
        window_minutes: windowMinutes,
        conversations: 10,
        recent: 20,
      });
      setStats(data);
      setError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : '加载观测数据失败';
      setError(msg);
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

  useEffect(() => {
    if (error) {
      message.error(error);
    }
  }, [error, message]);

  const totals = stats?.totals;
  const latency = stats?.latency_ms;
  const tokens = stats?.tokens;

  // 趋势柱状图：取会话数作为主柱高，按最大值归一化
  const hourly = stats?.hourly ?? [];
  const maxSessions = Math.max(1, ...hourly.map((p) => p.sessions));

  const toolColumns = [
    { title: '工具', dataIndex: 'name', key: 'name' },
    {
      title: '调用次数',
      dataIndex: 'count',
      key: 'count',
      width: 110,
      sorter: (a: AgentToolUsage, b: AgentToolUsage) => a.count - b.count,
    },
    {
      title: '失败',
      dataIndex: 'failures',
      key: 'failures',
      width: 80,
      render: (value: number) =>
        value > 0 ? <Tag color="red">{value}</Tag> : <Tag color="green">0</Tag>,
    },
  ];

  const conversationColumns = [
    { title: '会话', dataIndex: 'conversation_id', key: 'conversation_id', ellipsis: true },
    { title: '平台', dataIndex: 'platform', key: 'platform', width: 100 },
    { title: '用户', dataIndex: 'user', key: 'user', width: 120, ellipsis: true },
    { title: '运行', dataIndex: 'runs', key: 'runs', width: 80 },
    { title: '回复', dataIndex: 'replies', key: 'replies', width: 80 },
    { title: '兜底', dataIndex: 'fallbacks', key: 'fallbacks', width: 80 },
    { title: '最近时间', dataIndex: 'last_ts', key: 'last_ts', width: 160 },
    {
      title: '最近内容',
      dataIndex: 'last_text',
      key: 'last_text',
      ellipsis: true,
    },
  ];

  const recentColumns = [
    { title: '时间', dataIndex: 'ts', key: 'ts', width: 160 },
    { title: '会话', dataIndex: 'conversation_id', key: 'conversation_id', ellipsis: true },
    { title: '平台', dataIndex: 'platform', key: 'platform', width: 90 },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 90,
      render: (value: string) => (
        <Tag color={STATUS_COLOR[value] ?? 'default'}>{STATUS_TEXT[value] ?? value}</Tag>
      ),
    },
    {
      title: '耗时',
      dataIndex: 'duration_ms',
      key: 'duration_ms',
      width: 100,
      render: (value: number | null) =>
        value == null ? '-' : `${(value / 1000).toFixed(1)}s`,
    },
    { title: 'LLM', dataIndex: 'llm_calls', key: 'llm_calls', width: 70 },
    { title: '工具', dataIndex: 'tool_calls', key: 'tool_calls', width: 70 },
    {
      title: '兜底',
      dataIndex: 'fallback',
      key: 'fallback',
      width: 70,
      render: (value: boolean) =>
        value ? <Tag color="orange">是</Tag> : <Tag color="default">否</Tag>,
    },
    { title: '内容', dataIndex: 'text', key: 'text', ellipsis: true },
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, height: '100%' }}>
      <Card size="small">
        <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space wrap>
            <Select
              value={windowMinutes}
              onChange={setWindowMinutes}
              options={WINDOWS}
              style={{ width: 140 }}
            />
            <Text type="secondary" style={{ fontSize: 12 }}>
              {stats?.generated_at ? `更新于 ${stats.generated_at}` : ''}
              {stats?.last_event_ts ? ` · 最后事件 ${stats.last_event_ts}` : ''}
            </Text>
          </Space>
          <Space>
            <Text type="secondary" style={{ fontSize: 12 }}>
              数据源：logs/agent.log
            </Text>
            <a onClick={() => void load()}>
              <ReloadOutlined /> 刷新
            </a>
          </Space>
        </Space>
      </Card>

      {loading && !stats ? (
        <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />
      ) : stats && !stats.log_available ? (
        <Card>
          <Empty description="尚未生成运行追踪日志（logs/agent.log）——产生一次 Agent 回复后再刷新" />
        </Card>
      ) : (
        <>
          <Row gutter={[12, 12]}>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="会话数"
                value={totals?.runs ?? 0}
                icon={<MessageOutlined />}
                color="#1677ff"
                hint={`活跃会话 ${totals?.conversations ?? 0}`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="已回复"
                value={totals?.replied ?? 0}
                icon={<CheckCircleOutlined />}
                color="#52c41a"
                hint={`回复成功 ${totals?.reply_sent ?? 0}`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="沉默"
                value={totals?.silent ?? 0}
                icon={<ClockCircleOutlined />}
                color="#8c8c8c"
                hint={`兜底直发 ${totals?.fallbacks ?? 0}`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="异常"
                value={totals?.errors ?? 0}
                icon={<WarningOutlined />}
                color="#ff4d4f"
                hint={`LLM 错误 ${totals?.llm_errors ?? 0}`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="平均耗时"
                value={latency?.run_avg ? (latency.run_avg / 1000).toFixed(1) : '0'}
                suffix="s"
                icon={<ClockCircleOutlined />}
                color="#722ed1"
                hint={`P95 ${latency?.run_p95 ? (latency.run_p95 / 1000).toFixed(1) : '0'}s`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="token 用量"
                value={tokens?.total ?? 0}
                icon={<ThunderboltOutlined />}
                color="#fa8c16"
                hint={`平均每次 ${tokens?.avg_per_run ?? 0}`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="LLM 调用"
                value={totals?.llm_calls ?? 0}
                icon={<ApiOutlined />}
                color="#13c2c2"
                hint={`P95 ${latency?.llm_p95 ? (latency.llm_p95 / 1000).toFixed(1) : '0'}s`}
              />
            </Col>
            <Col xs={12} md={8} xl={4}>
              <StatCard
                title="工具调用"
                value={totals?.tool_calls ?? 0}
                icon={<ExperimentOutlined />}
                color="#eb2f96"
                hint={`审核拦截 ${totals?.reply_audit_blocked ?? 0}`}
              />
            </Col>
          </Row>

          <Card size="small" title="时间趋势（会话 / 回复 / LLM 调用）">
            {hourly.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
            ) : (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-end',
                  gap: 4,
                  height: 140,
                  overflowX: 'auto',
                  paddingTop: 8,
                }}
              >
                {hourly.map((point) => {
                  const height = Math.max(2, (point.sessions / maxSessions) * 110);
                  return (
                    <div
                      key={point.start}
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        minWidth: 28,
                        flex: '0 0 auto',
                      }}
                      title={`${point.start} 会话 ${point.sessions} / 回复 ${point.replies} / LLM ${point.llm_calls}`}
                    >
                      <div
                        style={{
                          width: 14,
                          height,
                          background:
                            point.replies > 0 ? '#52c41a' : '#1677ff',
                          opacity: point.sessions > 0 ? 1 : 0.25,
                          borderRadius: 3,
                        }}
                      />
                      <Text type="secondary" style={{ fontSize: 10, whiteSpace: 'nowrap' }}>
                        {point.start.slice(6)}
                      </Text>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <Row gutter={[16, 16]}>
            <Col xs={24} xl={10}>
              <Card size="small" title="工具使用">
                <Table
                  size="small"
                  rowKey="name"
                  pagination={false}
                  dataSource={stats?.tools ?? []}
                  columns={toolColumns}
                  locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> }}
                />
              </Card>
            </Col>
            <Col xs={24} xl={14}>
              <Card size="small" title="会话排行">
                <Table
                  size="small"
                  rowKey="conversation_id"
                  pagination={false}
                  scroll={{ x: 720 }}
                  dataSource={(stats?.conversations ?? []) as AgentConversation[]}
                  columns={conversationColumns}
                  locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> }}
                />
              </Card>
            </Col>
          </Row>

          <Card size="small" title="最近会话">
            <Table
              size="small"
              rowKey="trace_id"
              pagination={{ pageSize: 10, size: 'small' }}
              scroll={{ x: 960 }}
              dataSource={(stats?.recent ?? []) as AgentRunSummary[]}
              columns={recentColumns}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} /> }}
            />
          </Card>
        </>
      )}
    </div>
  );
};

export default Observe;
