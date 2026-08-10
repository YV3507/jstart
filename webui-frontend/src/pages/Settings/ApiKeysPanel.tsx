// webui-frontend/src/pages/Settings/ApiKeysPanel.tsx
/**
 * API Key 管理面板。
 *
 * 专门用于管理 write_only 可见性的敏感配置字段（API Key、Secret 等），
 * 单独的路由和提交接口（/api/config/apikeys），读取时返回脱敏值。
 */

import React, { useState, useMemo } from 'react';
import { Form, Input, Button, Card, Typography, App } from 'antd';
import { KeyOutlined, SaveOutlined } from '@ant-design/icons';
import { updateApiKeys } from '@shared/services/config';
import type { ConfigMap } from '@shared/types';
import { FIELD_TOOLTIPS } from '@shared/config/fieldConfig';

const { Text } = Typography;

interface Props {
  configMap: ConfigMap;
  onSaved: () => void;
}

const ApiKeysPanel: React.FC<Props> = ({ configMap, onSaved }) => {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const { message } = App.useApp();

  const apiKeyFields = useMemo(() => {
    return Object.entries(configMap)
      .filter(([, meta]) => meta.visibility === 'write_only')
      .map(([key]) => key)
      .sort();
  }, [configMap]);

  const handleSave = async () => {
    const values = form.getFieldsValue();
    const updates: Record<string, any> = {};
    for (const key of apiKeyFields) {
      const val = values[key];
      if (val !== undefined && val !== null && val !== '') {
        updates[key] = val;
      }
    }

    if (Object.keys(updates).length === 0) {
      message.info('没有需要保存的密钥');
      return;
    }

    setSaving(true);
    try {
      const res = await updateApiKeys(updates);
      message.success(res.message);
      if (res.warnings.length > 0) {
        message.warning('校验警告：' + res.warnings.join('; '));
      }
      form.resetFields();
      onSaved();
    } catch (err: any) {
      message.error(err.response?.data?.detail || '密钥保存失败');
    } finally {
      setSaving(false);
    }
  };

  if (apiKeyFields.length === 0) {
    return (
      <div style={{ textAlign: 'center', marginTop: 80 }}>
        <Text type="secondary">未找到可管理的 API 密钥字段。</Text>
      </div>
    );
  }

  return (
    <div style={{ maxHeight: 'calc(100vh - 260px)', overflow: 'auto', paddingRight: 4 }}>
      <Card
        title={<Text strong>API 密钥管理</Text>}
        size="small"
        style={{ marginBottom: 16 }}
        styles={{ body: { padding: '16px 24px' } }}
        extra={
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave}>
            保存密钥
          </Button>
        }
      >
        <Text type="secondary" style={{ display: 'block', marginBottom: 16, fontSize: 13 }}>
          密钥仅可写入不可读取，输入新值即可更新。留空则不修改对应字段。
        </Text>

        <Form form={form} layout="vertical">
          {apiKeyFields.map((key) => {
            const meta = configMap[key];
            const label = meta.label || key;
            const tooltip = FIELD_TOOLTIPS[key];
            return (
              <Form.Item
                key={key}
                name={key}
                label={label}
                tooltip={tooltip}
                style={{ marginBottom: 16 }}
              >
                <Input.Password
                  prefix={<KeyOutlined />}
                  placeholder="输入新密钥（留空则不修改）"
                  allowClear
                />
              </Form.Item>
            );
          })}
        </Form>
      </Card>
    </div>
  );
};

export default ApiKeysPanel;
