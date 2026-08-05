// webui-mobile/src/pages/ConnectionTest/panels/IQSTestPanel.tsx
/**
 * 阿里云 IQS 搜索服务连通性测试面板（移动端版）。
 *
 * 独立搜索测试，返回专用类型 'iqs' 的结果数据。
 */

import React, { useCallback } from 'react';
import { Form, Input, Stepper, Switch, Selector, Button, Card } from 'antd-mobile';
import { proxyTest } from '../../../services/connectionTest';
import ResultView from '../ResultView';
import type { TestResult } from '../../../types';

interface Props {
  defaultEndpoint: string;
  defaultEngineType: string;
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const ENGINE_OPTIONS = [
  { label: '轻量版 (LiteAdvanced)', value: 'LiteAdvanced', description: '低延迟，平均约 500ms' },
  { label: '标准版 (Generic)', value: 'Generic', description: '标准搜索' },
  { label: '深度版 (Deep)', value: 'Deep', description: '深度搜索，延迟 8~12s' },
];

const TIMEOUT_OPTIONS = [5, 10, 15, 20].map((v) => ({ label: `${v}`, value: `${v}` }));

const IQSTestPanel: React.FC<Props> = ({
  defaultEndpoint,
  defaultEngineType,
  testing,
  result,
  onTestStart,
  onTestEnd,
}) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      const url = `${values.endpoint || defaultEndpoint}/search/unified`;
      const headers = {
        'Content-Type': 'application/json',
        Authorization: 'Bearer {ALIYUN_IQS_API_KEY}',
      };
      const body = {
        query: values.query,
        engineType: values.engineType || defaultEngineType,
        numResults: values.numResults || 5,
        contents: {
          mainText: values.mainText ?? true,
          markdownText: values.markdownText ?? false,
          summary: values.summary ?? false,
          rerankScore: values.rerankScore ?? true,
        },
      };
      const res = await proxyTest({
        method: 'POST',
        url,
        headers,
        body,
        timeout: Number(values.timeout) || 10,
        encoding: 'json',
      });
      onTestEnd({ type: 'iqs', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'iqs',
        data: null,
        error: err.response?.data?.detail || err.message,
      });
    }
  }, [form, defaultEndpoint, defaultEngineType, onTestStart, onTestEnd]);

  return (
    <div>
      <Card title="阿里云 IQS 搜索测试" className="card-gap">
        <Form
          form={form}
          initialValues={{
            endpoint: defaultEndpoint,
            query: '杭州美食',
            engineType: defaultEngineType || 'LiteAdvanced',
            numResults: 5,
            timeout: '10',
            mainText: true,
            markdownText: false,
            summary: false,
            rerankScore: true,
          }}
        >
          <Form.Item name="endpoint" label="服务端点" help="阿里云 IQS 服务地址，一般无需修改">
            <Input placeholder="https://cloud-iqs.aliyuncs.com" clearable />
          </Form.Item>

          <Form.Item name="engineType" label="搜索引擎类型" rules={[{ required: true }]}>
            <Selector columns={1} options={ENGINE_OPTIONS} />
          </Form.Item>

          <Form.Item
            name="query"
            label="搜索关键词"
            rules={[{ required: true, message: '请输入搜索词' }]}
          >
            <Input placeholder="例如：杭州美食" clearable />
          </Form.Item>

          <Form.Item name="numResults" label="返回结果数量" help="一次搜索返回的最大网页条数">
            <Stepper min={1} max={20} />
          </Form.Item>

          <Form.Item name="mainText" label="正文内容" help="网页正文内容（消耗 token 较多）">
            <Switch />
          </Form.Item>
          <Form.Item name="markdownText" label="Markdown 文本">
            <Switch />
          </Form.Item>
          <Form.Item name="summary" label="网页摘要">
            <Switch />
          </Form.Item>
          <Form.Item name="rerankScore" label="重排序分数" help="有助于评估结果相关性">
            <Switch />
          </Form.Item>

          <Form.Item name="timeout" label="超时" help="深度版建议 15s 以上">
            <Selector columns={4} options={TIMEOUT_OPTIONS} />
          </Form.Item>

          <Button block color="primary" loading={testing} onClick={handleTest}>
            开始搜索
          </Button>
        </Form>
      </Card>
      <ResultView result={result} />
    </div>
  );
};

export default IQSTestPanel;
