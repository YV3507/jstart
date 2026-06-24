// webui-frontend/src/pages/ConnectionTest/panels/RerankTestPanel.tsx
/**
 * 重排序模型（Rerank）连通性测试面板。
 *
 * 调用 /api/config/test-rerank 接口测试重排序服务的
 * 连通性、相关度评分和响应延迟。
 */

import React, { useCallback } from 'react';
import { Form, Input, Button, Card } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { testRerank } from '../../../services/connectionTest';
import TestPanelLayout from '../../../components/TestPanelLayout';
import TestResultView from '../components/TestResultView';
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
    <TestPanelLayout
      left={
        <Card bordered={false} style={{ background: '#fafafa' }}>
          <Form
            form={form}
            layout="vertical"
            initialValues={{
              model: defaultModel,
              query: '',
              documents: ['文档A', '文档B', '文档C'],
            }}
          >
            <Form.Item name="model" label="模型名称" rules={[{ required: true }]}>
              <Input placeholder="gte-rerank" />
            </Form.Item>
            <Form.Item name="query" label="查询内容" rules={[{ required: true }]}>
              <Input placeholder="输入查询文本" />
            </Form.Item>
            <Form.Item
              name="documents"
              label="文档列表"
              tooltip="JSON 数组或逗号分隔"
              getValueFromEvent={(e) => e.target.value}
            >
              <Input.TextArea rows={3} placeholder='["文档1","文档2","文档3"]' />
            </Form.Item>
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={testing}
              onClick={handleTest}
              block
            >
              开始测试
            </Button>
          </Form>
        </Card>
      }
      right={<TestResultView result={result} />}
    />
  );
};

export default RerankTestPanel;