// webui-frontend/src/pages/ConnectionTest/components/IQSResultCard.tsx
/**
 * 阿里云 IQS 搜索结果专用卡片。
 *
 * 展示 IQS 搜索测试的响应状态码、耗时、搜索结果列表和原始响应头/体。
 */

import React from 'react';
import {
  Card,
  Tag,
  Typography,
  List,
  Space,
  Button,
  message,
  Collapse,
  Row,
  Col,
} from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import type { ProxyTestResponse } from '../../../types';
import { formatJsonBody } from '../../../utils/stringify';  // 改为从公共工具导入

const { Text, Link } = Typography;
const { Panel } = Collapse;

interface Props {
  data: ProxyTestResponse;
}

// 已移除本地的 formatJsonBody 定义

/**
 * 尝试解析 IQS 搜索结果（pageItems）
 */
const tryParseIqsResult = (body: string): any[] | null => {
  try {
    const parsed = JSON.parse(body);
    if (parsed.pageItems && Array.isArray(parsed.pageItems) && parsed.pageItems.length > 0) {
      return parsed.pageItems;
    }
  } catch {
    // JSON 解析失败
  }
  return null;
};

const IQSResultCard: React.FC<Props> = ({ data }) => {
  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text).then(
      () => message.success('已复制到剪贴板'),
      () => message.error('复制失败'),
    );
  };

  const metricCardStyle: React.CSSProperties = {
    textAlign: 'center',
    padding: '8px 12px',
    border: '1px solid #f0f0f0',
    borderRadius: 8,
  };
  const metricLabelStyle: React.CSSProperties = { fontSize: 12, color: '#888', marginBottom: 4 };
  const metricValueStyle: React.CSSProperties = { fontSize: 16, fontWeight: 600, color: '#333' };

  const iqsItems = tryParseIqsResult(data.body);

  if (!iqsItems) {
    return (
      <Card size="small" title="IQS 测试结果">
        <Text type="warning">响应体无法解析为 IQS 搜索结果</Text>
        <pre style={{ maxHeight: 300, overflow: 'auto', fontSize: 11, backgroundColor: '#f5f5f5', padding: 8, borderRadius: 4 }}>
          {formatJsonBody(data.body)}
        </pre>
      </Card>
    );
  }

  return (
    <Card size="small" title="IQS 搜索结果">
      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={8}>
          <div style={metricCardStyle}>
            <div style={metricLabelStyle}>HTTP 状态</div>
            <Tag color="green">{data.status_code}</Tag>
          </div>
        </Col>
        <Col span={8}>
          <div style={metricCardStyle}>
            <div style={metricLabelStyle}>延迟</div>
            <div style={metricValueStyle}>{data.latency_ms} ms</div>
          </div>
        </Col>
        <Col span={8}>
          <div style={metricCardStyle}>
            <div style={metricLabelStyle}>结果数量</div>
            <div style={metricValueStyle}>{iqsItems.length} 条</div>
          </div>
        </Col>
      </Row>
      <div
        style={{
          maxHeight: 'calc(100vh - 360px)',
          overflow: 'auto',
          border: '1px solid #f0f0f0',
          borderRadius: 8,
          padding: 8,
        }}
      >
        <List
          itemLayout="vertical"
          size="small"
          dataSource={iqsItems}
          renderItem={(item: any, idx: number) => (
            <List.Item
              key={idx}
              extra={
                item.rerankScore != null && (
                  <Tag color="blue">{Number(item.rerankScore).toFixed(3)}</Tag>
                )
              }
            >
              <List.Item.Meta
                title={
                  <Link href={item.link} target="_blank" rel="noopener noreferrer">
                    {item.title || '无标题'}
                  </Link>
                }
                description={
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {item.snippet?.slice(0, 200) || item.mainText?.slice(0, 200) || '暂无摘要'}
                  </Text>
                }
              />
            </List.Item>
          )}
        />
        <Collapse ghost style={{ marginTop: 8 }}>
          <Panel header="查看原始响应体" key="raw">
            <pre
              style={{
                maxHeight: 300,
                overflow: 'auto',
                fontSize: 11,
                backgroundColor: '#f5f5f5',
                padding: 8,
                borderRadius: 4,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-all',
              }}
            >
              {formatJsonBody(data.body)}
            </pre>
            <Space style={{ marginTop: 4 }}>
              <Button size="small" icon={<CopyOutlined />} onClick={() => handleCopy(data.body)}>
                复制原始内容
              </Button>
              <Button
                size="small"
                icon={<CopyOutlined />}
                onClick={() => handleCopy(formatJsonBody(data.body))}
              >
                复制格式化内容
              </Button>
            </Space>
          </Panel>
        </Collapse>
      </div>
    </Card>
  );
};

export default IQSResultCard;