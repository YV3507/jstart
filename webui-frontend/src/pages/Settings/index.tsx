// webui-frontend/src/pages/Settings/index.tsx
/**
 * 管理后台配置页面
 * - Tab/Card 层级结构由后端 GET /api/config 的 sections 下发，前端据此动态渲染
 */

import React, { useEffect, useState, useCallback } from 'react';
import { Tabs, Form, Button, Space, App, Typography, Spin, Modal, Descriptions, Tag } from 'antd';
import { ReloadOutlined, SaveOutlined, InfoCircleOutlined, WarningOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { testLLM } from '@shared/services/connectionTest';
import ConfigCard from './ConfigCard';
import ApiKeysPanel from './ApiKeysPanel';
import { useConfig } from '../../hooks/useConfig';
import {
  transformConfigValues,
  ID_LIST_FIELDS,
  INT_LIST_FIELDS,
  sanitizeIdList,
} from '@shared/config/configTransform';

const { Text } = Typography;

const Settings: React.FC = () => {
  const [form] = Form.useForm();
  const { message } = App.useApp();
  const [testing, setTesting] = useState(false);

  // 配置数据 + 事务化保存（fetchConfig 记录快照，保存失败 rollback 恢复）
  const {
    configMap,
    sections,
    loading,
    saving,
    activeTab,
    setActiveTab,
    changedKeys,
    setChangedKeys,
    fetchConfig,
    saveConfig,
    rollback,
  } = useConfig({ form });

  useEffect(() => {
    const doFetch = async () => {
      try {
        await fetchConfig();
      } catch {
        message.error('加载配置失败');
      }
    };
    doFetch();
  }, [fetchConfig, message]);

  const normalizeValue = useCallback((key: string, val: any) => {
    // ID 列表按字符串比较：后端可能给数字、表单给字符串，统一后避免"看似没改"
    if (ID_LIST_FIELDS.includes(key) && Array.isArray(val)) {
      return val.map((v) => String(v).trim());
    }
    if (INT_LIST_FIELDS.includes(key) && Array.isArray(val)) {
      return val.map((v) => {
        const num = Number(v);
        return Number.isFinite(num) ? num : v;
      });
    }
    return val;
  }, []);

  const handleValuesChange = useCallback(
    (_: any, allValues: Record<string, any>) => {
      if (!configMap) return;
      const changed = new Set<string>();
      for (const key of Object.keys(allValues)) {
        const original = configMap[key]?.value;
        const current = allValues[key];
        if (JSON.stringify(normalizeValue(key, original)) !== JSON.stringify(normalizeValue(key, current))) {
          changed.add(key);
        }
      }
      setChangedKeys(changed);
    },
    [configMap, normalizeValue, setChangedKeys],
  );

  const handleSave = async () => {
    if (!configMap || changedKeys.size === 0) {
      message.info('没有修改');
      return;
    }
    const values = form.getFieldsValue();
    const diff: Record<string, any> = {};
    for (const key of changedKeys) {
      if (key in values) {
        diff[key] = values[key];
      }
    }

    // ID 列表：只去空白/去重，绝不按数字过滤——QQ 官方 bot 的群号是 alnum 长串。
    // 存在非法项时明确报错并中止保存，避免静默丢弃后"添加不上"。
    for (const field of ID_LIST_FIELDS) {
      if (diff[field] && Array.isArray(diff[field])) {
        const { values: cleaned, invalid } = sanitizeIdList(diff[field]);
        if (invalid.length > 0) {
          message.error(`"${field}"包含无效项（不能含空格或逗号）：${invalid.join('、')}`);
          return;
        }
        diff[field] = cleaned;
      }
    }

    // 纯数字列表（如多路召回 topk）：仍要求每项可转数字，避免后端校验失败
    for (const field of INT_LIST_FIELDS) {
      if (diff[field] && Array.isArray(diff[field])) {
        const cleaned = diff[field].filter((v: any) => Number.isFinite(Number(v)));
        if (cleaned.length < diff[field].length) {
          message.warning(`"${field}"包含非数字内容，已自动移除无效项`);
          diff[field] = cleaned;
        }
      }
    }

    const transformedDiff = transformConfigValues(diff, configMap!);

    try {
      const res = await saveConfig(transformedDiff);
      message.success(res.message);
      if (res.warnings.length > 0) {
        message.warning('校验警告：' + res.warnings.join('；'));
      }
    } catch (err: any) {
      // 保存失败：回滚到最近一次成功快照，避免表单停留在脏状态
      rollback();
      message.error(err.response?.data?.detail || '保存失败');
    }
  };

  const handleTestLLM = async () => {
    setTesting(true);
    try {
      const currentModel = form.getFieldValue('llm_model') || configMap?.llm_model?.value;
      const res = await testLLM({ model: currentModel });
      Modal.info({
        title: 'LLM 响应测试结果',
        width: 500,
        content: (
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label="测试模型"><Tag color="blue">{res.model}</Tag></Descriptions.Item>
            <Descriptions.Item label="延迟">
              <Text strong style={{ color: res.latency_ms < 2000 ? '#52c41a' : '#faad14' }}>{res.latency_ms} ms</Text>
            </Descriptions.Item>
            <Descriptions.Item label="响应内容">{res.response || '(空)'}</Descriptions.Item>
            <Descriptions.Item label="Token 消耗">
              提示词 {res.tokens.prompt_tokens} + 生成 {res.tokens.completion_tokens} = 总计 {res.tokens.total_tokens}
            </Descriptions.Item>
          </Descriptions>
        ),
      });
    } catch (err: any) {
      message.error(err.response?.data?.detail || 'LLM 测试失败');
    } finally {
      setTesting(false);
    }
  };

  const totalCount = configMap ? Object.keys(configMap).length : 0;
  const changedCount = changedKeys.size;

  const hasWriteOnlyFields = configMap
    ? Object.values(configMap).some(m => m.visibility === 'write_only')
    : false;
  const apikeySection = sections.find(s => s.key === 'apikeys');
  const normalSections = sections.filter(s => s.key !== 'apikeys');

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <div style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        marginBottom: 0,
        flexShrink: 0,
        paddingBottom: 12,
        borderBottom: '1px solid #f0f0f0'
      }}>
        <Space size={12}>
          <InfoCircleOutlined style={{ color: '#1677ff' }} />
          <Text type="secondary" style={{ fontSize: 13 }}>
            此处编辑的配置项会即时热重载；标有「需重启」的字段无法修改，请通过 .env 或 config.py 调整。
          </Text>
          {!loading && configMap && (
            <Text type="secondary" style={{ fontSize: 13 }}>
              （{totalCount} 项，{changedCount} 项已修改）
            </Text>
          )}
        </Space>
        <Space>
          <Text type="secondary" style={{ fontSize: 12 }}><WarningOutlined /> 需重启字段已禁用</Text>
          <Button
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={() => {
              // 有未保存修改时刷新会覆盖编辑，先确认再刷新
              if (changedCount > 0) {
                Modal.confirm({
                  title: '丢弃未保存修改？',
                  content: '当前有未保存的修改，刷新将丢弃这些修改。',
                  onOk: () => fetchConfig(),
                });
              } else {
                fetchConfig();
              }
            }}
          >
            刷新
          </Button>
          <Button icon={<ThunderboltOutlined />} onClick={handleTestLLM} loading={testing} disabled={!configMap}>测试连接</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave} disabled={changedCount === 0}>保存修改 ({changedCount})</Button>
        </Space>
      </div>

      <div style={{ flex: 1, overflow: 'hidden', display: 'flex', flexDirection: 'column', marginTop: 12 }}>
        <Form form={form} onValuesChange={handleValuesChange} layout="vertical" style={{ flex: 1, overflow: 'hidden' }}>
          {loading ? (
            <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />
          ) : !configMap ? (
            <div style={{ textAlign: 'center', marginTop: 80 }}>
              <Text type="secondary">无法加载配置，请检查后端服务。</Text>
              <Button onClick={fetchConfig} style={{ marginTop: 16 }}>重试</Button>
            </div>
          ) : (
            <Tabs activeKey={activeTab} onChange={setActiveTab} style={{ height: '100%' }}
              items={normalSections.map(section => ({
                key: section.key,
                label: section.label,
                children: (
                  <div style={{ maxHeight: 'calc(100vh - 260px)', overflow: 'auto', paddingRight: 4 }}>
                    {section.cards.map(card => (
                      <ConfigCard key={card.key} card={card} configMap={configMap} />
                    ))}
                  </div>
                ),
              })).concat(
                hasWriteOnlyFields ? [{
                  key: 'apikeys',
                  label: apikeySection?.label || 'API 密钥',
                  children: <ApiKeysPanel configMap={configMap} onSaved={fetchConfig} />,
                }] : []
              )}
            />
          )}
        </Form>
      </div>
    </div>
  );
};

export default Settings;
