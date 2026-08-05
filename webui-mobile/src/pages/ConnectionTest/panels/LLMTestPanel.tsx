// webui-mobile/src/pages/ConnectionTest/panels/LLMTestPanel.tsx
/**
 * LLM 模型连通性测试面板（移动端版）。
 *
 * 提供模型名称、提示词、最大 Token 数等参数配置，
 * 调用 /api/config/test-llm 接口测试 LLM 服务的连通性和响应速度。
 */

import React, { useCallback } from 'react';
import { Form, Input, TextArea, Stepper, Button, Card } from 'antd-mobile';
import { testLLM } from '../../../services/connectionTest';
import ResultView from '../ResultView';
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
    <div>
      <Card title="LLM 模型连通性测试" className="card-gap">
        <Form
          form={form}
          initialValues={{
            model: defaultModel,
            prompt: "Hello, respond with 'OK'.",
            max_tokens: 50,
          }}
        >
          <Form.Item
            name="model"
            label="模型名称"
            rules={[{ required: true, message: '请输入模型名称' }]}
            help="自动填入系统配置"
          >
            <Input placeholder="例如 deepseek-chat" clearable />
          </Form.Item>
          <Form.Item name="prompt" label="测试 Prompt">
            <TextArea placeholder="输入测试文本" rows={2} />
          </Form.Item>
          <Form.Item name="max_tokens" label="最大 Token" help="过小可能返回空响应，建议 ≥20">
            <Stepper min={1} max={500} />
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

export default LLMTestPanel;
