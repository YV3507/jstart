// webui-mobile/src/pages/Settings/ApiKeysPanel.tsx
/**
 * API Key 管理面板（移动端版）。
 * 管理 write_only 可见性的敏感配置字段，独立提交接口。
 */

import React, { useState, useMemo } from 'react';
import { Form, Input, Button, Card, Toast } from 'antd-mobile';
import { updateApiKeys } from '@shared/services/config';
import type { ConfigMap } from '@shared/types';
import { FIELD_TOOLTIPS } from '@shared/config/fieldConfig';

interface Props {
  configMap: ConfigMap;
  onSaved: () => void;
}

const ApiKeysPanel: React.FC<Props> = ({ configMap, onSaved }) => {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);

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
      Toast.show('没有需要保存的密钥');
      return;
    }

    setSaving(true);
    try {
      const res = await updateApiKeys(updates);
      Toast.show({ icon: 'success', content: res.message });
      if (res.warnings.length > 0) {
        Toast.show({ icon: 'fail', content: '校验警告：' + res.warnings.join('; ') });
      }
      form.resetFields();
      onSaved();
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '密钥保存失败' });
    } finally {
      setSaving(false);
    }
  };

  if (apiKeyFields.length === 0) {
    return (
      <div style={{ textAlign: 'center', padding: 50, color: '#999' }}>
        未找到可管理的 API 密钥字段。
      </div>
    );
  }

  return (
    <div style={{ padding: 12 }}>
      <Card title="API 密钥管理" className="card-gap">
        <div style={{ fontSize: 12, color: '#999', marginBottom: 12 }}>
          密钥仅可写入不可读取，输入新值即可更新。留空则不修改对应字段。
        </div>
        <Form form={form}>
          {apiKeyFields.map((key) => {
            const meta = configMap[key];
            const label = meta.label || key;
            const tooltip = FIELD_TOOLTIPS[key];
            return (
              <Form.Item key={key} name={key} label={label}>
                <Input
                  type="password"
                  placeholder="输入新密钥（留空则不修改）"
                  clearable
                />
                {tooltip && (
                  <div style={{ fontSize: 11, color: '#bbb', marginTop: 4 }}>{tooltip}</div>
                )}
              </Form.Item>
            );
          })}
        </Form>
        <Button
          block
          color="primary"
          size="large"
          loading={saving}
          onClick={handleSave}
        >
          保存密钥
        </Button>
      </Card>
    </div>
  );
};

export default ApiKeysPanel;
