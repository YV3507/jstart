// webui-mobile/src/pages/Settings/index.tsx
/**
 * 系统配置（移动端版）
 * - 后端下发 sections/cards 结构，动态渲染表单
 * - Tab 切换分区，底部操作条：刷新 / 测试连接 / 保存
 * - API 密钥独立 Tab（write_only 字段）
 */

import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Tabs, Form, Button, SpinLoading, Dialog, Toast, Tag, Badge } from 'antd-mobile';
import { getConfigs, updateConfigs } from '@shared/services/config';
import { testLLM } from '@shared/services/connectionTest';
import FieldRenderer from './fieldRenderer';
import ApiKeysPanel from './ApiKeysPanel';
import type { ConfigMap, ConfigSection } from '@shared/types';
import {
  transformConfigValues,
  patchMemoryWeightFields,
  ID_LIST_FIELDS,
  INT_LIST_FIELDS,
  sanitizeIdList,
} from '@shared/config/configTransform';

const Settings: React.FC = () => {
  const [configMap, setConfigMap] = useState<ConfigMap | null>(null);
  const [sections, setSections] = useState<ConfigSection[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [activeTab, setActiveTab] = useState<string>('');
  const [changedKeys, setChangedKeys] = useState<Set<string>>(new Set());
  const [form] = Form.useForm();
  const [testing, setTesting] = useState(false);
  // 最近一次成功加载/保存的全量快照，用于保存失败回滚
  const savedSnapshot = useRef<Record<string, any> | null>(null);

  const fetchConfig = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getConfigs();
      patchMemoryWeightFields(data.sections, data.items);
      setConfigMap(data.items);
      setSections(data.sections);
      // 函数式更新：仅在尚未设置默认 Tab 时赋值，避免依赖 activeTab
      // （否则切换 Tab 会使 fetchConfig 引用变化 → useEffect 重跑 → 覆盖未保存编辑）
      if (data.sections.length > 0) {
        setActiveTab((prev) => prev || data.sections[0].key);
      }
      const initial: Record<string, any> = {};
      for (const [key, meta] of Object.entries(data.items)) {
        initial[key] = meta.value;
      }
      savedSnapshot.current = initial;
      form.setFieldsValue(initial);
      setChangedKeys(new Set());
    } catch {
      Toast.show({ icon: 'fail', content: '加载配置失败' });
    } finally {
      setLoading(false);
    }
  }, [form]);

  useEffect(() => {
    fetchConfig();
  }, [fetchConfig]);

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
    [configMap, normalizeValue],
  );

  const handleSave = async () => {
    if (!configMap || changedKeys.size === 0) {
      Toast.show('没有修改');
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
          Toast.show({ icon: 'fail', content: `"${field}"包含无效项（不能含空格或逗号）：${invalid.join('、')}` });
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
          Toast.show(`"${field}"包含非数字内容，已自动移除无效项`);
          diff[field] = cleaned;
        }
      }
    }

    const transformedDiff = transformConfigValues(diff, configMap);

    setSaving(true);
    try {
      const res = await updateConfigs(transformedDiff);
      Toast.show({ icon: 'success', content: res.message });
      if (res.warnings.length > 0) {
        Toast.show({ icon: 'fail', content: '校验警告：' + res.warnings.join('；') });
      }
      // 保存已成功；刷新快照失败不视为保存失败，避免误回滚到旧快照导致表单与后端不一致
      try {
        await fetchConfig();
      } catch {
        // 忽略刷新失败，下次点刷新按钮可同步
      }
    } catch (err: any) {
      // 保存失败：回滚到最近一次成功快照，避免表单停留在脏状态
      if (savedSnapshot.current) {
        form.setFieldsValue(savedSnapshot.current);
        setChangedKeys(new Set());
      }
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || '保存失败' });
    } finally {
      setSaving(false);
    }
  };

  const handleTestLLM = async () => {
    setTesting(true);
    try {
      const currentModel = form.getFieldValue('llm_model') || configMap?.llm_model?.value;
      const res = await testLLM({ model: currentModel });
      Dialog.show({
        title: 'LLM 响应测试结果',
        content: (
          <div>
            <div style={{ marginBottom: 8 }}>
              <span style={{ color: '#999' }}>测试模型：</span>
              <Tag color="primary" fill="outline">{res.model}</Tag>
            </div>
            <div style={{ marginBottom: 8 }}>
              <span style={{ color: '#999' }}>延迟：</span>
              <span style={{ color: res.latency_ms < 2000 ? '#52c41a' : '#faad14', fontWeight: 600 }}>
                {res.latency_ms} ms
              </span>
            </div>
            <div style={{ marginBottom: 8 }}>
              <span style={{ color: '#999' }}>响应内容：</span>
              <div
                className="break-all"
                style={{ background: '#f6f8fa', borderRadius: 8, padding: 8, marginTop: 4, maxHeight: 200, overflowY: 'auto' }}
              >
                {res.response || '(空)'}
              </div>
            </div>
            <div>
              <span style={{ color: '#999' }}>Token：</span>
              提示词 {res.tokens.prompt_tokens} + 生成 {res.tokens.completion_tokens} = 总计{' '}
              {res.tokens.total_tokens}
            </div>
          </div>
        ),
        closeOnMaskClick: true,
      });
    } catch (err: any) {
      Toast.show({ icon: 'fail', content: err.response?.data?.detail || 'LLM 测试失败' });
    } finally {
      setTesting(false);
    }
  };

  const totalCount = configMap ? Object.keys(configMap).length : 0;
  const changedCount = changedKeys.size;

  const hasWriteOnlyFields = configMap
    ? Object.values(configMap).some((m) => m.visibility === 'write_only')
    : false;
  const apikeySection = sections.find((s) => s.key === 'apikeys');
  const normalSections = sections.filter((s) => s.key !== 'apikeys');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* 顶部说明 */}
      <div style={{ padding: '8px 12px', fontSize: 12, color: '#999', flexShrink: 0 }}>
        配置项即时热重载；标有「需重启」的字段无法修改，请通过 .env 或 config.py 调整。
        {!loading && configMap && `（${totalCount} 项）`}
      </div>

      {/* 分区 Tab */}
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
        {loading ? (
          <div style={{ textAlign: 'center', padding: 60 }}>
            <SpinLoading />
          </div>
        ) : !configMap ? (
          <div style={{ textAlign: 'center', padding: 50 }}>
            <div style={{ color: '#999' }}>无法加载配置，请检查后端服务</div>
            <Button color="primary" fill="outline" style={{ marginTop: 12 }} onClick={fetchConfig}>
              重试
            </Button>
          </div>
        ) : (
          <Form form={form} onValuesChange={handleValuesChange}>
            <Tabs activeKey={activeTab} onChange={setActiveTab}>
            {normalSections.map((section) => (
              <Tabs.Tab title={section.label} key={section.key}>
                <div style={{ padding: 12 }}>
                  {section.cards.map((card) => {
                    const availableFields = card.fields.filter(
                      (k) =>
                        configMap[k] != null &&
                        configMap[k].visibility !== 'hidden' &&
                        configMap[k].visibility !== 'write_only',
                    );
                    if (availableFields.length === 0) return null;
                    return (
                      <div
                        key={card.key}
                        className="card-gap"
                        style={{ background: '#fff', borderRadius: 12, padding: 16 }}
                      >
                        <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 12 }}>
                          {card.label}
                        </div>
                        {availableFields.map((field) => (
                          <div key={field} style={{ marginBottom: 8 }}>
                            <FieldRenderer field={field} meta={configMap[field]} />
                          </div>
                        ))}
                      </div>
                    );
                  })}
                </div>
              </Tabs.Tab>
            ))}
            {hasWriteOnlyFields && (
              <Tabs.Tab
                title={apikeySection?.label || 'API 密钥'}
                key="apikeys"
              >
                <ApiKeysPanel configMap={configMap} onSaved={fetchConfig} />
              </Tabs.Tab>
            )}
            </Tabs>
          </Form>
        )}
      </div>

      {/* 底部操作条 */}
      <div
        style={{
          flexShrink: 0,
          background: '#fff',
          borderTop: '1px solid #f0f0f0',
          padding: '8px 12px',
          display: 'flex',
          gap: 8,
          alignItems: 'center',
        }}
      >
        {changedCount > 0 ? (
          <Badge content={changedCount} style={{ '--right': '-8px' } as React.CSSProperties}>
            <span style={{ fontSize: 12, color: '#999' }}>已修改</span>
          </Badge>
        ) : (
          <span style={{ fontSize: 12, color: '#999' }}>已修改</span>
        )}
        <div style={{ flex: 1 }} />
        <Button
          size="small"
          fill="outline"
          loading={loading}
          onClick={() => {
            // 有未保存修改时刷新会覆盖编辑，先确认再刷新
            if (changedCount > 0) {
              Dialog.confirm({
                content: '有未保存的修改，刷新将丢弃这些修改。确定刷新？',
                onConfirm: () => fetchConfig(),
              });
            } else {
              fetchConfig();
            }
          }}
        >
          刷新
        </Button>
        <Button size="small" fill="outline" onClick={handleTestLLM} loading={testing} disabled={!configMap}>
          测试连接
        </Button>
        <Button size="small" color="primary" loading={saving} onClick={handleSave} disabled={changedCount === 0}>
          保存
        </Button>
      </div>
    </div>
  );
};

export default Settings;
