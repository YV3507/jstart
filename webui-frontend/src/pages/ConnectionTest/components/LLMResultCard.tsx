// webui-frontend/src/pages/ConnectionTest/components/LLMResultCard.tsx
/**
 * LLM 测试结果卡片。
 *
 * 展示 LLM 测试的模型名称、响应延迟、Token 用量和生成文本内容。
 */

import React from 'react';
import { Card, Typography, Row, Col } from 'antd';
import type { LLMTestResponse } from '../../../types';

const { Text } = Typography;

interface Props {
  data: LLMTestResponse;
}

const LLMResultCard: React.FC<Props> = ({ data }) => {
  return (
    <Card size="small" title="LLM 测试结果">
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
      <div style={{ marginBottom: 8 }}>
        <Text strong>响应内容:</Text>
        <div style={{ background: '#f5f5f5', padding: 8, borderRadius: 4, marginTop: 4 }}>
          {data.response || '(空响应，可尝试增大 max tokens)'}
        </div>
      </div>
      <Text type="secondary">
        Token 消耗: 提示 {data.tokens.prompt_tokens} + 生成 {data.tokens.completion_tokens} = 总计 {data.tokens.total_tokens}
      </Text>
    </Card>
  );
};

export default LLMResultCard;