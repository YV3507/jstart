// webui-mobile/src/pages/ConnectionTest/panels/RerankTestPanel.tsx
/**
 * 重排序模型（Rerank）连通性测试面板（移动端版）。
 *
 * 调用 /api/config/test-rerank 接口测试重排序服务的
 * 连通性、相关度评分和响应延迟。
 */

import React, { useCallback } from 'react';
import { Form, Input, TextArea, Button, Card } from 'antd-mobile';
import { testRerank } from '../../../services/connectionTest';
import ResultView from '../ResultView';
import type { TestResult } from '../../../types';

interface Props {
  defaultModel: string;
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const RerankTestPanel: React.FC<Props> = ({ defaultModel, testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      let docs = values.documents;
      if (typeof docs === 'string') {
        try {
          docs = JSON.parse(docs);
        } catch {
          docs = docs.split(',').map((s: string) => s.trim());
        }
      }
      const res = await testRerank({ model: values.model, query: values.query, documents: docs });
      onTestEnd({ type: 'rerank', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'rerank',
        data: null,
        error: err.response?.data?.detail || err.message,
      });
    }
  }, [form, onTestStart, onTestEnd]);

  return (
    <div>
      <Card title="重排序模型连通性测试" className="card-gap">
        <Form
          form={form}
          initialValues={{
            model: defaultModel,
            query: '',
            documents: '["文档A", "文档B", "文档C"]',
          }}
        >
          <Form.Item
            name="model"
            label="模型名称"
            rules={[{ required: true, message: '请输入模型名称' }]}
          >
            <Input placeholder="gte-rerank" clearable />
          </Form.Item>
          <Form.Item
            name="query"
            label="查询内容"
            rules={[{ required: true, message: '请输入查询文本' }]}
          >
            <Input placeholder="输入查询文本" clearable />
          </Form.Item>
          <Form.Item name="documents" label="文档列表" help="JSON 数组或逗号分隔">
            <TextArea placeholder='["文档1","文档2","文档3"]' rows={3} />
          </Form.Item>
          <Button block color="primary" loading={testing} onClick={handleTest}>
            开始测试
          </Button>
        </Form>
      </Card>
      <ResultView result={result} />
    </div>
  );
};

export default RerankTestPanel;
