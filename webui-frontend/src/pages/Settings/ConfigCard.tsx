// webui-frontend/src/pages/Settings/ConfigCard.tsx
/**
 * 配置分区卡片组件。
 *
 * 展示后端下发的 sections[].cards[] 结构中的单个配置卡片，
 * 卡片内的字段通过 FieldRenderer 动态渲染，使用 Row/Col 栅格布局。
 * 卡片结构由后端 GET /api/config 的 sections[].cards[] 定义。
 */

import React from 'react';
import { Card, Row, Col, Typography } from 'antd';
import FieldRenderer from './fieldRenderer';
import type { ConfigMap, ConfigCardDef } from '@shared/types';

const { Text } = Typography;

interface ConfigCardProps {
  card: ConfigCardDef;
  configMap: ConfigMap;
}

const ConfigCard: React.FC<ConfigCardProps> = ({ card, configMap }) => {
  const availableFields = card.fields.filter(
    (k) => configMap[k] != null && configMap[k].visibility !== 'hidden' && configMap[k].visibility !== 'write_only'
  );
  if (availableFields.length === 0) return null;

  return (
    <Card
      title={<Text strong>{card.label}</Text>}
      size="small"
      style={{ marginBottom: 16 }}
      styles={{ body: { padding: '16px 24px' } }}
    >
      <Row gutter={[24, 0]}>
        {availableFields.map((field) => (
          <Col key={field} xs={24} sm={24} md={12} lg={8} xl={6}>
            <FieldRenderer field={field} meta={configMap[field]} />
          </Col>
        ))}
      </Row>
    </Card>
  );
};

export default ConfigCard;