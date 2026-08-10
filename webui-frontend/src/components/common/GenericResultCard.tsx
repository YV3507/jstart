// webui-frontend/src/components/common/GenericResultCard.tsx
/**
 * 通用代理/服务测试结果展示卡片。
 *
 * 用于展示连接测试面板中的 HTTP 响应详情，包含：
 *  - 状态码（彩色 Tag 区分 2xx / 4xx / 5xx）
 *  - 响应耗时
 *  - 响应体类型与大小
 *  - 响应体预览（格式化 JSON / 文本截断）
 *  - 响应头折叠面板
 *  - 自定义内容区域（预留扩展）
 *
 * 取代了之前的 ProxyResultCard 和 BaiduResultCard 两个专用组件。
 */

import React from 'react';
import {
  Card,
  Tag,
  Alert,
  Space,
  Button,
  message,
  Collapse,
  Row,
  Col,
} from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import type { ProxyTestResponse } from '@shared/types';
import { formatJsonBody, isValidJson } from '@shared/utils/stringify';

/** GenericResultCard 组件 Props */
interface Props {
  /** 卡片标题，如"代理响应"、"百度服务响应" */
  title: string;
  /** 测试响应数据（状态码、耗时、响应体、响应头） */
  data: ProxyTestResponse;
  /** 是否显示响应头折叠面板，默认 true */
  showHeaders?: boolean;
  /** 预留额外自定义内容区域 */
  customContent?: React.ReactNode;
}

const GenericResultCard: React.FC<Props> = ({
  title,
  data,
  showHeaders = true,
  customContent,
}) => {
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
  const metricLabelStyle: React.CSSProperties = {
    fontSize: 12,
    color: '#888',
    marginBottom: 4,
  };
  const metricValueStyle: React.CSSProperties = {
    fontSize: 16,
    fontWeight: 600,
    color: '#333',
  };

  const formatted = formatJsonBody(data.body);
  const isJson = isValidJson(data.body);
  const isTruncated = data.body.length >= 9000 && !isJson;
  const headersFormatted = JSON.stringify(data.headers, null, 2);

  return (
    <Card size="small" title={title}>
      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={12}>
          <div style={metricCardStyle}>
            <div style={metricLabelStyle}>HTTP 状态</div>
            <Tag color="green">{data.status_code}</Tag>
          </div>
        </Col>
        <Col span={12}>
          <div style={metricCardStyle}>
            <div style={metricLabelStyle}>延迟</div>
            <div style={metricValueStyle}>{data.latency_ms} ms</div>
          </div>
        </Col>
      </Row>

      {showHeaders && (
        <Collapse ghost style={{ marginBottom: 16 }}>
          <Collapse.Panel
            header={
              <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                <span>响应头</span>
                <Button
                  size="small"
                  icon={<CopyOutlined />}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleCopy(headersFormatted);
                  }}
                  type="link"
                >
                  复制JSON
                </Button>
              </Space>
            }
            key="headers"
          >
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
              {headersFormatted}
            </pre>
          </Collapse.Panel>
        </Collapse>
      )}

      {customContent}

      {isTruncated && (
        <Alert
          type="warning"
          message="响应体可能被截断（长度超限），JSON 解析失败，以下显示原始内容"
          style={{ marginBottom: 8 }}
        />
      )}

      {isJson ? (
        <Collapse defaultActiveKey="formatted" ghost>
          <Collapse.Panel
            header={
              <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                <span>响应体</span>
                <Button
                  size="small"
                  icon={<CopyOutlined />}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleCopy(formatted);
                  }}
                  type="link"
                >
                  复制JSON
                </Button>
              </Space>
            }
            key="formatted"
          >
            <pre
              style={{
                maxHeight: 400,
                overflow: 'auto',
                fontSize: 11,
                backgroundColor: '#f5f5f5',
                padding: 8,
                borderRadius: 4,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-all',
              }}
            >
              {formatted}
            </pre>
          </Collapse.Panel>
        </Collapse>
      ) : (
        <pre
          style={{
            maxHeight: 400,
            overflow: 'auto',
            fontSize: 11,
            backgroundColor: '#f5f5f5',
            padding: 8,
            borderRadius: 4,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-all',
          }}
        >
          {data.body}
        </pre>
      )}
    </Card>
  );
};

export default GenericResultCard;