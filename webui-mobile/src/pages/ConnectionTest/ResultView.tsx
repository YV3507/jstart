// webui-mobile/src/pages/ConnectionTest/ResultView.tsx
/**
 * 测试结果统一展示容器（移动端版）。
 *
 * 根据 result.type（llm / embedding / rerank / proxy / baidu / iqs）
 * 渲染对应的结果卡片。出错时展示 antd-mobile 的 Result 错误提示。
 */

import React, { useState } from 'react';
import { Card, Tag, Button, Toast, Space, List, Result } from 'antd-mobile';
import type {
  TestResult,
  LLMTestResponse,
  EmbeddingTestResponse,
  RerankTestResponse,
  ProxyTestResponse,
} from '@shared/types';
import { formatJsonBody, isValidJson } from '@shared/utils/stringify';

/** 复制文本到剪贴板 */
const copyText = (text: string, msg = '已复制到剪贴板') => {
  navigator.clipboard.writeText(text).then(
    () => Toast.show({ icon: 'success', content: msg }),
    () => Toast.show({ icon: 'fail', content: '复制失败' }),
  );
};

/** 状态码对应的 Tag 颜色 */
const statusColor = (code: number) => {
  if (code >= 200 && code < 300) return 'success';
  if (code >= 400 && code < 500) return 'danger';
  return 'warning';
};

/** 指标行 */
const MetricRow: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div style={{ display: 'flex', marginBottom: 12 }}>{children}</div>
);

/** 单个指标格 */
const Metric: React.FC<{ label: string; value: React.ReactNode }> = ({ label, value }) => (
  <div
    style={{
      flex: 1,
      textAlign: 'center',
      padding: '8px 4px',
      border: '1px solid #eee',
      borderRadius: 8,
      margin: '0 4px',
    }}
  >
    <div style={{ fontSize: 12, color: '#888', marginBottom: 4 }}>{label}</div>
    <div style={{ fontSize: 15, fontWeight: 600, color: '#333' }}>{value}</div>
  </div>
);

/** 等宽代码块 */
const Pre: React.FC<{ children: string; maxHeight?: number }> = ({ children, maxHeight = 300 }) => (
  <pre
    style={{
      maxHeight,
      overflow: 'auto',
      fontSize: 11,
      lineHeight: 1.5,
      backgroundColor: '#f5f5f5',
      padding: 8,
      borderRadius: 6,
      whiteSpace: 'pre-wrap',
      wordBreak: 'break-all',
      margin: 0,
    }}
  >
    {children}
  </pre>
);

/** 可折叠内容块 */
const Expandable: React.FC<{ title: string; children: React.ReactNode; defaultOpen?: boolean }> = ({
  title,
  children,
  defaultOpen = false,
}) => {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div style={{ marginBottom: 8 }}>
      <div
        onClick={() => setOpen(!open)}
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          padding: '8px 0',
        }}
      >
        <span style={{ fontSize: 14, fontWeight: 500 }}>{title}</span>
        <span style={{ color: '#999', fontSize: 12 }}>{open ? '收起 ▲' : '展开 ▼'}</span>
      </div>
      {open && children}
    </div>
  );
};

// =============================================================================
// 各类结果卡片
// =============================================================================

const LLMCard: React.FC<{ data: LLMTestResponse }> = ({ data }) => (
  <Card title="LLM 测试结果" className="card-gap">
    <MetricRow>
      <Metric label="模型" value={data.model} />
      <Metric label="延迟" value={`${data.latency_ms} ms`} />
    </MetricRow>
    <div style={{ marginBottom: 8 }}>
      <div style={{ fontWeight: 600, marginBottom: 4, fontSize: 14 }}>响应内容</div>
      <div
        style={{
          background: '#f5f5f5',
          padding: 8,
          borderRadius: 6,
          fontSize: 13,
          wordBreak: 'break-all',
        }}
      >
        {data.response || '(空响应，可尝试增大 max tokens)'}
      </div>
    </div>
    <div style={{ fontSize: 12, color: '#888' }}>
      Token 消耗: 提示 {data.tokens.prompt_tokens} + 生成 {data.tokens.completion_tokens} = 总计{' '}
      {data.tokens.total_tokens}
    </div>
  </Card>
);

const EmbeddingCard: React.FC<{ data: EmbeddingTestResponse }> = ({ data }) => (
  <Card title="嵌入模型测试结果" className="card-gap">
    <MetricRow>
      <Metric label="模型" value={data.model} />
      <Metric label="延迟" value={`${data.latency_ms} ms`} />
      <Metric label="维度" value={`${data.dimensions} 维`} />
    </MetricRow>
    <div style={{ fontSize: 12, color: '#888' }}>
      向量样例: <code>{JSON.stringify(data.sample.slice(0, 5))} ...</code>
    </div>
  </Card>
);

const RerankCard: React.FC<{ data: RerankTestResponse }> = ({ data }) => (
  <Card title="重排序测试结果" className="card-gap">
    <MetricRow>
      <Metric label="模型" value={data.model} />
      <Metric label="延迟" value={`${data.latency_ms} ms`} />
    </MetricRow>
    <div>
      <div style={{ fontWeight: 600, marginBottom: 8, fontSize: 14 }}>重排序结果</div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {data.results.map((r, i) => (
          <Tag key={i} color="primary" fill="outline">
            文档{r.index} ({r.relevance_score.toFixed(3)})
          </Tag>
        ))}
      </div>
    </div>
  </Card>
);

/** 通用代理 / 百度服务响应卡片 */
const GenericCard: React.FC<{ title: string; data: ProxyTestResponse }> = ({ title, data }) => {
  const formatted = formatJsonBody(data.body);
  const isJson = isValidJson(data.body);
  const isTruncated = data.body.length >= 9000 && !isJson;
  const headersFormatted = JSON.stringify(data.headers, null, 2);

  return (
    <Card title={title} className="card-gap">
      <MetricRow>
        <Metric
          label="HTTP 状态"
          value={<Tag color={statusColor(data.status_code)}>{data.status_code}</Tag>}
        />
        <Metric label="延迟" value={`${data.latency_ms} ms`} />
      </MetricRow>

      <Expandable title="响应头">
        <Space direction="vertical" block style={{ '--gap': '8px' }}>
          <Pre>{headersFormatted}</Pre>
          <Button size="mini" onClick={() => copyText(headersFormatted, '响应头已复制')}>
            复制 JSON
          </Button>
        </Space>
      </Expandable>

      {isTruncated && (
        <div style={{ color: '#fa8c16', fontSize: 12, marginBottom: 8 }}>
          响应体可能被截断（长度超限），JSON 解析失败，以下显示原始内容
        </div>
      )}

      <Expandable title={`响应体（${isJson ? '已格式化' : '原始文本'}）`} defaultOpen>
        <Space direction="vertical" block style={{ '--gap': '8px' }}>
          <Pre>{isJson ? formatted : data.body}</Pre>
          <Button size="mini" onClick={() => copyText(isJson ? formatted : data.body)}>
            复制内容
          </Button>
        </Space>
      </Expandable>
    </Card>
  );
};

/** 尝试解析 IQS 搜索结果（pageItems） */
const tryParseIqsResult = (body: string): any[] | null => {
  try {
    const parsed = JSON.parse(body);
    if (parsed.pageItems && Array.isArray(parsed.pageItems) && parsed.pageItems.length > 0) {
      return parsed.pageItems;
    }
  } catch {
    // JSON 解析失败
  }
  return null;
};

/** 阿里云 IQS 搜索结果卡片 */
const IQSCard: React.FC<{ data: ProxyTestResponse }> = ({ data }) => {
  const items = tryParseIqsResult(data.body);

  if (!items) {
    return (
      <Card title="IQS 测试结果" className="card-gap">
        <div style={{ color: '#fa8c16', fontSize: 12, marginBottom: 8 }}>
          响应体无法解析为 IQS 搜索结果
        </div>
        <Pre>{formatJsonBody(data.body)}</Pre>
      </Card>
    );
  }

  return (
    <Card title="IQS 搜索结果" className="card-gap">
      <MetricRow>
        <Metric
          label="HTTP 状态"
          value={<Tag color={statusColor(data.status_code)}>{data.status_code}</Tag>}
        />
        <Metric label="延迟" value={`${data.latency_ms} ms`} />
        <Metric label="结果数量" value={`${items.length} 条`} />
      </MetricRow>

      <List style={{ marginBottom: 8 }}>
        {items.map((item: any, idx: number) => (
          <List.Item
            key={idx}
            description={
              <span style={{ fontSize: 12, color: '#888' }}>
                {item.snippet?.slice(0, 200) || item.mainText?.slice(0, 200) || '暂无摘要'}
              </span>
            }
            extra={
              item.rerankScore != null ? (
                <Tag color="primary" fill="outline">
                  {Number(item.rerankScore).toFixed(3)}
                </Tag>
              ) : undefined
            }
            onClick={() => {
              if (item.link) window.open(item.link, '_blank');
            }}
          >
            {item.title || '无标题'}
          </List.Item>
        ))}
      </List>

      <Expandable title="查看原始响应体">
        <Space direction="vertical" block style={{ '--gap': '8px' }}>
          <Pre>{formatJsonBody(data.body)}</Pre>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="mini" onClick={() => copyText(data.body)}>
              复制原始内容
            </Button>
            <Button size="mini" onClick={() => copyText(formatJsonBody(data.body))}>
              复制格式化内容
            </Button>
          </div>
        </Space>
      </Expandable>
    </Card>
  );
};

// =============================================================================
// 统一分发
// =============================================================================

const ResultView: React.FC<{ result: TestResult | null }> = ({ result }) => {
  if (!result) return null;

  // 通过 in 运算符收窄联合类型：error 仅存在于失败分支
  if ('error' in result) {
    return (
      <Result
        status="error"
        title="测试失败"
        description={result.error || '未知错误'}
      />
    );
  }

  switch (result.type) {
    case 'llm':
      return <LLMCard data={result.data} />;
    case 'embedding':
      return <EmbeddingCard data={result.data} />;
    case 'rerank':
      return <RerankCard data={result.data} />;
    case 'proxy':
      return <GenericCard title="代理响应" data={result.data} />;
    case 'baidu':
      return <GenericCard title="百度服务响应" data={result.data} />;
    case 'iqs':
      return <IQSCard data={result.data} />;
    default:
      return null;
  }
};

export default ResultView;
