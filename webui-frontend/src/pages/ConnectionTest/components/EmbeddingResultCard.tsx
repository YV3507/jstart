// webui-frontend/src/pages/ConnectionTest/components/EmbeddingResultCard.tsx
/**
 * 嵌入模型测试结果卡片。
 *
 * 展示嵌入测试的模型名称、响应延迟、向量维度和向量样例数据。
 */

import React from 'react';
import { Card, Typography, Row, Col } from 'antd';
import type { EmbeddingTestResponse } from '../../../types';

const { Text } = Typography;

interface Props {
  data: EmbeddingTestResponse;
}

const EmbeddingResultCard: React.FC<Props> = ({ data }) => {
  return (
    <Card size="small" title="嵌入模型测试结果">
      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={12}>
          <div style={{ textAlign: 'center', padding: 8, border: '1px solid #f0f0f0', borderRadius: 8 }}>
            <div style={{ fontSize: 12, color: '#888' }}>模型</div>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{data.model}</div>
          </div>
        </Col>
        <Col span={12}>
          <div style={{ textAlign: 'center', padding: 8, border: '1px solid #f0f0f0', borderRadius: 8 }}>
            <div style={{ fontSize: 12, color: '#888' }}>延迟 / 维度</div>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{data.latency_ms} ms / {data.dimensions}维</div>
          </div>
        </Col>
      </Row>
      <div>
        <Text strong>向量样例:</Text>
        <Text code style={{ fontSize: 12, marginLeft: 8 }}>
          {JSON.stringify(data.sample.slice(0, 5))} ...
        </Text>
      </div>
    </Card>
  );
};

export default EmbeddingResultCard;