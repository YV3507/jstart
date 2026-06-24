// webui-frontend/src/pages/ConnectionTest/components/RerankResultCard.tsx
/**
 * 重排序测试结果卡片。
 *
 * 展示重排序测试的模型名称、响应延迟和排序结果列表。
 */

import React from 'react';
import { Card, Tag, Typography, Row, Col } from 'antd';
import type { RerankTestResponse } from '../../../types';

const { Text } = Typography;

interface Props {
  data: RerankTestResponse;
}

const RerankResultCard: React.FC<Props> = ({ data }) => {
  return (
    <Card size="small" title="重排序测试结果">
      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={12}>
          <div style={{ textAlign: 'center', padding: 8, border: '1px solid #f0f0f0', borderRadius: 8 }}>
            <div style={{ fontSize: 12, color: '#888' }}>模型</div>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{data.model}</div>
          </div>
        </Col>
        <Col span={12}>
          <div style={{ textAlign: 'center', padding: 8, border: '1px solid #f0f0f0', borderRadius: 8 }}>
            <div style={{ fontSize: 12, color: '#888' }}>延迟</div>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{data.latency_ms} ms</div>
          </div>
        </Col>
      </Row>
      <div>
        <Text strong>重排序结果:</Text>
        <div style={{ marginTop: 4 }}>
          {data.results.map((r, i) => (
            <Tag key={i} color="blue">
              文档{r.index} ({r.relevance_score.toFixed(3)})
            </Tag>
          ))}
        </div>
      </div>
    </Card>
  );
};

export default RerankResultCard;