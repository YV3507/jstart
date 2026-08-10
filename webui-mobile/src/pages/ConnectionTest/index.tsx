// webui-mobile/src/pages/ConnectionTest/index.tsx
/**
 * 连接测试页面（移动端版）。
 *
 * 功能：
 *  - 通过 Tab 页签切换测试不同外部服务：
 *    - LLM 模型 / 嵌入模型 / 重排序模型 / 阿里云 IQS / 百度服务 / 通用代理
 *  - 各测试面板从全局配置读取 API Key 和端点信息
 *  - 测试结果（TestResult）在面板间共享，切换 Tab 不丢失
 */

import React, { useEffect, useState, useCallback } from 'react';
import { Tabs, DotLoading, Toast } from 'antd-mobile';
import { getConfigs } from '@shared/services/config';
import LLMTestPanel from './panels/LLMTestPanel';
import EmbeddingTestPanel from './panels/EmbeddingTestPanel';
import RerankTestPanel from './panels/RerankTestPanel';
import IQSTestPanel from './panels/IQSTestPanel';
import BaiduServicePanel from './panels/BaiduServicePanel';
import ProxyTestPanel from './panels/ProxyTestPanel';
import type { TestResult } from '@shared/types';

const ConnectionTest: React.FC = () => {
  const [configMap, setConfigMap] = useState<Record<string, any> | null>(null);
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [activeTab, setActiveTab] = useState('llm');
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);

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
        Toast.show({ icon: 'fail', content: '获取配置失败' });
      } finally {
        setLoadingConfig(false);
      }
    })();
  }, []);

  const handleTestStart = useCallback(() => {
    setTesting(true);
    setResult(null);
  }, []);

  const handleTestEnd = useCallback((res: TestResult) => {
    setResult(res);
    setTesting(false);
  }, []);

  if (loadingConfig) {
    return (
      <div style={{ padding: 60, display: 'flex', justifyContent: 'center' }}>
        <DotLoading color="primary" />
      </div>
    );
  }

  return (
    <div style={{ padding: 12 }}>
      <Tabs activeKey={activeTab} onChange={setActiveTab}>
        <Tabs.Tab title="LLM 模型" key="llm">
          <LLMTestPanel
            defaultModel={configMap?.llm_model || ''}
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
        <Tabs.Tab title="嵌入模型" key="embedding">
          <EmbeddingTestPanel
            defaultModel={configMap?.dashscope_embedding_model || ''}
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
        <Tabs.Tab title="重排序" key="rerank">
          <RerankTestPanel
            defaultModel={configMap?.rerank_model || ''}
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
        <Tabs.Tab title="阿里云 IQS" key="iqs">
          <IQSTestPanel
            defaultEndpoint={configMap?.aliyun_iqs_endpoint || 'https://cloud-iqs.aliyuncs.com'}
            defaultEngineType={configMap?.aliyun_iqs_engine_type || 'LiteAdvanced'}
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
        <Tabs.Tab title="百度服务" key="baidu">
          <BaiduServicePanel
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
        <Tabs.Tab title="通用代理" key="proxy">
          <ProxyTestPanel
            testing={testing}
            result={result}
            onTestStart={handleTestStart}
            onTestEnd={handleTestEnd}
          />
        </Tabs.Tab>
      </Tabs>
    </div>
  );
};

export default ConnectionTest;
