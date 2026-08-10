// webui-frontend/src/pages/ConnectionTest/index.tsx
/**
 * 连接测试页面。
 *
 * 功能：
 *  - 通过 Tab 页签切换测试不同外部服务：
 *    - LLM 模型 / 嵌入模型 / 重排序模型 / 代理 / 百度服务 / IQS 搜索
 *  - 各测试面板从全局配置读取 API Key 和端点信息
 *  - 测试结果（TestResult）在面板间共享，切换 Tab 不丢失
 *
 * 使用方式：
 *  各子面板接收 defaultModel / testing / result / onTestStart / onTestEnd 等 Props。
 */
import React, { useEffect, useState, useCallback } from 'react';
import { Tabs, Spin, App } from 'antd';
import {
  ApiOutlined,
  CodeOutlined,
  LinkOutlined,
  KeyOutlined,
  SearchOutlined,
  DeploymentUnitOutlined,
} from '@ant-design/icons';
import { getConfigs } from '@shared/services/config';
import LLMTestPanel from './panels/LLMTestPanel';
import EmbeddingTestPanel from './panels/EmbeddingTestPanel';
import RerankTestPanel from './panels/RerankTestPanel';
import ProxyTestPanel from './panels/ProxyTestPanel';
import BaiduServicePanel from './panels/BaiduServicePanel';
import IQSTestPanel from './panels/IQSTestPanel';
import WebSocketTestPanel from './panels/WebSocketTestPanel';
import type { TestResult } from '@shared/types';


const ConnectionTest: React.FC = () => {
  const [configMap, setConfigMap] = useState<Record<string, any> | null>(null);
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [activeTab, setActiveTab] = useState('llm');
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);
  // 记录当前测试由哪个 Tab 发起（见 handleTestStart/handleTestEnd）
  const testOriginRef = React.useRef<string>('llm');

  const { message } = App.useApp();

  useEffect(() => {
    (async () => {
      try {
        const configs = await getConfigs();
        const map: Record<string, any> = {};
        for (const [key, item] of Object.entries(configs.items)) {
          map[key] = item.value;
        }
        setConfigMap(map);
      } catch {
        message.error('获取配置失败');
      } finally {
        setLoadingConfig(false);
      }
    })();
  }, [message]);

  const handleTestStart = useCallback(() => {
    // 记录发起测试时所在的 Tab：慢的旧请求返回时若用户已切换 Tab，
    // 其结果将被 handleTestEnd 丢弃，避免类型错配/旧数据覆盖
    testOriginRef.current = activeTab;
    setTesting(true);
    setResult(null);
  }, [activeTab]);

  const handleTestEnd = useCallback((res: TestResult) => {
    // 仅接受"发起测试时所在 Tab"的结果
    if (res.type !== testOriginRef.current) return;
    setResult(res);
    setTesting(false);
  }, []);

  if (loadingConfig) return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />;

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        type="card"
        style={{ flex: 1, display: 'flex', flexDirection: 'column' }}
        tabBarStyle={{ marginBottom: 16 }}
        items={[
          {
            key: 'llm',
            label: <span style={{ fontWeight: 500 }}><ApiOutlined /> LLM 模型</span>,
            children: (
              <LLMTestPanel
                defaultModel={configMap?.llm_model || ''}
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'embedding',
            label: <span style={{ fontWeight: 500 }}><CodeOutlined /> 嵌入模型</span>,
            children: (
              <EmbeddingTestPanel
                defaultModel={configMap?.dashscope_embedding_model || ''}
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'rerank',
            label: <span style={{ fontWeight: 500 }}><ApiOutlined /> 重排序模型</span>,
            children: (
              <RerankTestPanel
                defaultModel={configMap?.rerank_model || ''}
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'iqs',
            label: <span style={{ fontWeight: 500 }}><SearchOutlined /> 阿里云IQS</span>,
            children: (
              <IQSTestPanel
                defaultEndpoint={configMap?.aliyun_iqs_endpoint || 'https://cloud-iqs.aliyuncs.com'}
                defaultEngineType={configMap?.aliyun_iqs_engine_type || 'LiteAdvanced'}
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'baidu',
            label: <span style={{ fontWeight: 500 }}><KeyOutlined /> 百度服务</span>,
            children: (
              <BaiduServicePanel
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'proxy',
            label: <span style={{ fontWeight: 500 }}><LinkOutlined /> 通用代理</span>,
            children: (
              <ProxyTestPanel
                testing={testing}
                result={result}
                onTestStart={handleTestStart}
                onTestEnd={handleTestEnd}
              />
            ),
          },
          {
            key: 'ws',
            label: <span style={{ fontWeight: 500 }}><DeploymentUnitOutlined /> WebSocket</span>,
            children: <WebSocketTestPanel />,
          },
        ]}
      />
    </div>
  );
};

export default ConnectionTest;