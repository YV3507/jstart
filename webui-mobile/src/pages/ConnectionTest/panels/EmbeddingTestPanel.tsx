// webui-mobile/src/pages/ConnectionTest/panels/EmbeddingTestPanel.tsx
/**
 * 嵌入模型（Embedding）连通性测试面板（移动端版）。
 *
 * 调用 /api/config/test-embedding 接口测试嵌入模型的
 * 连通性、返回向量维度和响应延迟。
 */

import React, { useCallback } from 'react';
import { Form, Input, TextArea, Button, Card } from 'antd-mobile';
import { testEmbedding } from '../../../services/connectionTest';
import ResultView from '../ResultView';
import type { TestResult } from '../../../types';

interface Props {
  defaultModel: string;
  testing: boolean;
  result: TestResult | null;
  onTestStart: () => void;
  onTestEnd: (result: TestResult) => void;
}

const EmbeddingTestPanel: React.FC<Props> = ({
  defaultModel,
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
    <div>
      <Card title="嵌入模型连通性测试" className="card-gap">
        <Form
          form={form}
          initialValues={{
            model: defaultModel,
            text: 'Hello, this is a test.',
          }}
        >
          <Form.Item
            name="model"
            label="模型名称"
            rules={[{ required: true, message: '请输入模型名称' }]}
            help="自动填入系统配置"
          >
            <Input placeholder="text-embedding-v4" clearable />
          </Form.Item>
          <Form.Item name="text" label="测试文本">
            <TextArea placeholder="输入测试文本" rows={2} />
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

export default EmbeddingTestPanel;
