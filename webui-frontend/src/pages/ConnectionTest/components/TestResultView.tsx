// webui-frontend/src/pages/ConnectionTest/components/TestResultView.tsx
/**
 * 测试结果统一展示容器。
 *
 * 根据 result.type（llm / embedding / rerank / proxy / baidu / iqs）
 * 渲染对应的结果卡片组件。出错时展示 Alert 错误提示。
 */

import React from 'react';
import { Alert } from 'antd';
import type { TestResult } from '../../../types';
import LLMResultCard from './LLMResultCard';
import EmbeddingResultCard from './EmbeddingResultCard';
import RerankResultCard from './RerankResultCard';
import GenericResultCard from '../../../components/common/GenericResultCard';  // 新引入
import IQSResultCard from './IQSResultCard';

interface Props {
  result: TestResult | null;
}

const TestResultView: React.FC<Props> = ({ result }) => {
  if (!result) return null;

  if ('error' in result) {
    return (
      <div style={{ marginTop: 16 }}>
        <Alert type="error" message={`测试失败：${result.error}`} showIcon />
      </div>
    );
  }

  return (
    <div style={{ marginTop: 16 }}>
      {result.type === 'llm' && <LLMResultCard data={result.data} />}
      {result.type === 'embedding' && <EmbeddingResultCard data={result.data} />}
      {result.type === 'rerank' && <RerankResultCard data={result.data} />}
      {result.type === 'proxy' && <GenericResultCard title="代理响应" data={result.data} />}
      {result.type === 'baidu' && <GenericResultCard title="百度服务响应" data={result.data} />}
      {result.type === 'iqs' && <IQSResultCard data={result.data} />}
    </div>
  );
};

export default TestResultView;