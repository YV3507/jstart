// webui-frontend/src/pages/Dashboard/index.tsx
/**
 * 机器人状态仪表盘页面。
 *
 * 功能：
 *  - 使用 useStatus Hook 自动轮询获取系统状态
 *  - 展示机器人在线状态、运行时间、记忆条数、当前模型
 *  - CPU / 内存信息（环形进度条）
 *  - 底部使用"一言"组件（Hitokoto）
 *
 * 注意：页面标题由顶栏统一显示，此组件不再重复渲染标题。
 */

import React from 'react';
import { Card, Row, Col, Statistic, Spin, Progress, Descriptions, Tag, App } from 'antd';
import {
  DashboardOutlined,
  RobotOutlined,
  DatabaseOutlined,
  CloudServerOutlined,
  ApiOutlined,
} from '@ant-design/icons';
import { formatUptime } from '@shared/utils/format';
import { useStatus } from '../../hooks/useStatus';
import Hitokoto from '../../components/Hitokoto';

const Dashboard: React.FC = () => {
  const { status, loading, error } = useStatus();
  const { message } = App.useApp();

  React.useEffect(() => {
    if (error) {
      message.error(error);
    }
  }, [error, message]);

  if (loading) {
    return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />;
  }

  const mr = status?.memory_records;
  const protocols = status?.protocols ?? [];
  const onlineProtocols = protocols.filter((item) => item.online).length;
  const enabledProtocols = protocols.filter((item) => item.enabled).length;
  const memStatusItems = mr ? [
    { label: '叙事摘要', on: mr.narrative_summary_enabled },
    { label: '实体提取', on: mr.entity_extraction_enabled },
    { label: '智能搜索', on: mr.enhanced_search_enabled },
    { label: '重排序', on: mr.rerank_enabled },
    { label: '查询改写', on: mr.query_rewrite_enabled },
    { label: '自动备份', on: mr.auto_backup_enabled },
  ] : [];

  return (
    <div>
      {/* 基础信息卡片行 */}
      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={6}>
          <Card>
            <Statistic
              title="机器人状态"
              value={status?.bot_online ? '在线' : '离线'}
              styles={{ content: { color: status?.bot_online ? '#3f8600' : '#cf1322' } }}
              prefix={<RobotOutlined />}
              suffix={
                protocols.length > 0 ? (
                  <span style={{ fontSize: 13, color: '#595959' }}>
                    {onlineProtocols}/{enabledProtocols} 协议
                  </span>
                ) : status?.self_id ? (
                  <span style={{ fontSize: 13, color: '#595959' }}>#{status.self_id}</span>
                ) : undefined
              }
            />
            {protocols.length > 0 && (
              <div style={{ marginTop: 10, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {protocols.map((item) => (
                  <Tag
                    key={item.key}
                    color={item.online ? 'success' : item.enabled ? 'error' : 'default'}
                  >
                    {item.label}
                    {item.online ? ' 在线' : item.enabled ? ' 离线' : ' 未启用'}
                  </Tag>
                ))}
              </div>
            )}
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="运行时间"
              value={formatUptime(status?.uptime)}
              prefix={<DashboardOutlined />}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="当前模型"
              value={status?.llm_model ?? '未知'}
              prefix={<CloudServerOutlined />}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card
            styles={{ body: { padding: '12px 16px' } }}
          >
            <Statistic
              title="外部服务"
              valueRender={() => (
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 4 }}>
                  {status?.external_services ? (
                    Object.keys(status.external_services).length === 0 ? (
                      <span style={{ color: '#888', fontSize: 12 }}>无数据</span>
                    ) : (
                      Object.entries(status.external_services).map(([name, svc]) => {
                        const cfg = {
                          closed: { color: '#52c41a', text: '正常' },
                          open: { color: '#ff4d4f', text: '熔断' },
                          half_open: { color: '#faad14', text: '探测' },
                        }[svc.state] || { color: '#d9d9d9', text: svc.state };
                        return (
                          <Tag key={name} color={cfg.color} style={{ margin: 0 }}>
                            {name}: {cfg.text}
                          </Tag>
                        );
                      })
                    )
                  ) : (
                    <span style={{ color: '#faad14', fontSize: 12 }}>未就绪</span>
                  )}
                </div>
              )}
              prefix={<ApiOutlined />}
            />
          </Card>
        </Col>
      </Row>

      {/* 记忆健康度卡片 */}
      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={24}>
          <Card
            title={
              <span>
                <DatabaseOutlined style={{ marginRight: 8 }} />
                记忆健康度
              </span>
            }
            size="small"
            styles={{ body: { padding: '16px 24px' } }}
          >
            {!mr ? (
              <span style={{ color: '#888', fontSize: 13 }}>记忆服务未就绪</span>
            ) : (
              <Row gutter={16} align="middle">
                <Col xs={24} sm={12} md={5} style={{ textAlign: 'center', borderRight: '1px solid #f0f0f0' }}>
                  <Statistic
                    title="索引数"
                    value={mr.total_indexed}
                    suffix={
                      <Tag color={mr.backend === 'file' ? 'blue' : 'purple'} style={{ marginLeft: 8 }}>
                        {mr.backend === 'file' ? '文件' : 'ChromaDB'}
                      </Tag>
                    }
                    valueStyle={{ fontSize: 24 }}
                  />
                </Col>
                <Col xs={24} sm={12} md={5} style={{ textAlign: 'center', borderRight: '1px solid #f0f0f0' }}>
                  <Statistic
                    title="数据库大小"
                    value={(mr.fts5_db_size_mb ?? 0).toFixed(1)}
                    suffix="MB"
                    valueStyle={{ fontSize: 24 }}
                  />
                </Col>
                <Col xs={24} sm={12} md={4} style={{ textAlign: 'center', borderRight: '1px solid #f0f0f0' }}>
                  <Statistic
                    title="知识图谱"
                    value={`${mr.entity_count} / ${mr.relation_count}`}
                    suffix={<span style={{ fontSize: 12 }}>实体/关系</span>}
                    valueStyle={{ fontSize: 20 }}
                  />
                </Col>
                <Col xs={24} sm={12} md={4} style={{ textAlign: 'center', borderRight: '1px solid #f0f0f0' }}>
                  <Statistic
                    title="缓冲事实"
                    value={mr.recent_facts_buffered}
                    suffix={<span style={{ fontSize: 12 }}>条</span>}
                    valueStyle={{ fontSize: 24 }}
                  />
                </Col>
                <Col xs={24} sm={12} md={6} style={{ textAlign: 'center' }}>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 3, alignItems: 'center' }}>
                    {memStatusItems.map(item => (
                      <span key={item.label} style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 4 }}>
                        <span style={{
                          width: 8, height: 8, borderRadius: '50%',
                          background: item.on ? '#52c41a' : '#d9d9d9',
                          display: 'inline-block',
                        }} />
                        {item.label}
                        <span style={{ color: item.on ? '#52c41a' : '#bbb' }}>
                          {item.on ? '已开启' : '已关闭'}
                        </span>
                      </span>
                    ))}
                  </div>
                </Col>
              </Row>
            )}
          </Card>
        </Col>
      </Row>

      {/* CPU / 内存信息行 */}
      <Row gutter={16} style={{ marginBottom: 24 }}>
        <Col span={12}>
          <Card title="CPU 信息" variant="outlined">
            <Row gutter={16}>
              <Col span={12}>
                <Descriptions column={1} size="small">
                  <Descriptions.Item label="型号">{status?.cpu?.model ?? '未知'}</Descriptions.Item>
                  <Descriptions.Item label="内核数">
                    {status?.cpu
                      ? `${status.cpu.cores} (逻辑) / ${status.cpu.physical_cores} (物理)`
                      : '未知'}
                  </Descriptions.Item>
                  <Descriptions.Item label="主频">
                    {status?.cpu?.max_freq_mhz ? `${status.cpu.max_freq_mhz} MHz` : '未知'}
                  </Descriptions.Item>
                </Descriptions>
              </Col>
              <Col span={12} style={{ textAlign: 'center' }}>
                <Progress
                  type="circle"
                  percent={status?.cpu?.percent ?? 0}
                  format={(percent) => `${percent}%`}
                  size={120}
                  strokeColor="#1890ff"
                />
                <div style={{ marginTop: 8 }}>使用率</div>
              </Col>
            </Row>
          </Card>
        </Col>
        <Col span={12}>
          <Card title="内存信息" variant="outlined">
            <Row gutter={16}>
              <Col span={12}>
                <Descriptions column={1} size="small">
                  <Descriptions.Item label="总量">{status?.memory?.total_gb ?? 0} GB</Descriptions.Item>
                  <Descriptions.Item label="已用">{status?.memory?.used_gb ?? 0} GB</Descriptions.Item>
                  <Descriptions.Item label="可用">{status?.memory?.available_gb ?? 0} GB</Descriptions.Item>
                </Descriptions>
              </Col>
              <Col span={12} style={{ textAlign: 'center' }}>
                <Progress
                  type="circle"
                  percent={status?.memory?.percent ?? 0}
                  format={(percent) => `${percent}%`}
                  size={120}
                  strokeColor="#52c41a"
                />
                <div style={{ marginTop: 8 }}>使用率</div>
              </Col>
            </Row>
          </Card>
        </Col>
      </Row>

      {/* 一言组件 */}
      <Hitokoto />
    </div>
  );
};

export default Dashboard;