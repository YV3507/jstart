// webui-frontend/src/pages/ConnectionTest/panels/LLMTestPanel.tsx
/**
 * LLM 模型连通性测试面板。
 *
 * 提供模型名称、提示词、最大 Token 数等参数配置，
 * 调用 /api/config/test-llm 接口测试 LLM 服务的连通性和响应速度。
 */

import React, { useCallback } from 'react';
import { Form, Input, InputNumber, Button, Card } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { testLLM } from '../../../services/connectionTest';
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

const LLMTestPanel: React.FC<Props> = ({ defaultModel, testing, result, onTestStart, onTestEnd }) => {
  const [form] = Form.useForm();

  const handleTest = useCallback(async () => {
    onTestStart();
    try {
      const values = await form.validateFields();
      const res = await testLLM(values);
      onTestEnd({ type: 'llm', data: res });
    } catch (err: any) {
      onTestEnd({
        type: 'llm',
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
              prompt: "Hello, respond with 'OK'.",
              max_tokens: 50,
            }}
          >
            <Form.Item name="model" label="模型名称" rules={[{ required: true }]}>
              <Input placeholder="例如 deepseek-chat" />
            </Form.Item>
            <Form.Item name="prompt" label="测试 Prompt">
              <Input.TextArea rows={2} />
            </Form.Item>
            <Form.Item
              name="max_tokens"
              label="最大 Token"
              tooltip="过小可能返回空响应，建议 ≥20"
            >
              <InputNumber min={1} max={500} style={{ width: '100%' }} />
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

export default LLMTestPanel;