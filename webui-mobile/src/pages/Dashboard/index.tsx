// webui-mobile/src/pages/Dashboard/index.tsx
/**
 * 机器人状态仪表盘（移动端版）
 * - 自动轮询 /status/ 获取系统状态
 * - 状态摘要、记忆健康度、CPU/内存使用率
 * - 二级功能快捷入口
 */

import React, { useEffect } from 'react';
import { Card, Tag, ProgressCircle, Grid, Toast } from 'antd-mobile';
import { useNavigate } from 'react-router-dom';
import { formatUptime } from '@shared/utils/format';
import { useStatus } from '../../hooks/useStatus';
import Hitokoto from '../../components/Hitokoto';
import VersionCheck from '../../components/VersionCheck';

const Dashboard: React.FC = () => {
  const navigate = useNavigate();
  const { status, error } = useStatus();

  useEffect(() => {
    if (error) {
      Toast.show({ icon: 'fail', content: error });
    }
  }, [error]);

  const mr = status?.memory_records;
  const memFeatures = mr
    ? [
        { label: '叙事摘要', on: mr.narrative_summary_enabled },
        { label: '实体提取', on: mr.entity_extraction_enabled },
        { label: '智能搜索', on: mr.enhanced_search_enabled },
        { label: '重排序', on: mr.rerank_enabled },
        { label: '查询改写', on: mr.query_rewrite_enabled },
        { label: '自动备份', on: mr.auto_backup_enabled },
      ]
    : [];

  const quickEntries = [
    { icon: '🧠', label: '记忆管理', path: '/memory' },
    { icon: '📈', label: '运行观测', path: '/observe' },
    { icon: '🔌', label: '协议监测', path: '/wechat' },
    { icon: '😀', label: '表情映射', path: '/expressions' },
    { icon: '🔗', label: '连接测试', path: '/test' },
  ];

  return (
    <div className="page-container">
      {/* 版本检查（新版本提示） */}
      <VersionCheck />

      {/* 状态摘要 */}
      <Card className="card-gap">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {status?.protocols && status.protocols.length > 0 ? (
            status.protocols.map((item) => (
              <Tag
                key={item.key}
                color={item.online ? 'success' : item.enabled ? 'danger' : 'default'}
                fill="outline"
                round
              >
                {item.label}
                {item.online ? ' 在线' : item.enabled ? ' 离线' : ' 未启用'}
              </Tag>
            ))
          ) : (
            <Tag
              color={status?.bot_online ? 'success' : 'danger'}
              fill="outline"
              round
            >
              {status?.bot_online ? '在线' : '离线'}
            </Tag>
          )}
          <span style={{ fontSize: 13, color: '#999' }}>
            {status?.self_id ? `#${status.self_id}` : '—'}
          </span>
        </div>
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: 12,
            marginTop: 14,
          }}
        >
          <div>
            <div style={{ fontSize: 12, color: '#999' }}>运行时间</div>
            <div style={{ fontSize: 18, fontWeight: 600 }}>
              {formatUptime(status?.uptime)}
            </div>
          </div>
          <div>
            <div style={{ fontSize: 12, color: '#999' }}>当前模型</div>
            <div
              style={{
                fontSize: 15,
                fontWeight: 600,
                wordBreak: 'break-all',
              }}
            >
              {status?.llm_model ?? '未知'}
            </div>
          </div>
        </div>
        {/* 外部服务熔断状态 */}
        {status?.external_services &&
          Object.keys(status.external_services).length > 0 && (
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 6,
                marginTop: 12,
              }}
            >
              {Object.entries(status.external_services).map(([name, svc]) => {
                const cfg = {
                  closed: { color: 'success', text: '正常' },
                  open: { color: 'danger', text: '熔断' },
                  half_open: { color: 'warning', text: '探测' },
                }[svc.state] || { color: 'default', text: svc.state };
                return (
                  <Tag key={name} color={cfg.color as any} fill="outline" round>
                    {name}: {cfg.text}
                  </Tag>
                );
              })}
            </div>
          )}
      </Card>

      {/* 记忆健康度 */}
      <Card title="记忆健康度" className="card-gap">
        {!mr ? (
          <div style={{ color: '#999', fontSize: 13, padding: '8px 0' }}>
            记忆服务未就绪
          </div>
        ) : (
          <>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: '1fr 1fr',
                gap: 12,
              }}
            >
              <div>
                <div style={{ fontSize: 12, color: '#999' }}>
                  索引数
                  <Tag
                    color={mr.backend === 'file' ? 'primary' : 'warning'}
                    fill="outline"
                    style={{ marginLeft: 6 }}
                  >
                    {mr.backend === 'file' ? '文件' : 'ChromaDB'}
                  </Tag>
                </div>
                <div style={{ fontSize: 20, fontWeight: 600 }}>
                  {mr.total_indexed}
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, color: '#999' }}>数据库大小</div>
                <div style={{ fontSize: 20, fontWeight: 600 }}>
                  {(mr.fts5_db_size_mb ?? 0).toFixed(1)}
                  <span style={{ fontSize: 12, color: '#999' }}> MB</span>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, color: '#999' }}>知识图谱</div>
                <div style={{ fontSize: 16, fontWeight: 600 }}>
                  {mr.entity_count} / {mr.relation_count}
                  <span style={{ fontSize: 11, color: '#999' }}> 实体/关系</span>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, color: '#999' }}>缓冲事实</div>
                <div style={{ fontSize: 20, fontWeight: 600 }}>
                  {mr.recent_facts_buffered}
                  <span style={{ fontSize: 12, color: '#999' }}> 条</span>
                </div>
              </div>
            </div>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: '1fr 1fr',
                gap: 6,
                marginTop: 14,
                borderTop: '1px solid #f5f5f5',
                paddingTop: 12,
              }}
            >
              {memFeatures.map((item) => (
                <span
                  key={item.label}
                  style={{
                    fontSize: 12,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                  }}
                >
                  <span
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: '50%',
                      background: item.on ? '#52c41a' : '#d9d9d9',
                      flexShrink: 0,
                    }}
                  />
                  <span style={{ color: '#666' }}>{item.label}</span>
                  <span style={{ color: item.on ? '#52c41a' : '#bbb' }}>
                    {item.on ? '开启' : '关闭'}
                  </span>
                </span>
              ))}
            </div>
          </>
        )}
      </Card>

      {/* CPU / 内存 */}
      <Card className="card-gap">
        <div style={{ display: 'flex', gap: 16 }}>
          <div style={{ flex: 1, textAlign: 'center' }}>
            <ProgressCircle
              percent={status?.cpu?.percent ?? 0}
              style={{ '--size': '72px', '--track-width': '6px', '--fill-color': '#1890ff' }}
            >
              <div style={{ fontSize: 14, fontWeight: 600 }}>
                {status?.cpu?.percent ?? 0}%
              </div>
            </ProgressCircle>
            <div style={{ fontSize: 12, color: '#999', marginTop: 6 }}>CPU 使用率</div>
            <div style={{ fontSize: 11, color: '#bbb', marginTop: 4 }}>
              {status?.cpu?.model?.split(' ').slice(0, 2).join(' ') || '未知'} ·{' '}
              {status?.cpu?.cores ?? '?'} 核
            </div>
          </div>
          <div style={{ flex: 1, textAlign: 'center' }}>
            <ProgressCircle
              percent={status?.memory?.percent ?? 0}
              style={{ '--size': '72px', '--track-width': '6px', '--fill-color': '#52c41a' }}
            >
              <div style={{ fontSize: 14, fontWeight: 600 }}>
                {status?.memory?.percent ?? 0}%
              </div>
            </ProgressCircle>
            <div style={{ fontSize: 12, color: '#999', marginTop: 6 }}>
              内存使用率
            </div>
            <div style={{ fontSize: 11, color: '#bbb', marginTop: 4 }}>
              已用 {(status?.memory?.used_gb ?? 0).toFixed(1)} / 总量{' '}
              {(status?.memory?.total_gb ?? 0).toFixed(1)} GB
            </div>
          </div>
        </div>
      </Card>

      {/* 二级功能快捷入口 */}
      <Card title="更多功能" className="card-gap">
        <Grid columns={4} gap={8}>
          {quickEntries.map((entry) => (
            <Grid.Item key={entry.path}>
              <div
                onClick={() => navigate(entry.path)}
                style={{
                  textAlign: 'center',
                  padding: '10px 0',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontSize: 26 }}>{entry.icon}</div>
                <div style={{ fontSize: 12, color: '#666', marginTop: 6 }}>
                  {entry.label}
                </div>
              </div>
            </Grid.Item>
          ))}
        </Grid>
      </Card>

      <Hitokoto />
    </div>
  );
};

export default Dashboard;
