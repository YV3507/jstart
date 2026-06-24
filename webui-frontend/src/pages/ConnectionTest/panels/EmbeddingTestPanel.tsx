// webui-frontend/src/pages/ConnectionTest/panels/EmbeddingTestPanel.tsx
/**
 * 嵌入模型（Embedding）连通性测试面板。
 *
 * 调用 /api/config/test-embedding 接口测试嵌入模型的
 * 连通性、返回向量维度和响应延迟。
 */

import React, { useCallback } from 'react';
import { Form, Input, Button, Card } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { testEmbedding } from '../../../services/connectionTest';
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

const EmbeddingTestPanel: React.FC<Props> = ({ defaultModel, testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      const res = await testEmbedding(values);
      onTestEnd({ type: 'embedding', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'embedding',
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
              text: 'Hello, this is a test.',
            }}
          >
            <Form.Item
              name="model"
              label="模型名称"
              rules={[{ required: true }]}
              tooltip="自动填入系统配置"
            >
              <Input placeholder="text-embedding-v4" />
            </Form.Item>
            <Form.Item name="text" label="测试文本">
              <Input.TextArea rows={2} />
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

export default EmbeddingTestPanel;